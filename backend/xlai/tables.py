"""Typed, isolated SQL over uploaded tables."""
import csv
import io
import re
import tempfile
import threading
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from pathlib import Path

import duckdb

MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 100_000
INTEGER = re.compile(r"-?(?:0|[1-9][0-9]{0,17})")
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
    types = [_column_type(row[i] for row in rows) for i in range(len(headers))]
    return Table(table_name(filename), filename, headers, types, rows)


def quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


class Engine:
    """One throwaway database holding only the given tables. Locked after loading."""

    def __init__(self, tables):
        self.tables = list(tables)
        if len({t.name for t in self.tables}) != len(self.tables):
            raise ValueError("Two tables share a name. Rename one of the files.")
        self.db = duckdb.connect(":memory:", config={"memory_limit": "512MB", "threads": 1})
        for table in self.tables:
            self._load(table)
        for setting in ("enable_external_access=false", "lock_configuration=true"):
            self.db.execute(f"SET {setting}")

    def _load(self, table):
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

    @cached_property
    def schema(self):
        """Describe tables for the model: names, types, blanks and small category lists."""
        described = []
        for table in self.tables:
            columns = []
            for i, (header, kind) in enumerate(zip(table.headers, table.types)):
                values = [row[i] for row in table.rows if row[i]]
                column = {"name": header, "type": kind, "blank": len(table.rows) - len(values)}
                distinct = set(values)
                if kind == "VARCHAR" and 0 < len(distinct) <= 12 and max(map(len, distinct)) <= 60:
                    column["values"] = sorted(distinct)
                elif kind == "DATE" and values:
                    column["range"] = [min(values), max(values)]
                columns.append(column)
            described.append({"table": table.name, "rows": len(table.rows), "columns": columns})
        return described
