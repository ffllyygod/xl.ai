"""Reads tables from a customer's own Postgres database, live for every question.

The database only ever receives the fixed queries in this file, inside a read-only transaction. SQL written by the model
runs in DuckDB on the rows that were read, as it does for uploaded files.
"""
import asyncio
import base64
import binascii
import ipaddress
import json
import logging
import os
import re
import socket
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, Context, Decimal

import certifi
import psycopg
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from .tables import MAX_ROWS, Table, _column_type, table_name

MAX_TABLES = 20
MAX_TEXT = 24_000_000  # Characters read for one question, over all tables.
MAX_CELL = 1000
MAX_LISTED = 500
CONNECT_SECONDS, STATEMENT_SECONDS, SECONDS = 8, 15, 25
TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(\.\d{1,6})?")
log = logging.getLogger("xlai")


class ConnectionFailed(Exception):
    """The database cannot be used like this. The message is for the user and never quotes the server's own words."""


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


# ---- Connecting ----

def _local_allowed():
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


async def _connect(target, verified):
    local = _local_allowed()
    # Settings that are left out would come from this server's environment, such as PGPASSWORD or PGOPTIONS.
    settings = {"host": target.host, "port": target.port, "user": target.user, "password": target.password, "dbname": target.database,
                "connect_timeout": CONNECT_SECONDS, "options": "", "application_name": "xl.ai", "gssencmode": "disable", "target_session_attrs": "any"}
    if local:
        settings |= {"sslmode": "prefer"}
    else:
        settings |= {"hostaddr": await _public_address(target.host), "sslmode": "verify-full" if verified else "require",
                     "sslrootcert": certifi.where() if verified else "", "sslcert": "", "sslkey": "", "require_auth": "scram-sha-256"}
    try:
        db = await psycopg.AsyncConnection.connect(**settings, prepare_threshold=None)
    except (psycopg.Error, OSError, UnicodeError) as error:
        failed = ConnectionFailed(_why(error))
        failed.certificate = "certificate" in str(error).lower()
        raise failed from None
    await db.set_isolation_level(psycopg.IsolationLevel.REPEATABLE_READ)  # All tables as of the same moment.
    await db.set_read_only(True)
    return db


class _Reading:
    """One read-only transaction. Turns every failure into a message for the user."""

    def __init__(self, target, verified):
        self.target, self.verified, self.db = target, verified, None

    async def __aenter__(self):
        self.db = await _connect(self.target, self.verified)
        try:
            await self.db.execute(f"SET LOCAL statement_timeout = '{STATEMENT_SECONDS}s'")
            await self.db.execute("SET LOCAL lock_timeout = '3s'")
            await self.db.execute("SET LOCAL datestyle = 'ISO, YMD'")
        except BaseException:
            await self.db.close()
            raise
        return self.db

    async def __aexit__(self, *_):
        await self.db.close()  # Without a commit. There is nothing to keep.


def _guarded(work):
    async def run(*given, **named):
        try:
            async with asyncio.timeout(SECONDS):
                return await work(*given, **named)
        except TimeoutError:
            raise ConnectionFailed("The database took too long. Choose fewer or smaller tables.") from None
        except psycopg.errors.InsufficientPrivilege:
            raise ConnectionFailed("This database user may no longer read one of the tables.") from None
        except psycopg.errors.QueryCanceled:
            raise ConnectionFailed("The database took too long. Choose fewer or smaller tables.") from None
        except (psycopg.Error, OSError, UnicodeError) as error:
            log.warning("customer database failed: %s", type(error).__name__)
            raise ConnectionFailed("The connection to the database was lost. Please try again.") from None
    return run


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
    SELECT a.attname, t.typname, a.atttypmod
    FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid = a.attrelid JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_catalog.pg_type t ON t.oid = a.atttypid
    WHERE n.nspname = %s AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped AND t.typname <> 'bytea'
        AND has_column_privilege(c.oid, a.attnum, 'SELECT')
    ORDER BY a.attnum
"""
NUMBERS, FLOATS = {"int2", "int4", "int8", "numeric", "money"}, {"float4", "float8"}


@_guarded
async def look(target, verified=None):
    """List the readable tables. Without `verified`, find out whether the server can prove its name with a certificate."""
    if verified is None:
        try:
            return await _list(target, True)
        except ConnectionFailed as error:
            # Many hosts sign their own certificates. The connection is still encrypted, and the user is told.
            if not getattr(error, "certificate", False):
                raise
            verified = False
    return await _list(target, verified)


async def _list(target, verified):
    async with _Reading(target, verified) as db:
        rows = await (await db.execute(LISTED, (MAX_LISTED,))).fetchall()
    tables = [{"schema": s, "name": n, "view": view, "rows": rows if rows >= 0 else None} for s, n, view, rows, _ in rows]
    return {"tables": tables, "can_write": any(row[-1] for row in rows), "verified": verified}


def _cell(name, kind, modifier):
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


def _typed(kind, values):
    """Type and cells of one column. A column whose values do not fit its type, such as a date in the year 20000, becomes text."""
    if kind in FLOATS:  # Their size varies too much for a fixed number of decimals.
        return "DOUBLE", ["" if v in ("NaN", "Infinity", "-Infinity") else v for v in values]
    if kind in NUMBERS:
        values = [_number(v) for v in values]
        return ("BIGINT" if not any(values) else _column_type(values)), values
    if kind == "date":
        return "DATE" if _column_type(values) == "DATE" or not any(values) else "VARCHAR", values
    if kind in ("timestamp", "timestamptz"):
        return "TIMESTAMP" if all(_is_iso(v) for v in values if v) else "VARCHAR", values
    return "VARCHAR", values


def _table(name, connection, label, headers, kinds, rows):
    columns = [_typed(kind, [row[i] for row in rows]) for i, kind in enumerate(kinds)]
    return Table(name, label, headers, [kind for kind, _ in columns], [list(row) for row in zip(*(cells for _, cells in columns))] if rows else [], connection)


def full_name(schema, name):
    return name if schema == "public" else f"{schema}.{name}"


def short_name(schema, name):
    return table_name(name.replace(".", "_") if schema == "public" else f"{schema}_{name}".replace(".", "_"))


@_guarded
async def read(target, verified, connection, wanted):
    """Read tables completely. `wanted` holds dicts with schema, table and the name to use in queries."""
    found, room = [], MAX_TEXT
    async with _Reading(target, verified) as db:
        for item in wanted:
            label = full_name(item["schema"], item["table"])
            columns, seen = [], set()
            for name, kind, modifier in await (await db.execute(COLUMNS, (item["schema"], item["table"]))).fetchall():
                if name.casefold() not in seen and name.strip():  # DuckDB does not tell "Name" from "name".
                    seen.add(name.casefold())
                    columns.append((name, kind, modifier))
            if not columns:
                raise ConnectionFailed(f"The table {label} is no longer there. Choose the tables of this database again.")
            if len(columns) > 200:
                raise ConnectionFailed(f"{label} has more than 200 columns. Make a view with the ones you need and choose that.")
            query = sql.SQL("SELECT {} FROM {} LIMIT {}").format(
                sql.SQL(", ").join(_cell(*column) for column in columns), sql.Identifier(item["schema"], item["table"]), sql.Literal(MAX_ROWS + 1))
            rows = []
            async with db.cursor() as cursor:
                async for row in cursor.stream(query):
                    cells = ["" if value is None else value for value in row]
                    room -= sum(map(len, cells))
                    rows.append(cells)
                    if len(rows) > MAX_ROWS:
                        raise ConnectionFailed(f"{label} has more than {MAX_ROWS:,} rows. Make a view with the rows you need, such as the last year, and choose that.")
                    if room < 0:
                        raise ConnectionFailed(f"These tables hold too much text to read at once. It ran out at {label}. Choose fewer tables.")
            found.append(await asyncio.to_thread(_table, item["name"], connection, label, [c[0] for c in columns], [c[1] for c in columns], rows))
    return found
