"""Reads tables from a customer's own Postgres database, live for every question.

The database only ever receives queries that this program puts together itself, inside a read-only transaction. SQL written
by the model runs in DuckDB on the rows that were read, as it does for uploaded files.

A table with more rows than can be read for every question is only sampled here. large.py then reads what a query needs.

Anybody can give the address of a server that answers whatever it likes. So connections are made in a process of its own
with a hard memory limit, and all reading shares one budget of memory.
"""
import asyncio
import base64
import binascii
import ipaddress
import json
import os
import re
import socket
import sys
from collections import deque
from contextlib import aclosing, asynccontextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Context, Decimal

import certifi
import psycopg
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from . import apart
from .tables import MAX_ROWS, Table, _column_type, table_name

MAX_TABLES = 20
MAX_SIZE = 120_000_000  # Memory that the tables of one question may take, as Python counts it, with SLOT more for every cell.
SLOT = 11
PIECE = 2000  # Rows handed over at a time. Taking a large answer apart in one go would hold up every other question.
ALL_SIZE = 300_000_000  # The same for all questions of this server together.
MEMORY = 512 * 1024 * 1024  # Hard limit of the reading process, on top of its libraries.
WAIT = 20
SAMPLE = 2000  # Rows of a large table that are looked at to describe it.
COUNT_SECONDS = 6
MAX_CELL = 1000
MAX_LISTED = 500
CONNECT_SECONDS, STATEMENT_SECONDS, SECONDS = 8, 15, 25
TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(\.\d{1,6})?")
SLOW = "The database took too long. Choose fewer or smaller tables."
LARGE = "The database sent more than can be read at once. Choose fewer or smaller tables."


class ConnectionFailed(Exception):
    """The database cannot be used like this. The message is for the user and never quotes the server's own words."""


class Unproven(ConnectionFailed):
    """The server has no certificate that proves its name. Nothing was sent to it yet, neither user nor password."""


@dataclass(frozen=True)
class Target:
    host: str
    port: int
    user: str
    password: str = field(repr=False)
    database: str


def parse(address):
    """Read a Postgres address. Only the parts named here are used, so no other setting can be slipped in."""
    try:
        if not re.match(r"postgres(ql)?://", address.strip()):
            raise ValueError
        given = conninfo_to_dict(address.strip())
        host, port = given.get("host") or "", int(given.get("port") or 5432)
    except (psycopg.Error, ValueError, UnicodeError):
        raise ConnectionFailed("This is not a Postgres address. It looks like postgresql://user:password@host:5432/database") from None
    if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", host):
        raise ConnectionFailed("The address needs the name of one server, such as db.example.com.")
    if not 1024 <= port <= 65535:
        raise ConnectionFailed("Use the port of the database, usually 5432.")
    # Whatever is missing here, the driver would fill in from this server's own settings.
    missing = [name for name, key in (("user", "user"), ("password", "password"), ("database name", "dbname")) if not given.get(key)]
    if missing:
        raise ConnectionFailed(f"The address has no {' and no '.join(missing)}.")
    if any("\0" in str(value) for value in given.values()):
        raise ConnectionFailed("The address contains a character that is not allowed.")
    return Target(host.lower(), port, given["user"], given["password"], given["dbname"])


# ---- Keeping the address secret ----

def _key():
    """32 random bytes from the server's settings, or None when databases cannot be connected here."""
    try:
        key = base64.urlsafe_b64decode(os.getenv("CONNECTIONS_KEY") or "")
    except (binascii.Error, ValueError):
        return None
    return key if len(key) == 32 else None


def available():
    return _key() is not None


def seal(target, workspace):
    """Encrypt an address. It can only be opened again for the same workspace."""
    nonce = os.urandom(12)
    return nonce + AESGCM(_key()).encrypt(nonce, json.dumps(asdict(target)).encode(), workspace.encode())


def unseal(secret, workspace):
    try:
        if not available():
            raise ValueError
        return Target(**json.loads(AESGCM(_key()).decrypt(secret[:12], secret[12:], workspace.encode())))
    except (InvalidTag, ValueError):
        raise ConnectionFailed("The saved password can no longer be read. Remove the connection and add it again.") from None


# ---- Memory shared by all questions ----

class Memory:
    """Every reading reserves the most it could take, then gives back what it did not need. The rest is held until the question ends.

    A workspace reads once at a time, so that one of them cannot keep all others waiting.
    """

    def __init__(self, most=ALL_SIZE):
        self.free, self.waiting, self.reads = most, deque(), set()

    def _change(self, by):
        self.free += by
        for turn in self.waiting:
            if not turn.done():
                turn.set_result(None)

    @asynccontextmanager
    async def reading(self, workspace):
        """Yields a function that takes the size really used."""
        try:
            async with asyncio.timeout(WAIT):
                while self.free < MAX_SIZE or workspace in self.reads:
                    turn = asyncio.get_running_loop().create_future()
                    self.waiting.append(turn)
                    try:
                        await turn
                    finally:
                        self.waiting.remove(turn)
        except TimeoutError:
            raise ConnectionFailed("Many databases are being read right now. Please try again in a moment.") from None
        held = MAX_SIZE
        self.free -= held
        self.reads.add(workspace)
        done = False

        def used(size):
            nonlocal held, done
            if not done:
                self.reads.discard(workspace)
            kept = min(held, size)
            done, held, back = True, kept, held - kept
            self._change(back)
        try:
            yield used
        finally:
            used(0)


# ---- Connecting ----

def local_allowed():
    """For development only. On a hosted server this would open its private network to everybody."""
    return os.getenv("ALLOW_LOCAL_DATABASES") == "1" and not os.getenv("VERCEL")


async def _public_address(host):
    """Resolve the host once and return an address on the public internet. The connection then uses exactly this one."""
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise ConnectionFailed("There is no server with this name. Check the host in the address.") from None
    addresses = [ipaddress.ip_address(entry[4][0]) for entry in found if entry[0] == socket.AF_INET]
    if not addresses:
        raise ConnectionFailed("This server can only be reached over IPv6. Use the address of its connection pooler instead.")
    if any(not a.is_global or a.is_multicast for a in addresses):
        raise ConnectionFailed("This server is on a private network. xl.ai can only reach databases on the public internet.")
    return str(addresses[0])


def _why(error):
    said = str(error).lower()
    if "password authentication failed" in said or "authentication failed" in said:
        return "The database did not accept this user and password."
    if "database" in said and "does not exist" in said:
        return "The server has no database with this name."
    if "does not support ssl" in said:
        return "The server does not offer an encrypted connection, which xl.ai requires."
    if "authentication method" in said:
        return "The server asks for the password in an unsafe way. It must use SCRAM, the standard since Postgres 14."
    return "The database could not be reached. Check the address, and that it accepts connections from the internet."


async def settings_for(target, verified, local):
    """Everything the driver needs to connect, after checking where the address leads."""
    # Settings that are left out would come from this server's environment, such as PGPASSWORD or PGOPTIONS.
    settings = {"host": target.host, "port": target.port, "user": target.user, "password": target.password, "dbname": target.database,
                "connect_timeout": CONNECT_SECONDS, "options": "", "client_encoding": "utf8", "application_name": "xl.ai", "gssencmode": "disable", "target_session_attrs": "any"}
    if local:
        settings |= {"sslmode": "prefer"}
    else:
        settings |= {"hostaddr": await _public_address(target.host), "sslmode": "verify-full" if verified else "require",
                     "sslrootcert": certifi.where() if verified else "", "sslcert": "", "sslkey": "", "require_auth": "scram-sha-256"}
    return settings | {"prepare_threshold": None}


def refused(error, verified):
    """The failure of a connection attempt, in words for the user."""
    if verified and "certificate" in str(error).lower():
        return Unproven("This server could not prove its name with a public certificate.")
    return ConnectionFailed(_why(error))


async def _connect(target, verified, local):
    settings = await settings_for(target, verified, local)
    try:
        db = await psycopg.AsyncConnection.connect(**settings)
    except (psycopg.Error, OSError, UnicodeError) as error:
        raise refused(error, verified) from None
    await db.set_isolation_level(psycopg.IsolationLevel.REPEATABLE_READ)  # All tables as of the same moment.
    await db.set_read_only(True)
    return db


def session(seconds):
    return f"SET LOCAL statement_timeout = '{seconds}s'", "SET LOCAL lock_timeout = '3s'", "SET LOCAL datestyle = 'ISO, YMD'"


class Reading:
    """One read-only transaction. Turns every failure into a message for the user."""

    def __init__(self, target, verified, local=False):
        self.given, self.db = (target, verified, local), None

    async def __aenter__(self):
        self.db = await _connect(*self.given)
        try:
            for setting in session(STATEMENT_SECONDS):
                await self.db.execute(setting)
        except BaseException:
            await self.db.close()
            raise
        return self.db

    async def __aexit__(self, *_):
        await self.db.close()  # Without a commit. There is nothing to keep.


def told(error):
    """What the user may know about a failure."""
    if isinstance(error, ConnectionFailed):
        return str(error)
    if isinstance(error, psycopg.errors.InsufficientPrivilege):
        return "This database user may no longer read one of the tables."
    if isinstance(error, (TimeoutError, psycopg.errors.QueryCanceled)):
        return SLOW
    if isinstance(error, psycopg.DataError):  # Such as 31-Feb-2026 in a text column.
        return "Some dates or numbers of this table cannot be read."
    if isinstance(error, MemoryError):
        return LARGE
    if isinstance(error, UnicodeError):
        return "The database holds text that is not valid UTF-8, which xl.ai cannot read."
    return "The connection to the database was lost. Please try again."


# ---- Looking around and reading ----

LISTED = """
    SELECT n.nspname AS schema, c.relname AS name, c.relkind IN ('v', 'm') AS view, greatest(c.reltuples, -1)::bigint AS rows,
        has_table_privilege(c.oid, 'INSERT') OR has_table_privilege(c.oid, 'UPDATE') OR has_table_privilege(c.oid, 'DELETE')
            OR has_table_privilege(c.oid, 'TRUNCATE') AS writes
    FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND NOT c.relispartition AND n.nspname <> 'information_schema' AND n.nspname !~ '^pg_'
        AND has_schema_privilege(n.oid, 'USAGE') AND has_table_privilege(c.oid, 'SELECT')
    ORDER BY n.nspname <> 'public', n.nspname, c.relname LIMIT %s
"""
COLUMNS = """
    SELECT a.attname, coalesce(b.typname, t.typname)
    FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid = a.attrelid JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_catalog.pg_type t ON t.oid = a.atttypid LEFT JOIN pg_catalog.pg_type b ON b.oid = t.typbasetype AND t.typtype = 'd'
    WHERE n.nspname = %s AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped AND coalesce(b.typname, t.typname) <> 'bytea'
        AND has_column_privilege(c.oid, a.attnum, 'SELECT')
    ORDER BY a.attnum
"""
WRITTEN = {"text", "varchar", "bpchar"}
NAMED_DATE = re.compile(r"(\d{1,2})[- ]([A-Za-z]{3})[- ](\d{4})")
MONTHS = {name: i for i, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
NUMBERS, FLOATS = {"int2", "int4", "int8", "numeric", "money"}, {"float4", "float8"}


async def _look(target, verified, local=False):
    """List the readable tables. Raises Unproven for a server without a public certificate. Only a person may then decide to go on."""
    async with Reading(target, verified, local) as db:
        rows = await (await db.execute(LISTED, (MAX_LISTED,))).fetchall()
    tables = [{"schema": s, "name": n, "view": view, "rows": rows if rows >= 0 else None} for s, n, view, rows, _ in rows[:MAX_LISTED]
              if max(len(s), len(n)) <= 63]
    return {"tables": tables, "can_write": any(row[-1] for row in rows), "verified": verified}


def cell(name, kind):
    """The query part that reads one column as text."""
    column = sql.Identifier(name)
    if kind == "money":
        return sql.SQL("{}::numeric::text").format(column)
    if kind == "timestamptz":
        return sql.SQL("({} AT TIME ZONE 'UTC')::text").format(column)
    if kind in NUMBERS | FLOATS or kind in ("date", "timestamp"):
        return sql.SQL("{}::text").format(column)
    return sql.SQL("left({}::text, {})").format(column, sql.Literal(MAX_CELL))


def _number(value):
    """Plain digits that every column type can hold. Text such as NaN counts as blank."""
    if not value or value in ("NaN", "Infinity", "-Infinity"):
        return ""
    if len(value.partition(".")[2]) <= 12:
        return value
    return format(Decimal(value).quantize(Decimal("1e-12"), ROUND_HALF_EVEN, Context(prec=len(value) + 15)), "f").rstrip("0").rstrip(".")


def _is_iso(value):
    try:
        return bool(TIMESTAMP.fullmatch(value) and date.fromisoformat(value[:10]))
    except ValueError:
        return False


def _named_date(value):
    """2026-12-01 for a text such as 01-Dec-2026, or None. Only month names leave no doubt about the order."""
    found = NAMED_DATE.fullmatch(value)
    try:
        return found and date(int(found[3]), MONTHS[found[2].lower()], int(found[1])).isoformat()
    except (KeyError, ValueError):
        return None


def _written(values):
    """A text column may hold numbers or dates, often after an import of a CSV file. As text, 9 would be more than 10."""
    values = [v.strip() for v in values]
    kind = _column_type(values)
    if kind != "VARCHAR" or not any(values):
        return kind, values
    dates = [v and _named_date(v) for v in values]
    if None not in dates:
        return "DATE", dates
    if "-" in values:  # A common sign for a missing number.
        numbers = ["" if v == "-" else v for v in values]
        if (kind := _column_type(numbers)) == "BIGINT" or kind.startswith("DECIMAL"):
            return kind, numbers
    return "VARCHAR", values


def _typed(kind, values):
    """Type and cells of one column. A column whose values do not fit its type, such as a date in the year 20000, becomes text."""
    if kind in FLOATS:  # Their size varies too much for a fixed number of decimals.
        return "DOUBLE", ["" if v in ("NaN", "Infinity", "-Infinity") else v for v in values]
    if kind in NUMBERS:
        values = [_number(v) for v in values]
        return ("BIGINT" if not any(values) else _column_type(values)), values
    if kind == "date":
        return "DATE" if _column_type(values) == "DATE" or not any(values) else "VARCHAR", values
    if kind == "timestamptz" and any(values) and all(v.endswith(" 18:30:00") and _is_iso(v) for v in values if v):
        # Midnight in India, which is how daily prices from there are often stored. In UTC they would fall on the day before.
        return "DATE", [v and (date.fromisoformat(v[:10]) + timedelta(days=1)).isoformat() for v in values]
    if kind in ("timestamp", "timestamptz"):
        return "TIMESTAMP" if all(_is_iso(v) for v in values if v) else "VARCHAR", values
    return _written(values) if kind in WRITTEN else ("VARCHAR", values)


def _table(name, connection, label, headers, kinds, rows):
    columns = [_typed(kind, [row[i] for row in rows]) for i, kind in enumerate(kinds)]
    return Table(name, label, headers, [kind for kind, _ in columns], [list(row) for row in zip(*(cells for _, cells in columns))] if rows else [], connection)


def full_name(schema, name):
    return name if schema == "public" else f"{schema}.{name}"


def short_name(schema, name):
    return table_name(name.replace(".", "_") if schema == "public" else f"{schema}_{name}".replace(".", "_"))


class _TooLarge(Exception):
    """The table does not fit, so it is sampled instead."""


PLACE = """
    SELECT c.relkind IN ('r', 'p', 'm') AND c.reltuples > 0, greatest(c.reltuples, 0)::bigint
    FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = %s AND c.relname = %s
"""


async def _rows(db, query, room, most=MAX_ROWS):
    """The rows of a query as text. Takes their size from the room."""
    rows = []
    async with db.cursor() as cursor, aclosing(cursor.stream(query)) as stream:
        async for row in stream:
            cells = ["" if value is None else value for value in row]
            room[0] -= sum(sys.getsizeof(cell) for cell in cells if cell) + SLOT * len(cells)  # All blank cells are one object.
            rows.append(cells)
            if len(rows) > most or room[0] < 0:
                raise _TooLarge
    return rows


async def _sample(db, item, columns, connection, label, room):
    """Describe a large table: some of its rows, how many there are, and from when to when its dates go."""
    place = sql.Identifier(item["schema"], item["table"])
    shown = sql.SQL(", ").join(cell(*column) for column in columns)
    countable, about = await (await db.execute(PLACE, (item["schema"], item["table"]))).fetchone()
    rows = []
    if countable and about > 2 * SAMPLE:  # From pages all over the table. The first rows may all be about one day.
        # The same sample every time. Otherwise the examples shown to the model change, and it cannot reuse what it has read before.
        query = sql.SQL("SELECT {} FROM {} TABLESAMPLE SYSTEM ({}) REPEATABLE (0) LIMIT {}").format(shown, place, sql.Literal(round(min(100, 150 * SAMPLE / about), 6)), sql.Literal(SAMPLE))
        rows = await _rows(db, query, room)
    if not rows:
        rows = await _rows(db, sql.SQL("SELECT {} FROM {} LIMIT {}").format(shown, place, sql.Literal(SAMPLE)), room)
    table = _table(item["name"], connection, label, [c[0].strip() for c in columns], [c[1] for c in columns], rows)
    days = [(i, name, kind) for i, (name, kind) in enumerate(columns) if kind in ("date", "timestamp", "timestamptz") and table.types[i] != "VARCHAR"]
    total, ranges = max(about, item.get("rows") or 0, MAX_ROWS + 1), {}
    try:
        async with db.transaction():
            await db.execute(f"SET LOCAL statement_timeout = '{COUNT_SECONDS}s'")
            ends = [sql.SQL("({}({}){})::text").format(sql.SQL(end), sql.Identifier(name), sql.SQL(" AT TIME ZONE 'UTC'" if kind == "timestamptz" else ""))
                    for _, name, kind in days for end in ("min", "max")]
            total, *found = await (await db.execute(sql.SQL("SELECT {} FROM {}").format(sql.SQL(", ").join([sql.SQL("count(*)"), *ends]), place))).fetchone()
        for (i, name, kind), low, high in zip(days, found[::2], found[1::2]):
            kept, values = _typed(kind, [low or "", high or ""])
            if low and kept == table.types[i]:
                ranges[name.strip()] = values
    except psycopg.errors.QueryCanceled:
        pass  # The estimate has to do.
    await db.execute(f"SET LOCAL statement_timeout = '{STATEMENT_SECONDS}s'")
    return replace(table, remote={"schema": item["schema"], "table": item["table"], "rows": total, "ranges": ranges, "columns": columns,
                                  "blank": [h for i, (h, (_, kind)) in enumerate(zip(table.headers, columns)) if kind in WRITTEN and all(row[i] in ("", "-") for row in table.rows)]})


async def _either(db, item, columns, connection, label, room):
    """All rows of a table, or a sample if there are too many."""
    left = room[0]
    try:
        if (item.get("rows") or 0) > MAX_ROWS:  # It was large before, so it is not read up to the limit first.
            sample = await _sample(db, item, columns, connection, label, room)
            if sample.remote["rows"] > MAX_ROWS:
                return sample
        query = sql.SQL("SELECT {} FROM {} LIMIT {}").format(
            sql.SQL(", ").join(cell(*column) for column in columns), sql.Identifier(item["schema"], item["table"]), sql.Literal(MAX_ROWS + 1))
        try:
            async with db.transaction():  # Giving up cancels the query, which would end the whole transaction.
                rows = await _rows(db, query, room)
            return _table(item["name"], connection, label, [c[0].strip() for c in columns], [c[1] for c in columns], rows)
        except _TooLarge:
            room[0] = left
            return await _sample(db, item, columns, connection, label, room)
    except _TooLarge:
        raise ConnectionFailed(f"These tables hold too much to read at once. It ran out at {label}. Choose fewer tables.") from None


async def _read(target, verified, connection, wanted, room, local=False):
    """Read tables, completely if they are small enough. `wanted` holds dicts with schema, table, the name to use in queries, and
    the number of rows if it is known. `room` is a list with the size that is left."""
    found = []
    async with Reading(target, verified, local) as db:
        for item in wanted:
            label = full_name(item["schema"], item["table"])
            columns, seen = [], set()
            for name, kind in await (await db.execute(COLUMNS, (item["schema"], item["table"]))).fetchall():
                if name.strip().casefold() not in seen | {""} and len(name) <= 63:  # DuckDB does not tell "Name" from "name".
                    seen.add(name.strip().casefold())
                    columns.append((name, kind))
            if not columns:
                raise ConnectionFailed(f"The table {label} is no longer there. Choose the tables of this database again.")
            if len(columns) > 200:
                raise ConnectionFailed(f"{label} has more than 200 columns. Make a view with the ones you need and choose that.")
            found.append(await _either(db, item, columns, connection, label, room))
    return found


async def _mark(target, verified, local=False):
    """What changes with every write to this server, or None if something could change without that.

    It is the list of finished and running transactions. Postgres never goes back in it, unlike its counters of changed rows.
    """
    async with Reading(target, verified, local) as db:
        mark, elsewhere, standby = await (await db.execute(
            "SELECT txid_current_snapshot()::text, EXISTS (SELECT 1 FROM pg_catalog.pg_foreign_table), pg_is_in_recovery()")).fetchone()
    return {"mark": None if elsewhere or standby else mark}


async def _price_mark(target, verified, tables, local=False):
    """What changes when prices arrive, or None if that cannot be told: the newest day, how many rows it has, and the size of the table.

    Some hosts, such as Neon, write to their servers themselves, so the list of transactions changes there every few minutes. This
    does not see a correction of an older day that fits into free space. So it is only for prices that everybody may ask about.
    """
    said = []
    async with Reading(target, verified, local) as db:
        for t in tables:
            place, day = sql.Identifier(t["schema"], t["table"]), sql.Identifier(t["day"])
            name = sql.Literal(place.as_string(db))
            found = await (await db.execute(sql.SQL(
                "SELECT d::text, (SELECT count(*) FROM {place} WHERE {day} = d), pg_relation_filenode({name}::regclass), pg_relation_size({name}::regclass) "
                "FROM (SELECT max({day}) AS d FROM {place}) AS newest").format(place=place, day=day, name=name))).fetchone()
            if None in found:  # A view has no size, and an empty table no day.
                return {"mark": None}
            said.append([str(value) for value in found])
    return {"mark": json.dumps(said)}


# ---- The process that connects ----

async def _order(order):
    """Have the reading process do something. Its answer is taken apart in a thread, because it can be large."""
    order["local"] = local_allowed()
    try:
        said = await apart.process(__name__, json.dumps(order).encode(), SECONDS + 5)
    except TimeoutError:
        raise ConnectionFailed(SLOW) from None
    if said is None:
        raise ConnectionFailed(LARGE)
    first, *pieces = said.split(b"\n")
    found = await asyncio.to_thread(json.loads, first)
    for piece in pieces:
        part, table, rows = await asyncio.to_thread(json.loads, piece)
        found["parts"][part]["tables"][table]["rows"] += rows
    return found


async def look(target, verified=True):
    """List the readable tables. Raises Unproven for a server without a public certificate. Only a person may then decide to go on."""
    found = await _order({"look": asdict(target), "verified": verified})
    if "failed" in found:
        raise (Unproven if found["unproven"] else ConnectionFailed)(found["failed"])
    return found


async def read(connections):
    """Read tables of several databases at once. Each connection is a dict with target, verified, name and tables.

    Returns the tables, the messages of the databases that failed, by name, and the size.
    """
    found = await _order({"read": [{**c, "target": asdict(c["target"])} for c in connections], "room": MAX_SIZE})
    tables = [Table(**table) for part in found["parts"] for table in part.get("tables", [])]
    return tables, {c["name"]: part["failed"] for c, part in zip(connections, found["parts"]) if "failed" in part}, found["size"]


async def marks(connections):
    """For each database what shows whether anything was written since. None if that cannot be told for all of them.

    With `tables`, each with the column of its days, only whether new prices have arrived there.
    """
    found = await _order({"mark": [{**c, "target": asdict(c["target"])} for c in connections]})
    said = [part.get("mark") for part in found["parts"]]
    return said if all(said) else None


async def _obey(order):
    if "mark" in order:
        work = [_price_mark(Target(**c["target"]), c["verified"], c["tables"], order["local"]) if c.get("tables") else _mark(Target(**c["target"]), c["verified"], order["local"]) for c in order["mark"]]
    elif "look" in order:
        work = [_look(Target(**order["look"]), order["verified"], order["local"])]
    else:
        room = [order["room"]]
        work = [_read(Target(**c["target"]), c["verified"], c["name"], c["tables"], room, order["local"]) for c in order["read"]]
    work = [asyncio.create_task(one) for one in work]
    await asyncio.wait(work, timeout=SECONDS)  # What is not done by then is left behind when the process ends.
    parts = []
    for one in work:
        error = one.exception() if one.done() else TimeoutError()
        if error:
            parts.append({"failed": told(error), "unproven": isinstance(error, Unproven)})
        else:
            parts.append(one.result())
    if "look" in order:
        return parts[0]
    if "mark" in order:
        return {"parts": parts}
    return {"parts": [p if isinstance(p, dict) else {"tables": [vars(t) | {} for t in p]} for p in parts], "size": order["room"] - max(0, room[0])}


async def _serve():
    order = json.loads(sys.stdin.buffer.read())
    apart.limit(MEMORY, SECONDS + 5)
    found, pieces = await _obey(order), []
    for i, part in enumerate(found.get("parts", [])):
        for j, table in enumerate(part.get("tables", [])):
            rows, table["rows"] = table["rows"], []
            pieces += [(i, j, rows, start) for start in range(0, len(rows), PIECE)]
    sys.stdout.buffer.write(json.dumps(found, ensure_ascii=False).encode())
    for i, j, rows, start in pieces:  # JSON has no line breaks of its own, so every line is a piece.
        sys.stdout.buffer.write(b"\n" + json.dumps([i, j, rows[start:start + PIECE]], ensure_ascii=False).encode())
    sys.stdout.buffer.flush()
    os._exit(0)  # Without waiting for a server that does not answer.


if __name__ == "__main__":
    asyncio.run(_serve())
