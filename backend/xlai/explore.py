"""Lets a person look through a table: pick a day, search, sort and group, over all rows and without the model.

One description of a view becomes SQL for Postgres, where a connected table stays, or for DuckDB, where files are loaded.
Names and values from the browser only ever appear quoted.
"""
import asyncio
import json
import os
import sys
from dataclasses import asdict
from datetime import date
from typing import Annotated, Literal

import psycopg
from psycopg import sql
from pydantic import BaseModel, Field, StringConstraints

from . import apart
from .databases import COLUMNS, FLOATS, MAX_CELL, NUMBERS, SLOW, WAIT, WRITTEN, ConnectionFailed, Reading, Target, local_allowed, told
from .tables import quote, text

PAGE = 50
PERIODS = 400  # Days or months are also drawn as a chart, which needs more of them.
MEMORY = 256 * 1024 * 1024
SECONDS = 30
turns = apart.Turns(3, each=2)
MAX_OFFSET = 100_000
SPACE = " \t\n\r\v\f"
NUMBER = r"^-?(0|[1-9][0-9]{0,19})(\.[0-9]{1,12})?$"
ISO, NAMED = r"^\d{4}-\d\d-\d\d$", r"^\d{1,2}[- ][A-Za-z]{3}[- ]\d{4}$"
STRANGE = "('NaN', 'Infinity', '-Infinity')"

Text = Annotated[str, StringConstraints(max_length=MAX_CELL, pattern=r"^[^\x00]*$")]


class Days(BaseModel):
    column: Text
    latest: bool = False  # The last day there is, whatever that is right now.
    first: date | None = None
    last: date | None = None


class Only(BaseModel):
    """One group that was opened. Without a value it is the rows where the cell is blank."""
    column: Text
    value: Text | None
    by: Literal["value", "day", "month", "year"] = "value"


class Group(BaseModel):
    column: Text
    by: Literal["value", "day", "month", "year"] = "value"


class View(BaseModel):
    days: Days | None = None
    find: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100, pattern=r"^[^\x00]*$")] = ""
    only: list[Only] = Field(default_factory=list, max_length=5)
    group: Group | None = None
    measure: Text | None = None  # The number column that a group is summed up by.
    sort: int | None = Field(None, ge=0, le=300)  # Position of a column of the result.
    down: bool = False
    offset: int = Field(0, ge=0, le=MAX_OFFSET)


class CannotShow(ConnectionFailed):
    """The view does not fit the table, usually because the table has changed."""


def is_number(kind):
    return kind in ("BIGINT", "DOUBLE") or kind.startswith("DECIMAL")


# ---- The cells of a connected table, as the types that were found when it was read ----

def postgres_cell(name, stored, kind):
    """One column as its type, and as the text to show."""
    column = quote(name)
    plain = f"nullif(btrim(left({column}::text, {MAX_CELL}), E' \\t\\n\\r\\v\\f'), '')"
    if stored in WRITTEN:
        if is_number(kind):
            return f"CASE WHEN {plain} ~ {text(NUMBER)} THEN {plain}::numeric END", plain
        if kind == "DATE":
            return (f"CASE WHEN {plain} ~ {text(ISO)} THEN {plain}::date WHEN {plain} ~ {text(NAMED)} "
                    f"THEN to_date(replace({plain}, ' ', '-'), 'DD-Mon-YYYY') END"), plain
        return plain, plain
    if stored == "timestamptz":
        moment = f"({column} AT TIME ZONE 'UTC')"
        # Midnight in India is stored as 18:30 of the day before, see databases.py.
        typed = f"({moment} + interval '5 hours 30 minutes')::date" if kind == "DATE" else moment
        return typed, f"({typed})::text"
    if stored == "money":
        return f"{column}::numeric", f"{column}::numeric::text"
    if stored in FLOATS or stored == "numeric":
        typed = f"CASE WHEN {column}::text NOT IN {STRANGE} THEN {column} END"
        return typed, f"({typed})::text"
    if stored in NUMBERS or stored in ("date", "timestamp"):
        return column, f"{column}::text"
    return plain, plain


# ---- SQL for both ----

class Query:
    """`columns` holds the name, the type, the typed cell and the shown text of every column; `source` is the quoted table."""

    def __init__(self, view, columns, source, postgres):
        self.view, self.columns, self.source, self.postgres = view, columns, source, postgres
        self.names = [c[0] for c in columns]

        self.page = PERIODS if view.group and view.group.by != "value" else PAGE

    def _at(self, name):
        if name not in self.names:
            raise CannotShow(f"There is no column {name} any more. Reload the page.")
        return self.columns[self.names.index(name)]

    def _day(self, name):
        _, kind, cell, _ = self._at(name)
        if kind not in ("DATE", "TIMESTAMP"):
            raise CannotShow(f"{name} is not a date.")
        return f"({cell})"

    def _grouped(self, group):
        """The value that rows are grouped by, as text that sorts in the right order."""
        _, kind, cell, shown = self._at(group.column)
        if group.by == "value":
            return cell if kind == "VARCHAR" else shown
        length = {"day": 10, "month": 7, "year": 4}[group.by]
        return f"left(CAST(CAST({self._day(group.column)} AS DATE) AS VARCHAR), {length})"

    def _where(self, days=None):
        parts = []
        if days and days[0]:
            first, last = days
            cell = self._day(self.view.days.column)
            parts += [f"{cell} >= DATE '{first.isoformat()}'", f"{cell} < DATE '{last.isoformat()}' + {'1' if self.postgres else 'INTERVAL 1 DAY'}"]
        for only in self.view.only:
            cell = self._grouped(only)
            parts.append(f"{cell} IS NULL" if only.value is None else f"{cell} = {self._text(only.value)}")
        if self.view.find:
            wanted = self._text("%" + self.view.find.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%")
            cells = [shown for _, kind, _, shown in self.columns if kind == "VARCHAR"][:20] or [shown for *_, shown in self.columns][:20]
            parts.append("(" + " OR ".join(f"{cell} ILIKE {wanted} ESCAPE '!'" for cell in cells) + ")")
        return " WHERE " + " AND ".join(parts) if parts else ""

    def _text(self, value):
        # A backslash is an ordinary character in both, as long as the server follows the SQL standard. Every connection sets that.
        return text(value)

    def ends(self):
        """First and last day there is, before anything is filtered by day."""
        day = self._day(self.view.days.column)
        return f"SELECT CAST(min({day}) AS DATE), CAST(max({day}) AS DATE) FROM {self.source}{self._where()}"

    def beside(self, days):
        """The nearest days with rows before and after."""
        day = self._day(self.view.days.column)
        return (f"SELECT CAST(max({day}) FILTER (WHERE {day} < DATE '{days[0].isoformat()}') AS DATE), "
                f"CAST(min({day}) FILTER (WHERE {day} >= DATE '{days[1].isoformat()}' + {'1' if self.postgres else 'INTERVAL 1 DAY'}) AS DATE) FROM {self.source}{self._where()}")

    def result(self):
        """Names and types of the columns that are shown."""
        group = self.view.group
        if not group:
            return [{"name": name, "type": kind} for name, kind, *_ in self.columns]
        self._at(group.column)
        found = [{"name": group.column, "type": "VARCHAR"}, {"name": "Rows", "type": "BIGINT"}]
        if self.view.measure:
            if not is_number(self._at(self.view.measure)[1]):
                raise CannotShow(f"{self.view.measure} is not a number.")
            found += [{"name": name, "type": "DECIMAL"} for name in ("Lowest", "Average", "Highest", "Total")]
        return found

    def _order(self, count):
        view = self.view
        if view.sort is not None and view.sort >= count:
            raise CannotShow("There is no such column.")
        way = "DESC" if view.down else "ASC"
        if view.group:
            return f"{(view.sort or 0) + 1} {way} NULLS LAST, 1"
        order = [f"{self.columns[view.sort][2]} {way} NULLS LAST"] if view.sort is not None else []
        # Rows that are equal so far need an order too, or a page could repeat what another one has shown.
        if not self.postgres:
            return ", ".join([*order, *(["rowid"] if "rowid" not in map(str.casefold, self.names) else map(quote, self.names))]) if order else ""
        order += [f"{cell} DESC NULLS LAST" for _, kind, cell, _ in self.columns if kind in ("DATE", "TIMESTAMP")][:1]
        order += [f"{cell} ASC NULLS LAST" for _, kind, cell, _ in self.columns if kind not in ("DATE", "TIMESTAMP")][:8]
        return ", ".join(order)

    def rows(self, days):
        shown, view = self.result(), self.view
        order = self._order(len(shown))
        end = f"{f' ORDER BY {order}' if order else ''} LIMIT {self.page} OFFSET {view.offset}"
        if not view.group:
            return f"SELECT {', '.join(c[3] for c in self.columns)} FROM {self.source}{self._where(days)}{end}"
        cells = [self._grouped(view.group), "count(*)"]
        if view.measure:
            number = self._at(view.measure)[2]
            average = f"avg({number})"
            # Below 1 the decimals carry the meaning.
            cells += [f"min({number})", f"CASE WHEN abs({average}) < 1 THEN round(CAST({average} AS NUMERIC(38,12)), 6) ELSE round(CAST({average} AS NUMERIC(38,12)), 2) END",
                      f"max({number})", f"sum({number})"]
        return f"SELECT {', '.join(cells)} FROM {self.source}{self._where(days)} GROUP BY 1{end}"

    def count(self, days):
        if not self.view.group:
            return f"SELECT count(*) FROM {self.source}{self._where(days)}"
        return f"SELECT count(*) FROM (SELECT {self._grouped(self.view.group)} FROM {self.source}{self._where(days)} GROUP BY 1) AS groups"


def chosen_days(days, ends):
    """The days to show, from what was asked and what there is."""
    if days.latest:
        return (ends[1], ends[1]) if ends[1] else (None, None)
    first, last = days.first or ends[0], days.last or ends[1]
    return (first, last) if first and last else (None, None)


def answer(query, days, ends, beside, total, rows):
    """What the browser gets. All cells are text, so that no digit is lost."""
    return {"columns": query.result(), "rows": rows, "total": total, "offset": query.view.offset, "page": query.page,
            "days": {"first": days[0], "last": days[1], "from": ends[0], "to": ends[1], "previous": beside[0], "next": beside[1]} if query.view.days else None}


def in_files(engine, name, view):
    """Show a table of an uploaded file."""
    table = next((t for t in engine.tables if t.name == name), None)
    if not table:
        raise CannotShow("This table is no longer there. Reload the page.")
    query = Query(view, [(h, kind, quote(h), f"CAST({quote(h)} AS VARCHAR)") for h, kind in zip(table.headers, table.types)], quote(name), False)

    def ask(sql):
        return engine.run(sql, limit=query.page).rows
    ends = days = beside = (None, None)
    if view.days:
        ends = ask(query.ends())[0]
        days = chosen_days(view.days, ends)
        beside = ask(query.beside(days))[0] if days[0] else beside
    rows = ask(query.rows(days))
    return answer(query, days, ends, beside, ask(query.count(days))[0][0], [
        [None if v is None else _shown(v) if column["type"].startswith("DECIMAL") else str(v) for v, column in zip(row, query.result())] for row in rows])


def _shown(value):
    plain = str(value)
    if "." in plain and plain.replace(".", "", 1).lstrip("-").isdigit():  # Columns of one workspace share their number of decimals.
        whole, _, decimals = plain.partition(".")
        return f"{whole}.{decimals[:2]}{decimals[2:].rstrip('0')}"
    return plain


# ---- A connected table. Its server may answer anything, so this runs in a process with hard limits. ----

async def _in_database(target, verified, place, view, local):
    async with Reading(target, verified, local) as db:
        await db.execute("SET LOCAL standard_conforming_strings = on")
        now = {name.strip(): (name, kind) for name, kind in await (await db.execute(COLUMNS, (place["schema"], place["table"]))).fetchall()}
        columns = [(header, kind, *postgres_cell(*now[header], kind)) for header, kind in zip(place["headers"], place["types"]) if header in now]
        if not columns:
            raise CannotShow("This table is no longer there. Choose the tables of this database again.")
        query = Query(view, columns, sql.Identifier(place["schema"], place["table"]).as_string(db), True)

        async def ask(text):
            return await (await db.execute(text.encode())).fetchmany(query.page)
        ends = days = beside = (None, None)
        if view.days:
            [ends] = await ask(query.ends())
            days = chosen_days(view.days, ends)
            if days[0]:
                [beside] = await ask(query.beside(days))
        rows = await ask(query.rows(days))
        [[total]] = await ask(query.count(days))
    return answer(query, days, ends, beside, total, [[None if v is None else str(v)[:MAX_CELL] for v in row] for row in rows])


async def in_database(target, verified, place, view, workspace):
    """Show a part of a connected table. `place` holds its schema, name, headers and types as they were when it was last read."""
    order = json.dumps({"target": asdict(target), "verified": verified, "place": place, "view": view.model_dump(mode="json"), "local": local_allowed()}).encode()
    async with turns.one(workspace, WAIT, ConnectionFailed("Many tables are being looked at right now. Please try again in a moment.")):
        try:
            said = await apart.process(__name__, order, SECONDS)
        except TimeoutError:
            raise ConnectionFailed(SLOW) from None
    found = json.loads(said) if said else {"failed": "This part of the table could not be shown. Choose fewer columns or a shorter period."}
    if "failed" in found:
        raise ConnectionFailed(found["failed"])
    return found


async def _serve():
    order = json.loads(sys.stdin.buffer.read())
    apart.limit(MEMORY, SECONDS)
    try:
        found = await _in_database(Target(**order["target"]), order["verified"], order["place"], View(**order["view"]), order["local"])
    except psycopg.errors.QueryCanceled:
        found = {"failed": "Your database took too long for this view. Choose a day or a shorter period."}
    except (ConnectionFailed, psycopg.Error, MemoryError, OSError, UnicodeError) as error:
        found = {"failed": told(error)}
    print(json.dumps(found, default=str))
    sys.stdout.flush()
    os._exit(0)  # Without waiting for a server that does not answer.


if __name__ == "__main__":
    asyncio.run(_serve())
