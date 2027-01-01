"""Answers a query about tables that are too large to read for every question.

Only the columns that the query names are read, and only the days and names it asks for where that is easy to tell. They
go into a file, from there into DuckDB, and the query runs on them as it does on everything else. All of this happens in a
process of its own with hard limits, one at a time.

The column types of a large table come from a sample. So every value that was read is checked against its type, and a
column with other values is reported instead of being calculated with.
"""
import asyncio
import json
import os
import sys
import time
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta

import duckdb
import psycopg
import sqlglot
from psycopg import sql as pg
from sqlglot import exp

from . import apart, market
from .databases import FLOATS, MAX_CELL, SLOW, WRITTEN, ConnectionFailed, Target, cell, local_allowed, refused, session, settings_for, told
from .guard import SqlRejected, check
from .tables import Engine, QueryFailed, Table, quote, text

MAX_READ_ROWS = 5_000_000
MAX_READ_BYTES = 200_000_000  # The server's disk for temporary files holds 512 MB.
SPILL = "200MB"  # What DuckDB may put there as well when memory is short.
MEMORY = 1100 * 1024 * 1024
READ_SECONDS, QUERY_SECONDS, SECONDS = 40, 15, 75
TURN_SECONDS = 35  # How long a question waits while another one reads.
SPACE = " \t\n\r\v\f"
TOO_MUCH = ("This question needs more rows of {} than can be read at once, which is {:,}. Ask about a shorter period, such as the last year, or about fewer names.")
TOO_BIG = "This question needs more data from {} than can be read at once. Ask about fewer columns or a shorter period."
turns = apart.Turns(1)


class Retyped(QueryFailed):
    """The query was written for types that turned out to be wrong."""


# ---- What a query needs ----

def _sources(select):
    """What a SELECT reads from: tables, and queries in brackets."""
    return [part.this for part in (select.args.get("from_") or select.args.get("from"), *(select.args.get("joins") or [])) if part]


def _is_plain(source):
    """Whether it is just a table, without PIVOT, sampling or joins in brackets."""
    return isinstance(source, exp.Table) and not any(source.args.get(part) for part in ("pivots", "sample", "joins", "laterals"))


def _takes_all(star, name):
    """Whether a * may stand for the columns of this table. Over another query it stands for what that one names."""
    select = star.find_ancestor(exp.Select)
    if isinstance(star.parent, exp.Count):
        return False
    if not select or select.args.get("laterals"):
        return True
    sources = _sources(select)
    if isinstance(star.parent, exp.Column) and star.parent.table:
        sources = [source for source in sources if source.alias_or_name.casefold() == star.parent.table.casefold()]
    return not sources or not all(_is_plain(source) and source.name.casefold() != name or isinstance(source, exp.Subquery) and isinstance(source.this, exp.Query)
                                  and not source.args.get("joins") for source in sources)


def _named(tree, headers):
    """Every name in the query counts, whatever it refers to, so none can be missed."""
    names = {identifier.name.casefold() for identifier in tree.find_all(exp.Identifier)}
    return [h for h in headers if h.casefold() in names] or headers[:1]


def columns_of(tree, table):
    """The columns to read."""
    name, headers = table.name.casefold(), {h.casefold() for h in table.headers}
    rows = {place.alias_or_name.casefold() for place in tree.find_all(exp.Table) if place.name.casefold() == name} - headers
    everything = any(_takes_all(star, name) for star in tree.find_all(exp.Star)) \
        or any((join.args.get("method") or "").upper() == "NATURAL" for join in tree.find_all(exp.Join)) \
        or any(alias.args.get("columns") and isinstance(alias.parent, exp.Table) for alias in tree.find_all(exp.TableAlias)) \
        or any(not column.table and column.name.casefold() in rows for column in tree.find_all(exp.Column)) \
        or tree.find(exp.Pivot, exp.Summarize, exp.Describe) is not None  # PIVOT also groups by the columns that nobody names.
    return table.headers if everything else _named(tree, table.headers)


def _all_of(condition):
    condition = condition.unnest()
    return [*_all_of(condition.left), *_all_of(condition.right)] if isinstance(condition, exp.And) else [condition]


def _moment(node):
    """The date and time that an expression without columns stands for, or None."""
    if node.find(exp.Column, exp.Query, exp.Placeholder, exp.Parameter):
        return None
    with duckdb.connect(":memory:", config={"enable_external_access": "false", "memory_limit": "64MB", "threads": 1}) as db:
        try:
            found = db.execute(f"SELECT CAST(({node.sql(dialect='duckdb')}) AS TIMESTAMP)").fetchone()[0]
        except duckdb.Error:
            return None
    return found if isinstance(found, datetime) else None  # Years above 9999 arrive as text.


def _end(query, table):
    """For SELECT max(day) FROM the table and nothing more: "from" and the last day, as it was a moment ago. For min, "to" and the first."""
    query = query.unnest()
    if not isinstance(query, exp.Select) or len(query.expressions) != 1 or any(query.args.get(part) for part in ("where", "group", "having", "joins", "laterals", "qualify", "limit", "offset", "with", "with_")):
        return None
    shown, sources = query.expressions[0].unalias(), _sources(query)
    if type(shown) not in (exp.Max, exp.Min) or shown.expressions or not isinstance(shown.this, exp.Column):
        return None
    if len(sources) != 1 or not _is_plain(sources[0]) or sources[0].name.casefold() != table.name.casefold():  # The last day of a part says nothing about the whole.
        return None
    ends = {h.casefold(): days for h, days in table.remote["ranges"].items()}.get(shown.this.name.casefold())
    return ends and (("from", datetime.fromisoformat(ends[1])) if type(shown) is exp.Max else ("to", datetime.fromisoformat(ends[0])))


FLIPPED = {exp.GT: exp.LT, exp.GTE: exp.LTE, exp.LT: exp.GT, exp.LTE: exp.GTE, exp.EQ: exp.EQ}


def _named_ends(select, table):
    """First and last days under a name of their own, as in WITH latest AS (SELECT max(day) AS d FROM prices). By the alias used here."""
    parts = [(cte.alias.casefold(), cte.this) for cte in select.root().find_all(exp.CTE)]
    found = {}
    for source in _sources(select):
        query = source if isinstance(source, exp.Subquery) else None
        if _is_plain(source):
            same = [query for name, query in parts if name == source.name.casefold()]
            query = same[0] if len(same) == 1 else None  # A name can be used again further inside.
        if query is not None and (end := _end(query, table)):
            found[source.alias_or_name.casefold(), query.unnest().expressions[0].alias_or_name.casefold()] = end
    return found


def _limits(condition):
    """A condition as (column, "from" or "to" or "in", value), as far as it is a plain comparison."""
    kind, this = type(condition), condition.this
    if kind is exp.Between:
        return [(this, "from", condition.args["low"]), (this, "to", condition.args["high"])]
    if kind is exp.In:
        return [(this, "in", condition.expressions)] if condition.expressions else []
    if kind not in FLIPPED:
        return []
    other = condition.expression
    return [limit for column, kind, value in ((this, kind, other), (other, FLIPPED[kind], this)) for limit in (
            *([(column, "from", value)] if kind in (exp.GT, exp.GTE, exp.EQ) else []), *([(column, "to", value)] if kind in (exp.LT, exp.LTE, exp.EQ) else []),
            *([(column, "in", [value])] if kind is exp.EQ else []))]


def _edge(kind, name, stored, side, moment):
    """Keep the rows from or up to a moment."""
    if kind not in ("DATE", "TIMESTAMP") or stored not in ("date", "timestamp", "timestamptz") or not date(1000, 1, 1) < moment.date() < date(9000, 1, 1):
        return []
    # Two days of room, so that no time zone matters. The query itself still applies the exact limit.
    day = moment.date() + timedelta(days=-2 if side == "from" else 2)
    edge = day.isoformat() if stored == "date" else f"{day.isoformat()} 00:00:00+00"
    return [pg.SQL("{} {} {}").format(pg.Identifier(name), pg.SQL(">=" if side == "from" else "<="), pg.Literal(edge))]


def _named_outside(select):
    """Names that the query around this one asks for, as in SELECT * FROM (SELECT symbol, lag(close) OVER (PARTITION BY symbol ...) FROM prices) WHERE symbol = 'TCS'.

    Leaving out other names is safe only if no row of this query depends on them, so every window has to be one of a single name.
    """
    holder = select.parent
    if isinstance(holder, exp.CTE):
        uses = [t for t in select.root().find_all(exp.Table) if t.name.casefold() == holder.alias.casefold()]
        same = [cte for cte in select.root().find_all(exp.CTE) if cte.alias.casefold() == holder.alias.casefold()]
        if len(uses) != 1 or len(same) != 1 or holder.args["alias"].columns:
            return []
        holder = uses[0]
    elif not isinstance(holder, exp.Subquery):
        return []
    outer, renamed = holder.find_ancestor(exp.Select), holder.args.get("alias")
    if not isinstance(holder.parent, exp.From) or holder.parent.parent is not outer or outer.args.get("joins") or outer.args.get("laterals") or not outer.args.get("where"):
        return []
    if any(holder.args.get(part) for part in ("pivots", "sample", "joins", "laterals")) or (renamed and renamed.args.get("columns")):
        return []
    if {part for part, value in select.args.items() if value} - {"expressions", "from", "from_", "where", "order"} or len(list(select.find_all(exp.Query))) != 1:
        return []
    found, windows = [], list(select.find_all(exp.Window))
    for column, side, value in (limit for condition in _all_of(outer.args["where"].this) for limit in _limits(condition)):
        if side != "in" or not isinstance(column, exp.Column) or column.table.casefold() not in ("", holder.alias_or_name.casefold()):
            continue
        shown = [e for e in select.expressions if e.alias_or_name.casefold() == column.name.casefold()]
        if len(shown) == 1 and not select.is_star and isinstance(inner := shown[0].unalias(), exp.Column) and all(inner in (w.args.get("partition_by") or []) for w in windows):
            found.append((inner, side, value))
    return found


def _filters_of(place, table, kinds):
    """What one use of the table in the query certainly leaves out, as SQL for Postgres."""
    select = place.find_ancestor(exp.Select)
    if not isinstance(place.parent, (exp.From, exp.Join)) or place.parent.parent is not select or not _is_plain(place):
        return []
    types = {h.casefold(): (kind, *kinds[h]) for h, kind in zip(table.headers, table.types)}
    if end := _end(select, table):
        return _edge(*types[select.expressions[0].unalias().this.name.casefold()], *end)
    joins = select.args.get("joins") or []
    conditions = _all_of(select.args["where"].this) if select.args.get("where") else []
    if all(not join.args.get("side") for join in joins):  # An inner join leaves out rows just as WHERE does.
        conditions += [condition for join in joins if join.args.get("on") for condition in _all_of(join.args["on"])]
    ends = _named_ends(select, table)
    alone = len(ends) == len(joins)  # Then a column without a table name can only be one of this table.
    # ASOF and POSITIONAL joins pick rows by their neighbours, so no row may be missing there.
    if select.args.get("laterals") or any((join.args.get("method") or "") or (join.args.get("kind") or "").upper() not in ("", "INNER", "CROSS", "OUTER") for join in joins):
        return []
    found = []
    for column, side, value in [*(limit for condition in conditions for limit in _limits(condition)), *_named_outside(select)]:
        if not isinstance(column, exp.Column) or column.name.casefold() not in types:
            continue
        if column.table.casefold() != place.alias_or_name.casefold() and (column.table or not alone or column.name.casefold() in {name for _, name in ends}):
            continue
        kind, name, stored = types[column.name.casefold()]
        if side != "in":
            end = ends.get((value.table.casefold(), value.name.casefold())) if isinstance(value, exp.Column) else _end(value, table)
            moment = end[1] if end and end[0] == side else _moment(value)
            found += _edge(kind, name, stored, side, moment) if moment else []
        elif kind == "VARCHAR" and stored in WRITTEN and all(isinstance(v, exp.Literal) and v.is_string and "\0" not in v.this for v in value):
            found.append(pg.SQL("btrim(left({}::text, {}), {}) IN ({})").format(pg.Identifier(name), pg.Literal(MAX_CELL), pg.Literal(SPACE),
                                                                                 pg.SQL(", ").join(pg.Literal(v.this) for v in value)))
    return found


def rows_of(tree, table):
    """A Postgres condition that keeps every row the query can use, or None to read all rows."""
    name, kinds = table.name.casefold(), {n.strip(): (n, kind) for n, kind in table.remote["columns"]}
    if any(cte.alias.casefold() == name for cte in tree.find_all(exp.CTE)):
        return None
    uses = [_filters_of(place, table, kinds) for place in tree.find_all(exp.Table) if place.name.casefold() == name]
    if not uses or not all(uses):
        return None
    return pg.SQL(" OR ").join(pg.SQL("({})").format(pg.SQL(" AND ").join(filters)) for filters in uses)


# ---- Reading it into a file ----

def _copy(db, table, headers, condition, path, left):
    names = {n.strip(): (n, kind) for n, kind in table.remote["columns"]}
    shown = [cell(*names[h]) for h in headers] + [pg.SQL("1")]  # The last one keeps a row with only blank cells from being an empty line.
    query = pg.SQL("COPY (SELECT {} FROM {}{} LIMIT {}) TO STDOUT (FORMAT csv)").format(
        pg.SQL(", ").join(shown), pg.Identifier(table.remote["schema"], table.remote["table"]),
        pg.SQL(" WHERE {}").format(condition) if condition else pg.SQL(""), pg.Literal(MAX_READ_ROWS + 1))
    size = 0
    with open(path, "wb") as file, db.cursor() as cursor, cursor.copy(query) as rows:
        for piece in rows:
            size += len(piece)
            if size > left:
                raise ConnectionFailed(TOO_BIG.format(table.source))
            file.write(piece)
    return size


def used_in(engine, sql):
    """Which tables and columns a query used that ran on rows which were already here."""
    tree = sqlglot.parse_one(sql, read="duckdb")
    names = {t.name.casefold() for t in tree.find_all(exp.Table)}
    found = [{"table": t.source, "columns": columns_of(tree, t), "rows": len(t.rows)} for t in engine.tables if t.name.casefold() in names]
    found += [{"table": c.name, "columns": _named(tree, c.parts[0].headers), "rows": sum(len(t.rows) for t in c.parts)} for c in engine.combined if c.name.casefold() in names]
    if engine.signals and engine.signals.name.casefold() in names:
        source = engine.signals.source
        found.append({"table": source.source, "columns": market.columns_used(source), "rows": len(source.rows), "measures": True})
    return found


# ---- Checking the types and loading ----

NUMBER = r"-?(0|[1-9][0-9]{0,19})(\.[0-9]+)?"
SHORT_NUMBER = r"-?(0|[1-9][0-9]{0,19})(\.[0-9]{1,12})?"
ISO, NAMED = r"\d{4}-\d\d-\d\d", r"\d{1,2}[- ][A-Za-z]{3}[- ]\d{4}"
MOMENT = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(\.\d{1,6})?"
STRANGE = "('NaN', 'Infinity', '-Infinity')"


def _whole(value, pattern):
    return f"regexp_full_match({value}, {text(pattern)})"


def _value(raw, stored, kind):
    """For one column: the cell without what counts as blank, and the cell as its type. The second is NULL where it does not fit."""
    plain = f"nullif(trim({raw}, {text(SPACE)}), '')" if stored in WRITTEN else raw
    if kind == "BIGINT" or kind.startswith("DECIMAL"):
        plain = f"nullif({plain}, '-')" if stored in WRITTEN else f"CASE WHEN {plain} NOT IN {STRANGE} THEN {plain} END"
        return plain, f"CASE WHEN {_whole(plain, SHORT_NUMBER if stored in WRITTEN else NUMBER)} THEN {plain} END"
    if kind == "DOUBLE":
        plain = f"CASE WHEN {plain} NOT IN {STRANGE} THEN {plain} END"
        return plain, f"TRY_CAST({plain} AS DOUBLE)"
    if kind == "DATE" and stored == "timestamptz":  # Midnight in India, see databases.py.
        return plain, f"CASE WHEN ends_with({plain}, ' 18:30:00') THEN TRY_CAST(left({plain}, 10) AS DATE) + 1 END"
    if kind == "DATE":
        named = f"CASE WHEN {_whole(plain, NAMED)} THEN CAST(try_strptime(replace({plain}, ' ', '-'), '%d-%b-%Y') AS DATE) END"
        iso = f"CASE WHEN {_whole(plain, ISO)} THEN TRY_CAST({plain} AS DATE) END"
        return plain, f"coalesce({iso}, {named})" if stored in WRITTEN else iso
    if kind == "TIMESTAMP":
        return plain, f"CASE WHEN {_whole(plain, MOMENT)} THEN TRY_CAST({plain} AS TIMESTAMP) END"
    return plain, plain


def _file(path, count):
    columns = ", ".join(f"'c{i}': 'VARCHAR'" for i in range(count + 1))
    return (f"read_csv({text(path)}, header=false, auto_detect=false, columns={{{columns}}}, delim=',', quote='\"', escape='\"', new_line='\\n', "
            "nullstr='', allow_quoted_nulls=true)")


BLANK = ("BIGINT", "DATE")  # What a column may turn out to be when the sample had no value for it.


def measured(table, path):
    """The table with the types that all its values fit, and the columns whose type in the sample was wrong."""
    blank = [h for h in table.headers if h in table.remote.get("blank", ())]
    stored = {n.strip(): kind for n, kind in table.remote["columns"]}
    asked = ["count(*)"]
    for i, (header, kind) in enumerate(zip(table.headers, table.types)):
        plain, value = _value(f"c{i}", stored[header], kind)
        number = kind == "BIGINT" or kind.startswith("DECIMAL")
        asked += [f"count({plain}) - count({value})",
                  f"max(length(split_part({value}, '.', 2)))" if number else "0", f"max(length(ltrim(split_part({value}, '.', 1), '-')))" if number else "0"]
    for header in blank:
        for kind in BLANK:
            plain, value = _value(f"c{table.headers.index(header)}", stored[header], kind)
            asked += [f"count({plain})", f"count({value})", f"max(length(split_part({value}, '.', 2)))" if kind == "BIGINT" else "0"]
    with duckdb.connect(":memory:", config={"memory_limit": "256MB", "threads": 1, "temp_directory": ""}) as db:
        count, *found = db.execute(f"SELECT {', '.join(asked)} FROM {_file(path, len(table.headers))}").fetchone()
    types, wrong = [], []
    for i, (header, kind) in enumerate(zip(table.headers, table.types)):
        misfits, decimals, digits = found[3 * i:3 * i + 3]
        if misfits:
            wrong.append((table.name, header, "TIMESTAMP" if kind == "DATE" and stored[header] == "timestamptz" else "VARCHAR"))
        if kind == "BIGINT" or kind.startswith("DECIMAL"):
            decimals = min(decimals or 0, 12)
            kind = f"DECIMAL(38,{decimals})" if decimals or (digits or 0) > 18 else "BIGINT"
        types.append(kind)
    for i, (header, kind) in enumerate((h, k) for h in blank for k in BLANK):
        values, fitting, decimals = found[3 * (len(table.headers) + i):][:3]
        if values and values == fitting:  # As text, 9 would be more than 10.
            wrong.append((table.name, header, f"DECIMAL(38,{decimals})" if decimals else kind))
    return replace(table, types=types), wrong, count


def _load(table, path):
    stored = {n.strip(): kind for n, kind in table.remote["columns"]}

    def query(types):
        cells = ", ".join(f"CAST({_value(f'c{i}', stored[h], kind)[1]} AS {kind}) AS {quote(h)}" for i, (h, kind) in enumerate(zip(table.headers, types)))
        return f"SELECT {cells} FROM {_file(path, len(table.headers))}"
    return query


# ---- Measures of share prices, calculated by the database ----

def _plain_cell(db, name, stored, kind):
    """One column for a calculation in Postgres, with NULL for everything that is not a value of its type."""
    column = pg.Identifier(name).as_string(db)
    if stored in WRITTEN:
        said = f"nullif(btrim({column}::text, {pg.Literal(SPACE).as_string(db)}), '')"
        if kind == "DATE":
            return (f"CASE WHEN {said} ~ '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}$' THEN {said}::date "
                    f"WHEN {said} ~ '^[0-9]{{1,2}}[- ][A-Za-z]{{3}}[- ][0-9]{{4}}$' THEN to_date(replace({said}, ' ', '-'), 'DD-Mon-YYYY') END")
        return said if kind == "VARCHAR" else f"CASE WHEN {said} ~ '^-?[0-9]{{1,20}}([.][0-9]{{1,12}})?$' THEN {said}::float8 END"
    if stored in FLOATS or stored == "numeric":  # NaN counts as more than infinity.
        return f"CASE WHEN {column}::float8 > '-Infinity' AND {column}::float8 < 'Infinity' THEN {column}::float8 END"
    if stored == "money":
        return f"{column}::numeric"
    if stored == "timestamptz":  # Midnight in India, see databases.py.
        column = f"({column} AT TIME ZONE '{'Asia/Kolkata' if kind == 'DATE' else 'UTC'}')"
    return f"CASE WHEN isfinite({column}) THEN {column} END" if kind in ("DATE", "TIMESTAMP") else column


def _measured(db, source, name, tree, path, left):
    """Let the database calculate the measures, so that one row for each share is sent instead of all prices."""
    signals = replace(market.signals_of([source], set()), name=name)
    wanted = signals.columns if any(_takes_all(star, signals.name) for star in tree.find_all(exp.Star)) else \
        [c for c in signals.columns if c[0] in _named(tree, [c[0] for c in signals.columns])]
    signals = replace(signals, columns=wanted)
    stored = {n.strip(): (n, kind) for n, kind in source.remote["columns"]}
    cells = [_plain_cell(db, *stored[h], kind) for h, kind in zip(source.headers, source.types)]
    place = pg.Identifier(source.remote["schema"], source.remote["table"]).as_string(db)
    known = {source.headers[i] for i in market.places(source.headers).values()} | {market.day_column(source.headers, source.types)}
    doubtful = [(h, pg.Identifier(stored[h][0]).as_string(db), value) for h, kind, value in zip(source.headers, source.types, cells) if h in known and kind != "VARCHAR" and stored[h][1] in WRITTEN]
    if doubtful:  # Numbers and dates that are stored as text. What the sample did not show must not be left out without a word.
        counts = ", ".join(f"count(*) FILTER (WHERE btrim({column}::text, {pg.Literal(SPACE).as_string(db)}) NOT IN ('', '-') AND ({value}) IS NULL)" for _, column, value in doubtful)
        found = db.execute(f"SELECT {counts} FROM {place}").fetchone()
        if any(found):
            return None, [(source.name, h, "VARCHAR") for (h, *_), count in zip(doubtful, found) if count], 0
    query, size = f"COPY (SELECT measures.*, 1 FROM ({market.signals_sql(signals, place, cells)}) AS measures) TO STDOUT (FORMAT csv)", 0
    with open(path, "wb") as file, db.cursor() as cursor, cursor.copy(query) as rows:
        for piece in rows:
            size += len(piece)
            if size > left:
                raise ConnectionFailed(TOO_BIG.format(source.source))
            file.write(piece)
    return Table(signals.name, source.source, [c[0] for c in wanted], [c[1] for c in wanted], [], source.file, remote=source.remote), [], size


def _load_measured(table, path):
    return lambda types: "SELECT " + ", ".join(f"CAST(c{i} AS {kind}) AS {quote(h)}" for i, (h, kind) in enumerate(zip(table.headers, types))) + f" FROM {_file(path, len(table.headers))}"


# ---- The process ----

def _obey(order):
    tables = [Table(**t) for t in order["tables"]]
    query = check(order["sql"], {t.name for t in tables} | set(order["names"]))
    tree = sqlglot.parse_one(query, read="duckdb")
    used = {t.name.casefold() for t in tree.find_all(exp.Table)}
    tables = [t for t in tables if not t.remote or t.name in used]
    source = Table(**order["measured"]) if order.get("measured") else None
    large, loads, wrong, read, fetched, began = [], {}, [], 0, [], time.monotonic()
    for name in dict.fromkeys(t.file for t in [*tables, *([source] if source else [])] if t.remote):
        target, verified = Target(**order["targets"][name]["target"]), order["targets"][name]["verified"]
        settings = asyncio.run(settings_for(target, verified, order["local"]))
        try:
            db = psycopg.connect(**settings)
        except (psycopg.Error, OSError, UnicodeError) as error:
            raise refused(error, verified) from None
        with db:
            db.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            db.read_only = True
            for setting in session(READ_SECONDS):
                db.execute(setting)
            for table in (t for t in tables if t.remote and t.file == name):
                headers, complete = columns_of(tree, table), table.headers
                table = replace(table, headers=headers, types=[table.types[table.headers.index(h)] for h in headers], rows=[])
                path = os.path.abspath(f"{len(large)}.csv")
                try:
                    read += _copy(db, table, headers, rows_of(tree, table), path, MAX_READ_BYTES - read)
                except ConnectionFailed:
                    if len(headers) > len(_named(tree, complete)):  # Worth another try, because most of it was not asked for.
                        raise QueryFailed(f"This query reads every column of {table.name}, which is too much at once. Name only the columns that are needed, without *.") from None
                    raise
                table, misfits, count = measured(table, path)
                if count > MAX_READ_ROWS:
                    raise ConnectionFailed(TOO_MUCH.format(table.source, MAX_READ_ROWS))
                wrong += misfits
                fetched.append({"table": table.source, "columns": headers, "rows": count, "of": table.remote["rows"]})
                large.append(table)
                loads[table.name] = _load(table, path)
            if source and source.file == name:
                path = os.path.abspath(f"{len(large)}.csv")
                table, misfits, size = _measured(db, source, order["measures"], tree, path, MAX_READ_BYTES - read)
                wrong += misfits
                read += size
                if table:
                    with open(path, "rb") as file:
                        sent = sum(1 for _ in file)
                    fetched.append({"table": source.source, "columns": market.columns_used(source), "rows": sent, "of": source.remote["rows"], "measures": True})
                    large.append(table)
                    loads[table.name] = _load_measured(table, path)
    if wrong:
        return {"retype": wrong}
    reading = time.monotonic()
    with Engine([*(t for t in tables if not t.remote), *large], loads, memory="700MB", spill=SPILL, measures=order["behind"] if order.get("measures") and not source else False) as engine:
        for i in range(len(large)):
            os.remove(f"{i}.csv")
        shown = engine.show(query, limit=order["rows"], seconds=QUERY_SECONDS)
    found = {"sql": query, **shown, "read": read}
    if order["characters"] and len(json.dumps(found, ensure_ascii=False)) > order["characters"]:
        raise QueryFailed("The result is too long. Ask for fewer rows or columns.")
    return found | {"fetched": fetched, "seconds": {"database": round(reading - began, 2), "query": round(time.monotonic() - reading, 3)}}


def main():
    order = json.loads(sys.stdin.buffer.read())
    check("SELECT 1", set())  # Loads the rest of the parser before memory is limited.
    duckdb.connect(":memory:").close()  # The first start reserves 2 GB of addresses without using them. The limit should not count those.
    apart.limit(MEMORY, SECONDS)
    try:
        found = _obey(order)
    except (SqlRejected, QueryFailed) as error:
        found = {"refused": str(error)}
    except (MemoryError, RecursionError, duckdb.OutOfMemoryException):
        found = {"refused": apart.TOO_LARGE}
    except psycopg.errors.QueryCanceled:
        found = {"failed": "Your database took too long to send the rows for this question. Ask about a shorter period or fewer columns."}
    except (ConnectionFailed, psycopg.Error, TimeoutError, OSError, UnicodeError) as error:
        found = {"failed": told(error)}
    print(json.dumps(found))
    sys.stdout.flush()
    os._exit(0)  # Without waiting for a server that does not answer.


async def look_up(engine, sql, targets, workspace, rows, characters):
    """For an assistant, which starts from the sample again with every call. So corrected types are used at once and told."""
    try:
        return await run(engine, sql, targets, workspace, rows, characters)
    except Retyped as error:
        return {**await run(engine, sql, targets, workspace, rows, characters), "note": str(error)}


async def run(engine, sql, targets, workspace, rows=200, characters=None):
    """Answer one query. `targets` holds the address of each connected database by its name."""
    folded = sql.casefold()
    parts = {t.name for c in engine.combined if c.name in folded for t in c.parts}
    signals = engine.signals if engine.signals and engine.signals.name in folded else None
    behind = signals and signals.source
    parts |= {t.name for c in engine.combined if behind and c.name == behind.name for t in c.parts} | ({behind.name} if behind and not behind.remote else set())
    used = [t for t in engine.tables if t.name in folded or t.name in parts]
    measured_there = behind if behind and behind.remote else None
    needed = {t.file for t in [*used, *([measured_there] if measured_there else [])] if t.remote}
    order = {"sql": sql, "rows": rows, "characters": characters, "local": local_allowed(), "names": sorted(engine.names),
             "measures": signals and signals.name, "behind": behind and behind.name, "measured": asdict(replace(measured_there, rows=[])) if measured_there else None,
             "tables": [asdict(replace(t, rows=[]) if t.remote else t) for t in used],
             "targets": {name: {"target": asdict(targets[name]["target"]), "verified": targets[name]["verified"]} for name in needed}}
    order = await asyncio.to_thread(lambda: json.dumps(order).encode())
    async with turns.one(workspace, TURN_SECONDS, ConnectionFailed("Another large table is being read right now. Please try again in a moment.")):
        try:
            said = await apart.process(__name__, order, SECONDS)
        except TimeoutError:
            raise ConnectionFailed(SLOW) from None
    if said is None:
        raise QueryFailed(apart.TOO_LARGE)
    found = json.loads(said)
    if "failed" in found:
        raise ConnectionFailed(found["failed"])
    if "refused" in found:
        raise QueryFailed(found["refused"])
    if "retype" in found:
        engine.retype(found["retype"])
        raise Retyped("The types of these columns have been corrected, because some of their values are different from the sample: "
                      + ", ".join(f"{table}.{column} is {kind}" for table, column, kind in found["retype"]) + ". Write the query for these types.")
    return found


if __name__ == "__main__":
    main()
