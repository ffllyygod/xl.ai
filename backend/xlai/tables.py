"""Typed, isolated SQL over uploaded tables."""
import csv
import io
import logging
import math
import re
import tempfile
import threading
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from functools import cached_property
from pathlib import Path

import duckdb

from . import market
from .describe import column, sampled
from .rounding import average_places, round_averages

log = logging.getLogger("xlai")
MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 100_000
INTEGER = re.compile(r"-?(?:0|[1-9][0-9]{0,17})")
NAMED_DAY = re.compile(r"\d{1,2}[- ][A-Za-z]{3}[- ]\d{4}")
DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]{0,19})(?:\.([0-9]{1,12}))?")


class QueryFailed(Exception):
    """The database refused or could not finish a query."""


@dataclass(frozen=True)
class Table:
    name: str
    source: str
    headers: list[str]
    types: list[str]
    rows: list[list[str]]
    file: str = ""
    sheet: str = ""
    # Set for a table that is too large to read completely. Then `rows` is only a sample, and this says where the rest is:
    # schema, table, number of rows, the range of each date column, and the columns with their Postgres types.
    remote: dict | None = None


@dataclass(frozen=True)
class Combined:
    """Sheets of one workbook with the same columns, such as one per month, readable as one table."""
    name: str
    parts: list[Table]
    types: list[str]
    label: str
    number: str


@dataclass(frozen=True)
class Result:
    columns: list[str]
    rows: list[list]
    truncated: bool


def parse(text, delimiter=","):
    """Return (headers, rows) or raise ValueError with a message for the user."""
    text = text.removeprefix("\ufeff")
    if not text.strip() or "\0" in text or len(text.encode()) > MAX_BYTES:
        raise ValueError("Provide a nonempty UTF-8 table up to 4 MB.")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        headers = [h.strip() for h in next(reader)]
        if not 1 <= len(headers) <= 200 or any(not h or len(h) > 150 for h in headers):
            raise ValueError("Expected 1–200 named columns of at most 150 characters each.")
        if len({h.casefold() for h in headers}) != len(headers):
            raise ValueError("Column names must be different from each other.")
        rows = []
        for row in reader:
            if not row:
                continue
            if len(row) != len(headers):
                raise ValueError(f"Line {reader.line_num} has {len(row)} columns, but the first row has {len(headers)}.")
            if len(rows) >= MAX_ROWS:
                raise ValueError("Use at most 100,000 rows.")
            rows.append([cell.strip() for cell in row])
    except csv.Error:
        raise ValueError("Unable to parse this table.") from None
    return headers, rows


def _is_date(value):
    try:
        return len(value) == 10 and bool(date.fromisoformat(value))
    except ValueError:
        return False


def _column_type(values):
    values = [v for v in values if v]
    if not values:
        return "VARCHAR"
    if all(INTEGER.fullmatch(v) for v in values):
        return "BIGINT"
    matches = [DECIMAL.fullmatch(v) for v in values]
    if all(matches):
        return f"DECIMAL(38,{max(len(m[1] or '') for m in matches)})"
    return "DATE" if all(map(_is_date, values)) else "VARCHAR"


def _named_days(values):
    """Dates such as 01-Dec-2026, as the stock exchange writes them, in the usual form. None if there are other values too."""
    if not any(values) or not all(NAMED_DAY.fullmatch(v) for v in values if v):
        return None
    try:
        return [v and datetime.strptime(v.replace(" ", "-"), "%d-%b-%Y").date().isoformat() for v in values]
    except ValueError:
        return None


def _without_signs(values):
    """A single - is a common sign for a missing number. None if the other values are not numbers."""
    if "-" not in values:
        return None
    left = ["" if v == "-" else v for v in values]
    return left if _column_type(left).startswith(("BIGINT", "DECIMAL")) else None


def table_name(filename):
    name = re.sub(r"[^a-z0-9]+", "_", Path(filename).stem.casefold()).strip("_") or "table"
    return f"t_{name}" if name[0].isdigit() else name


def _delimiter(filename, text):
    if filename.casefold().endswith(".tsv"):
        return "\t"
    # Excel writes semicolons in countries that use a decimal comma.
    first = text.split("\n", 1)[0]
    return ";" if first.count(";") > first.count(",") else ","


def read_table(filename, text, delimiter=None):
    headers, rows = parse(text, delimiter or _delimiter(filename, text))
    for i in range(len(headers)):
        values = [row[i] for row in rows]
        if better := _named_days(values) or _without_signs(values):
            for row, value in zip(rows, better):
                row[i] = value
    types = [_column_type(row[i] for row in rows) for i in range(len(headers))]
    return Table(table_name(filename), filename, headers, types, rows)


def quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def _common_type(kinds):
    """The type that holds the values of all sheets. `kinds` leaves out columns without values."""
    kinds = set(kinds)
    if len(kinds) == 1:
        return kinds.pop()
    if kinds and all(k == "BIGINT" or k.startswith("DECIMAL") for k in kinds):
        return max((k for k in kinds if k != "BIGINT"), key=lambda k: int(k[11:-1]))
    return "VARCHAR"


def combine(tables):
    groups = {}
    for table in tables:
        if table.sheet:
            groups.setdefault((table.file, tuple(h.casefold() for h in table.headers)), []).append(table)
    taken, found = {t.name for t in tables}, []
    for (file, headers), parts in groups.items():
        if len(parts) < 2:
            continue
        base = f"{table_name(file)}_all_sheets"
        name = next(n for n in (base, *(f"{base}_{i}" for i in range(2, 99))) if n not in taken)
        taken.add(name)
        types = [_common_type(t.types[i] for t in parts if any(row[i] for row in t.rows)) for i in range(len(headers))]
        label, number = (next(n for n in (name, f"{name}_", f"{name}__") if n not in headers) for name in ("sheet_name", "sheet_number"))
        found.append(Combined(name, parts, types, label, number))
    return found


def _same_decimals(tables):
    """Give all decimal columns the same number of decimals.

    DuckDB rounds 1.25 to 1.3 when a query puts it in one column with a DECIMAL(38,1), without an error.
    20 digits before the point hold every accepted value and leave room for multiplying.
    """
    least = 2 if any(market.has_prices(t.headers, t.types) for t in tables) else 0  # For the measures that are calculated from them.
    scale = max((int(k[11:-1]) for t in tables for k in t.types if k.startswith("DECIMAL")), default=least)
    scale = max(scale, least)
    return [replace(t, types=[f"DECIMAL({20 + scale},{scale})" if k.startswith("DECIMAL") else k for k in t.types]) for t in tables]


def text(value):
    return "'" + value.replace("'", "''") + "'"


def _plain(value):
    if isinstance(value, Decimal):
        whole, _, decimals = format(value, "f").partition(".")
        # Columns share their number of decimals, so a price may arrive as 12.5000000.
        return f"{whole}.{decimals[:2]}{decimals[2:].rstrip('0')}" if decimals else whole
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float):  # An average of 2811.415 arrives as 2811.4150000000004. JSON knows no infinity.
        return float(f"{value:.12g}") if math.isfinite(value) else str(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def plain_rows(rows):
    return [[_plain(value) for value in row] for row in rows]


def _numeric(rows, index):
    values = [row[index] for row in rows if row[index] is not None]
    return bool(values) and all(isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) for v in values)


class Engine:
    """One throwaway database holding only the given tables. Locked after loading.

    Large tables are described but not loaded, unless `loads` has the query that reads their rows from a file.
    Daily share prices come with a table of the usual measures, see market.py. `measures` turns that off where only a part of the prices is loaded,
    or names the table with the prices where it was chosen before.
    """

    def __init__(self, tables, loads=None, memory="512MB", spill=None, measures=True):
        tables = list(tables)
        self.loads = loads or {}
        self.decimals = {}
        for table in tables:
            for header, kind in zip(table.headers, table.types):
                if kind.startswith("DECIMAL"):
                    name = header.casefold()
                    self.decimals[name] = max(self.decimals.get(name, 0), int(kind[11:-1]))
        self.tables = _same_decimals(tables)
        if len({t.name for t in self.tables}) != len(self.tables):
            raise ValueError("Two tables share a name. Rename one of the files.")
        self.db = duckdb.connect(":memory:", config={
            "memory_limit": memory, "threads": 1, **({"max_temp_directory_size": spill} if spill else {"temp_directory": ""})})  # Otherwise it may fill the disk.
        for table in self.tables:
            self._load(table)
        self.combined = combine(self.tables)
        for combined in self.combined:
            self._join(combined)
        self.signals, self.priced = None, set()
        if measures:
            self._measure(measures)
            if self.signals and not self.signals.source.remote:
                source = self.signals.source
                try:
                    self.db.execute(f"CREATE VIEW {quote(self.signals.name)} AS {market.signals_sql(self.signals, quote(source.name), [quote(h) for h in source.headers])}")
                except duckdb.Error as error:  # Every other question still works without the measures.
                    log.error("no measures: %s", type(error).__name__)
                    self.signals = None
        for setting in ("enable_external_access=false", "lock_configuration=true"):
            self.db.execute(f"SET {setting}")

    def _measure(self, chosen=True):
        """Find out what can be calculated from share prices."""
        inside = {id(t) for c in self.combined for t in c.parts}
        whole = [t for t in self.tables if id(t) not in inside]
        whole += [Table(c.name, c.name, c.parts[0].headers, c.types, [row for t in c.parts for row in t.rows], c.parts[0].file) for c in self.combined]
        priced = market.price_tables(whole)
        self.priced = {t.name for t in priced}
        self.signals = market.signals_of(priced if chosen is True else [t for t in whole if t.name == chosen], {t.name for t in (*self.tables, *self.combined)})
        if self.signals:
            kind = next((k for t in self.tables for k in t.types if k.startswith("DECIMAL")), "DECIMAL(22,2)")
            self.signals = replace(self.signals, columns=[(name, kind if own.startswith("DECIMAL") else own, *more) for name, own, *more in self.signals.columns])
            self.decimals = {name: 2 for name, own, *_ in self.signals.columns if own.startswith("DECIMAL")} | self.decimals
            self.priced.add(self.signals.name)

    def _load(self, table):
        if table.remote:
            if load := self.loads.get(table.name):
                self.db.execute(f"CREATE TABLE {quote(table.name)} AS {load(table.types)}")
            return
        columns = ", ".join(f"{quote(h)} {t}" for h, t in zip(table.headers, table.types))
        self.db.execute(f"CREATE TABLE {quote(table.name)} ({columns})")
        if not table.rows:
            return
        with tempfile.NamedTemporaryFile("w", suffix=".csv", newline="", encoding="utf-8") as file:
            csv.writer(file, quoting=csv.QUOTE_ALL, lineterminator="\n").writerows(table.rows)
            file.flush()
            self.db.execute(
                f"COPY {quote(table.name)} FROM '{file.name}' "
                "(FORMAT csv, HEADER false, AUTO_DETECT false, DELIMITER ',', QUOTE '\"', ESCAPE '\"', NEW_LINE '\\n', "
                "NULLSTR '', ALLOW_QUOTED_NULLS true)"
            )

    def _join(self, combined):
        def cells(table):
            return ", ".join(f"CAST({quote(own)} AS {kind}) AS {quote(name)}"
                             for own, name, kind in zip(table.headers, combined.parts[0].headers, combined.types))
        self.db.execute(f"CREATE VIEW {quote(combined.name)} AS " + " UNION ALL ".join(
            f"SELECT {text(table.sheet)} AS {quote(combined.label)}, CAST({i} AS BIGINT) AS {quote(combined.number)}, {cells(table)} "
            f"FROM {quote(table.name)}" for i, table in enumerate(combined.parts, 1)))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()

    def run(self, sql, limit=200, seconds=10):
        expired = threading.Event()

        def stop():
            expired.set()
            self.db.interrupt()

        timer = threading.Timer(seconds, stop)
        timer.start()
        try:
            cursor = self.db.execute(sql)
            rows = cursor.fetchmany(limit + 1)
            columns = [c[0] for c in cursor.description]
        except duckdb.Error as error:
            if expired.is_set():
                raise QueryFailed("The query took too long. Aggregate or filter more.") from None
            raise QueryFailed(str(error).split("\n\n")[0][:500]) from None
        finally:
            timer.cancel()
        return Result(columns, [list(r) for r in rows[:limit]], len(rows) > limit)

    def show(self, sql, **limits):
        """Run a query and return its rows as they are shown to people and to the model."""
        result = self.run(sql, **limits)
        return {
            "columns": result.columns,
            "numeric": [_numeric(result.rows, i) for i in range(len(result.columns))],
            "rows": plain_rows(round_averages(result.rows, average_places(sql, len(result.columns), self.decimals))),
            "truncated": result.truncated,
        }

    def large(self, names):
        """Those of the named tables that are too large to be loaded here."""
        behind = {self.signals.source.name} if self.signals and self.signals.name in names else set()
        return [t for t in self.tables if t.remote and t.name in names | behind]

    def retype(self, changes):
        """Correct types that a sample got wrong. `changes` holds (table, column, type)."""
        new = {(table, header): kind for table, header, kind in changes}
        self.tables = [replace(t, types=[new.get((t.name, h), kind) for h, kind in zip(t.headers, t.types)],
                               remote=t.remote and {**t.remote, "blank": [h for h in t.remote.get("blank", ()) if (t.name, h) not in new]}) for t in self.tables]
        self.__dict__.pop("schema", None)
        self._measure()

    @cached_property
    def schema(self):
        """What the model gets to know. Combined sheets are described once, as the table that holds them all."""
        inside = {id(t) for c in self.combined for t in c.parts}
        described = [sampled(t) if t.remote else {"table": t.name, "rows": len(t.rows), "columns": [
            column(h, kind, [row[i] for row in t.rows if row[i]], len(t.rows)) for i, (h, kind) in enumerate(zip(t.headers, t.types))]}
            for t in self.tables if id(t) not in inside]
        for c in self.combined:
            rows = [row for t in c.parts for row in t.rows]
            described.append({"table": c.name, "rows": len(rows), "columns": [
                {"name": c.label, "type": "VARCHAR", "values": [t.sheet for t in c.parts]},
                {"name": c.number, "type": "BIGINT", "range": [1, len(c.parts)]},
                *(column(h, kind, [row[i] for row in rows if row[i]], len(rows)) for i, (h, kind) in enumerate(zip(c.parts[0].headers, c.types)))]})
        return [*described, self.signals.described()] if self.signals else described

    @property
    def names(self):
        return {t.name for t in (*self.tables, *self.combined, *([self.signals] if self.signals else []))}

    def files(self, names):
        """The uploaded files behind these tables."""
        if self.signals and self.signals.name in names:
            names = {*names, self.signals.source.name}
        found = {t.file or t.source for t in self.tables if t.name in names}
        return found | {c.parts[0].file for c in self.combined if c.name in names}
