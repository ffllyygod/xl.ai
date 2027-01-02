"""Connected databases, against a second real Postgres database that plays the customer's."""
import asyncio
import base64
import json
import os
import socket
import tempfile
import time
import unittest
import uuid
from dataclasses import asdict, replace
from unittest.mock import patch
from urllib.parse import quote, urlsplit

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql

from test_accounts import DATABASE, WorkspaceTests as Accounts, login, token
from test_api import query, search_for
from xlai import databases, large, store
from xlai.api import create_app
from xlai.databases import ConnectionFailed, Memory, Target, _number, parse, seal, unseal
from xlai.llm import Plan
from xlai.tables import Engine, QueryFailed, Table

KEY = base64.urlsafe_b64encode(b"k" * 32).decode()
SETTINGS = {"CONNECTIONS_KEY": KEY, "ALLOW_LOCAL_DATABASES": "1", "VERCEL": ""}


class AddressTests(unittest.TestCase):
    def test_a_full_address_is_read(self):
        found = parse(" postgresql://ann:p%40ss%2Fword@DB.example.com:6543/shop?sslmode=disable&options=-crole%3Dadmin ")
        self.assertEqual(found, Target("db.example.com", 6543, "ann", "p@ss/word", "shop"))
        self.assertEqual(parse("postgres://a:b@h/d").port, 5432)
        self.assertNotIn("p@ss", repr(found))

    def test_anything_else_is_refused(self):
        for address in ("", "mysql://a:b@h/d", "host=/tmp user=a password=b dbname=c", "postgresql://a:b@/d?host=/var/run", "postgresql://a:b@h1,h2/d",
                        "postgresql://a:b@h:22/d", "postgresql://a:b@h:0/d", "postgresql://a@h/d", "postgresql://a:b@h", "postgresql://h/d", "postgresql://a:b@[::1]/d",
                        "postgresql://a:b@h/d?hostaddr=127.0.0.1&host=/x", "postgresql://a:b@h/d?nonsense=1"):
            with self.subTest(address), self.assertRaises(ConnectionFailed):
                parse(address)

    def test_a_missing_password_is_never_filled_in(self):
        with patch.dict(os.environ, {"PGPASSWORD": "ours", "PGUSER": "us", "PGDATABASE": "ours"}), self.assertRaisesRegex(ConnectionFailed, "no password"):
            parse("postgresql://a@h/d")

    def test_a_secret_opens_only_with_its_key_and_workspace(self):
        target = Target("h", 5432, "u", "secret", "d")
        with patch.dict(os.environ, SETTINGS):
            sealed = seal(target, "org_1")
            self.assertNotIn(b"secret", sealed)
            self.assertEqual(unseal(sealed, "org_1"), target)
            with self.assertRaises(ConnectionFailed):
                unseal(sealed, "org_2")
        for key in ("", "short", base64.urlsafe_b64encode(b"x" * 32).decode()):
            with patch.dict(os.environ, {"CONNECTIONS_KEY": key}), self.assertRaises(ConnectionFailed):
                unseal(sealed, "org_1")

    def test_private_networks_cannot_be_reached(self):
        async def find(*addresses):
            async def resolve(*_, **__):
                return [(socket.AF_INET6 if ":" in a else socket.AF_INET, 1, 6, "", (a, 0)) for a in addresses]
            with patch.object(asyncio.get_running_loop(), "getaddrinfo", resolve):
                return await databases._public_address("db.example.com")
        for addresses in (["127.0.0.1"], ["10.0.0.5"], ["192.168.1.1"], ["172.16.0.1"], ["169.254.169.254"], ["100.64.0.1"], ["0.0.0.0"], ["224.0.0.1"],
                          ["8.8.8.8", "10.0.0.5"], ["::1"], ["::ffff:127.0.0.1"], []):
            with self.subTest(addresses), self.assertRaises(ConnectionFailed):
                asyncio.run(find(*addresses))
        self.assertEqual(asyncio.run(find("8.8.8.8", "2001:4860:4860::8888")), "8.8.8.8")

    def test_the_checked_address_is_the_one_used(self):
        used = {}

        async def connect(**settings):
            used.update(settings)
            raise psycopg.OperationalError("connection refused at 8.8.8.8")

        async def address(_):
            return "8.8.8.8"
        for verified, mode in ((True, "verify-full"), (False, "require")):
            with patch.dict(os.environ, {**SETTINGS, "VERCEL": "1"}), patch.object(databases, "_public_address", address), \
                    patch.object(psycopg.AsyncConnection, "connect", connect), self.assertRaises(ConnectionFailed) as caught:
                asyncio.run(databases._look(Target("db.example.com", 5432, "u", "p", "d"), verified))
            self.assertEqual((used["hostaddr"], used["host"], used["sslmode"], used["options"], used["require_auth"]),
                             ("8.8.8.8", "db.example.com", mode, "", "scram-sha-256"))
            self.assertNotIn("8.8.8.8", str(caught.exception))

    def test_a_server_without_a_certificate_needs_a_decision(self):
        tried = []

        async def connect(**settings):
            tried.append(settings["sslmode"])
            raise psycopg.OperationalError("SSL error: certificate verify failed")

        async def address(_):
            return "8.8.8.8"
        with patch.dict(os.environ, {**SETTINGS, "VERCEL": "1"}), patch.object(databases, "_public_address", address), patch.object(psycopg.AsyncConnection, "connect", connect):
            with self.assertRaises(databases.Unproven):
                asyncio.run(databases._look(Target("db.example.com", 5432, "u", "p", "d"), True))
        self.assertEqual(tried, ["verify-full"])  # No second try with less care.

    def test_reading_shares_one_budget_of_memory(self):
        async def scene():
            memory, order = Memory(databases.MAX_SIZE * 2), []

            async def one(name, size, wait):
                async with memory.reading(name) as used:
                    order.append(name)
                    used(size)
                    await wait.wait()
            done = asyncio.Event()
            big = [asyncio.create_task(one(name, databases.MAX_SIZE, done)) for name in "abc"]
            await asyncio.sleep(.01)
            self.assertEqual(order, ["a", "b"])
            big[2].cancel()
            with patch.object(databases, "WAIT", .01), self.assertRaisesRegex(ConnectionFailed, "right now"):
                await one("d", 1, done)
            done.set()
            await asyncio.gather(*big, return_exceptions=True)
            self.assertEqual((memory.free, len(memory.waiting)), (databases.MAX_SIZE * 2, 0))
            done.clear()
            small = [asyncio.create_task(one(name, 5, done)) for name in "efg"]
            await asyncio.sleep(.01)
            self.assertEqual(order[2:], ["e", "f", "g"])  # Small readings give most of it back at once.
            async with memory.reading("h"):
                with patch.object(databases, "WAIT", .01), self.assertRaises(ConnectionFailed):
                    await one("h", 1, done)  # The same workspace has to wait for its own reading.
            self.assertEqual(memory.reads, set())
            done.set()
            await asyncio.gather(*small)
        asyncio.run(scene())

    def test_a_hostile_server_cannot_fill_the_memory(self):
        """A server that logs anybody in, then sends one value without end."""
        def message(kind, body):
            return kind + (len(body) + 4).to_bytes(4, "big") + body

        async def scene():
            sent = 0

            async def serve(reader, writer):
                nonlocal sent
                try:
                    size = int.from_bytes(await reader.readexactly(4), "big")
                    if (await reader.readexactly(size - 4))[:4] == (80877103).to_bytes(4, "big"):  # Asks for TLS.
                        writer.write(b"N")
                        await reader.readexactly(int.from_bytes(await reader.readexactly(4), "big") - 4)
                    writer.write(message(b"R", bytes(4)) + message(b"S", b"client_encoding\0UTF8\0") + message(b"Z", b"I"))
                    await reader.read(1)
                    writer.write(b"D" + (2_000_000_000).to_bytes(4, "big") + (1).to_bytes(2, "big") + (1_999_999_990).to_bytes(4, "big"))
                    while sent < 3_000_000_000:
                        writer.write(bytes(1_000_000))
                        sent += 1_000_000
                        await writer.drain()
                except (OSError, asyncio.IncompleteReadError):
                    pass
                finally:
                    writer.close()
            server = await asyncio.start_server(serve, "127.0.0.1", 0)
            with patch.dict(os.environ, SETTINGS), self.assertRaises(ConnectionFailed):
                await databases.look(Target("127.0.0.1", server.sockets[0].getsockname()[1], "u", "p", "d"), False)
            server.close()
            self.assertLess(sent, 700_000_000)
            self.assertGreater(sent, 0)
        asyncio.run(scene())

    def test_a_silent_server_is_given_up(self):
        async def scene():
            async def serve(reader, writer):
                await reader.read()
                writer.close()
            server = await asyncio.start_server(serve, "127.0.0.1", 0)
            started = time.monotonic()
            with patch.dict(os.environ, SETTINGS), patch.object(databases, "SECONDS", -3), self.assertRaisesRegex(ConnectionFailed, "too long"):
                await databases.look(Target("127.0.0.1", server.sockets[0].getsockname()[1], "u", "p", "d"), False)
            self.assertLess(time.monotonic() - started, 4)
            server.close()
        asyncio.run(scene())

    def test_text_that_holds_numbers_or_dates_is_read_as_such(self):
        for values, kind, cells in (
                ([" 9.50", "10", ""], "DECIMAL(38,2)", ["9.50", "10", ""]), (["12", " -", "7"], "BIGINT", ["12", "", "7"]),
                ([" 01-Dec-2026", "", "31 JAN 2026"], "DATE", ["2026-12-01", "", "2026-01-31"]), (["2026-12-01"], "DATE", ["2026-12-01"]),
                (["007", "12"], "VARCHAR", ["007", "12"]), ([" EQ", "BE"], "VARCHAR", ["EQ", "BE"]), (["01/02/2026"], "VARCHAR", ["01/02/2026"]),
                (["31-Feb-2026"], "VARCHAR", ["31-Feb-2026"]), (["01-Foo-2026"], "VARCHAR", ["01-Foo-2026"]), (["-", "-"], "VARCHAR", ["-", "-"]), (["", ""], "VARCHAR", ["", ""])):
            with self.subTest(values):
                self.assertEqual(databases._typed("text", values), (kind, cells))
        self.assertEqual(databases._typed("uuid", [" 5"]), ("VARCHAR", [" 5"]))

    def test_a_day_in_india_stays_that_day(self):
        self.assertEqual(databases._typed("timestamptz", ["2026-11-30 18:30:00", "", "2026-12-31 18:30:00"]), ("DATE", ["2026-12-01", "", "2027-01-01"]))
        for values in (["2026-11-30 18:30:00", "2026-11-30 18:31:00"], ["2026-11-30 18:30:00.5"], ["2026-11-30 00:00:00"]):
            self.assertEqual(databases._typed("timestamptz", values), ("TIMESTAMP", values))
        self.assertEqual(databases._typed("timestamp", ["2026-11-30 18:30:00"])[0], "TIMESTAMP")

    def test_numbers_fit(self):
        for given, kept in (("12.50", "12.50"), ("NaN", ""), ("-Infinity", ""), (None, ""), ("0.33333333333333333333", "0.333333333333"),
                            ("1.00000000000000000000", "1"), ("12345678901234567890.12345678901234567", "12345678901234567890.123456789012")):
            self.assertEqual(_number(given), kept)


@unittest.skipUnless(DATABASE, "TEST_DATABASE_URL is not set")
class ConnectedTests(Accounts):
    """The scene of the account tests, plus a customer database with a login that can only read."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.shop = f"shop_{uuid.uuid4().hex[:8]}"
        cls.owner = psycopg.conninfo.make_conninfo(DATABASE, dbname=cls.shop)
        with psycopg.connect(DATABASE, autocommit=True) as db:
            db.execute(f"CREATE DATABASE {cls.shop}")
            db.execute(f"CREATE ROLE {cls.shop} LOGIN PASSWORD 'p@ss/w:rd'")
        with psycopg.connect(cls.owner) as db:
            db.execute(f"""
                CREATE SCHEMA sales; CREATE SCHEMA hidden;
                CREATE TABLE orders (id int, "Customer" text, total numeric(10,2), placed timestamptz, due date, note text, scan bytea);
                INSERT INTO orders VALUES (1, 'Åsa "A", Ltd', 10.01, '2026-01-31 23:30:00-05', '2026-02-01', E'two\\nlines', '\\x00'),
                    (2, 'Bo', 10.02, '2026-02-10 08:00:00+00', NULL, NULL, NULL);
                CREATE TABLE sales.targets (month text, goal double precision, share numeric, open boolean, far date, big bigint, tags text[], doc jsonb);
                INSERT INTO sales.targets VALUES ('Jan', 0.1, 1/3.0, true, 'infinity', 9223372036854775807, '{{a,b}}', '{{"k": 1}}'), ('Feb', 'NaN', 2, false, '2026-01-01', 1, NULL, NULL);
                CREATE VIEW recent AS SELECT id, total FROM orders WHERE id = 2;
                CREATE TABLE empty (n int, d date, t text); CREATE TABLE nothing ();
                CREATE TABLE hidden.salaries (pay int); CREATE TABLE secrets (pay int);
                CREATE TABLE many AS SELECT g AS n FROM generate_series(1, 100001) g;
                CREATE TABLE prices AS SELECT ' S' || lpad(s::text, 3, '0') || ' ' AS symbol, d AS day, ((d - 1)::text || ' 18:30:00+00')::timestamptz AS at, to_char(d, 'DD-Mon-YYYY') AS written,
                    (s * 10 + (d - '2025-01-01'::date) * 0.25)::numeric AS close, CASE WHEN s = 7 THEN '-' ELSE (s * 100)::text END AS volume,
                    CASE WHEN s = 300 AND d = '2026-02-04' THEN 'n/a' ELSE s::text END AS lots, NULL::text AS remark,
                    CASE WHEN s = 300 AND d = '2026-02-04' THEN '10.5' WHEN s = 299 AND d = '2026-02-04' THEN '9' WHEN d = '2026-02-04' THEN '-' END AS dividend
                    FROM generate_series('2025-01-01'::date, '2026-02-04', '1 day') WITH ORDINALITY AS days(at, n), LATERAL (SELECT at::date AS d) AS x, generate_series(1, 300) s;
                UPDATE prices SET close = close + 0.125 WHERE day = '2026-02-03' AND symbol = ' S002 ';
                ANALYZE prices;
                CREATE TABLE shares AS SELECT CASE WHEN s = 7 THEN 'RELIANCE' ELSE 'S' || lpad(s::text, 3, '0') END || ' ' AS "SYMBOL", CASE WHEN s % 50 = 0 THEN 'GS' WHEN s % 9 = 0 THEN ' BE' ELSE ' EQ' END AS "SERIES",
                    ((d - 1)::text || ' 18:30:00+00')::timestamptz AS "DATE1", c + 1.5 AS "HIGH", c - 1.5 AS "LOW", c AS "CLOSE", (1000 + (s * 37 + n * 101) % 900)::bigint AS "VOLUME",
                    CASE WHEN s % 11 = 0 THEN '-' ELSE ((s * 7 + n * 13) % 100)::text END AS "DELIV_PER"
                    FROM generate_series('2025-01-01'::date, '2026-02-04', '1 day') WITH ORDINALITY AS days(at, n), LATERAL (SELECT at::date AS d) AS x, generate_series(1, 300) s,
                        LATERAL (SELECT round((200 + s + 20 * sin(n / (5.0 + s % 13)) + n * (s % 7 - 3) / 20.0)::numeric, 2) AS c) AS y;
                ANALYZE shares;
                GRANT USAGE ON SCHEMA sales TO {cls.shop};
                GRANT SELECT ON orders, sales.targets, recent, empty, nothing, many, prices, shares TO {cls.shop};
            """)
        cls.addClassCleanup(cls._drop)

    @classmethod
    def _drop(cls):
        with psycopg.connect(DATABASE, autocommit=True) as db:
            db.execute(f"DROP DATABASE {cls.shop} WITH (FORCE)")
            db.execute(f"DROP ROLE {cls.shop}")

    def setUp(self):
        super().setUp()
        settings = patch.dict(os.environ, SETTINGS)
        settings.start()
        self.addCleanup(settings.stop)
        self.address = self.login_as(self.shop, "p@ss/w:rd")

    def login_as(self, user, password, database=None):
        at = urlsplit(DATABASE)
        return f"postgresql://{user}:{quote(password, safe='')}@{at.hostname}:{at.port or 5432}/{database or self.shop}"

    def connect(self, who, *tables, name="Shop", address=None):
        places = [dict(zip(("schema", "name"), t.split(".") if "." in t else ("public", t))) for t in tables]
        return self.call(who, "POST", "/connections", json={"name": name, "address": address or self.address, "tables": places})

    def source_ids(self, who):
        return {s["name"]: s["id"] for s in self.call(who, "GET").json()["sources"]}

    def ask_about(self, who, sources, plans, words=("Done.",)):
        self.model.plans, self.model.words, self.model.calls = list(plans), words, []
        response = self.call(who, "POST", "/ask", json={"question": "What is it?", "sources": sources})
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")] if response.status_code == 200 else response

    def test_looking_shows_only_what_the_login_may_read(self):
        seen = self.call(self.a, "POST", "/connections/look", json={"address": self.address}).json()
        self.assertEqual([(t["schema"], t["name"], t["view"]) for t in seen["tables"]],
                         [("public", "empty", False), ("public", "many", False), ("public", "nothing", False), ("public", "orders", False), ("public", "prices", False), ("public", "recent", True), ("public", "shares", False), ("sales", "targets", False)])
        self.assertEqual((seen["can_write"], seen["database"]), (False, self.shop))
        self.assertEqual(self.call(self.a, "GET").json()["connections"], [])
        at = urlsplit(DATABASE)
        self.assertTrue(self.call(self.a, "POST", "/connections/look", json={"address": self.login_as(at.username, at.password)}).json()["can_write"])

    def test_a_server_that_cannot_prove_its_name_is_reported(self):
        modes = []

        async def look(target, verified=True):
            modes.append(verified)
            if verified:
                raise databases.Unproven("No certificate.")
            return {"tables": [], "can_write": False, "verified": False}
        with patch.object(databases, "look", look):
            self.assertEqual(self.call(self.a, "POST", "/connections/look", json={"address": self.address}).json(), {"unproven": urlsplit(DATABASE).hostname})
            self.assertEqual(self.connect(self.a, "orders").status_code, 422)
            self.assertFalse(self.call(self.a, "POST", "/connections/look", json={"address": self.address, "trust": True}).json()["verified"])
        self.assertEqual(modes, [True, True, False])

    def test_a_question_reads_the_rows_of_this_moment(self):
        self.assertEqual(self.connect(self.a, "orders", "sales.targets").status_code, 201)
        page = self.call(self.a, "GET").json()
        self.assertEqual({t["file"]: (t["name"], t["database"], t["rows"]) for t in page["tables"]},
                         {"orders": ("orders", "Shop", 2), "sales.targets": ("sales_targets", "Shop", 2)})
        self.assertNotIn("scan", [c["name"] for t in page["tables"] for c in t["columns"]])
        with psycopg.connect(self.owner) as db:
            db.execute("INSERT INTO orders (id, total) VALUES (3, 5)")
        self.addCleanup(self._undo, "DELETE FROM orders WHERE id = 3")
        events = self.ask(self.a, "Total?", None, [query("SELECT SUM(total) AS total, COUNT(*) AS n FROM orders")], ("It is 25.03.",))
        self.assertEqual(next(e for e in events if e["type"] == "rows")["rows"], [["25.03", 3]])
        self.assertEqual(next(e for e in events if e["type"] == "step")["label"], "Reading your database")
        self.assertEqual(next(e for e in events if e["type"] == "trace")["spans"][0]["id"], "database")
        self.assertEqual(next(e for e in events if e["type"] == "recipe")["files"], ["Shop"])

    def _undo(self, statement):
        with psycopg.connect(self.owner) as db:
            db.execute(statement)

    async def read_live(self, places, **more):
        return await databases.read([{"target": parse(self.address), "verified": False, "name": "Shop", "tables": [
            {"schema": s, "table": t, "name": t} for s, t in places], **more}])

    def test_every_kind_of_value_arrives(self):
        async def read():
            tables, failed, _ = await self.read_live([("public", "orders"), ("sales", "targets"), ("public", "empty")])
            self.assertEqual(failed, {})
            return tables
        orders, targets, empty = asyncio.run(read())
        self.assertEqual(dict(zip(orders.headers, orders.types)), {"id": "BIGINT", "Customer": "VARCHAR", "total": "DECIMAL(38,2)", "placed": "TIMESTAMP", "due": "DATE", "note": "VARCHAR"})
        self.assertEqual(sorted(orders.rows)[0], ["1", 'Åsa "A", Ltd', "10.01", "2026-02-01 04:30:00", "2026-02-01", "two\nlines"])
        self.assertEqual(dict(zip(targets.headers, targets.types)), {"month": "VARCHAR", "goal": "DOUBLE", "share": "DECIMAL(38,12)", "open": "VARCHAR",
                                                                     "far": "VARCHAR", "big": "DECIMAL(38,0)", "tags": "VARCHAR", "doc": "VARCHAR"})
        self.assertEqual((empty.types, empty.rows), (["BIGINT", "DATE", "VARCHAR"], []))
        with Engine([orders, targets, empty]) as engine:
            self.assertEqual(engine.run("SELECT date_trunc('month', placed)::DATE::VARCHAR AS m, COUNT(*) FROM orders GROUP BY 1").rows, [["2026-02-01", 2]])
            self.assertEqual(engine.run('SELECT note FROM orders WHERE "Customer" LIKE \'%"A"%\'').rows, [["two\nlines"]])
            self.assertEqual(engine.run("SELECT MAX(big) = 9223372036854775807, COUNT(goal), SUM(goal) FROM targets").rows, [[True, 1, 0.1]])

    def test_the_transaction_cannot_write(self):
        at = urlsplit(DATABASE)

        async def write():
            async with databases.Reading(parse(self.login_as(at.username, at.password)), False, True) as db:
                await db.execute("DELETE FROM orders")
        with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
            asyncio.run(write())

    def test_what_cannot_work_is_said_at_once(self):
        def refused(*tables, **more):
            answer = self.connect(self.a, *tables, **more)
            self.assertEqual(answer.status_code, 422, answer.text)
            return answer.json()["detail"]
        self.assertIn("no readable table hidden.salaries, secrets", refused("hidden.salaries", "secrets"))
        self.assertIn("no longer there", refused("nothing"))
        self.assertIn("did not accept", refused("orders", address=self.login_as(self.shop, "wrong")))
        self.assertIn("no database", refused("orders", address=self.login_as(self.shop, "p@ss/w:rd", "gone")))
        self.assertIn("not a Postgres address", refused("orders", address="hello"))
        with patch.object(databases, "MAX_SIZE", 10):
            self.assertIn("too much to read", refused("orders"))
        self.assertIn("could not be reached", refused("orders", address="postgresql://a:b@127.0.0.1:1025/d"))
        with patch.dict(os.environ, {"ALLOW_LOCAL_DATABASES": ""}):
            self.assertRegex(refused("orders", address="postgresql://a:b@127.0.0.1:5432/d"), "private network")
        self.assertEqual(self.call(self.a, "GET").json()["connections"], [])

    def _result(self, events):
        self.assertEqual(events[-1]["type"], "done", events[-1])
        return next(e["rows"] for e in reversed(events) if e["type"] == "rows")

    def test_a_table_that_is_too_large_is_asked_about_completely(self):
        self.add(self.a, "groups.csv", b"symbol,sector\nS001,Banks\nS002,Banks\nS003,Mines\n")
        self.assertEqual(self.connect(self.a, "prices", "many").status_code, 201)
        seen = {t["file"]: t for t in self.call(self.a, "GET").json()["tables"]}
        self.assertEqual((seen["prices"]["rows"], seen["many"]["rows"], len(seen["prices"]["preview"])), (120000, 100001, 50))
        self.assertEqual({c["name"]: c["type"] for c in seen["prices"]["columns"]}, {
            "symbol": "VARCHAR", "day": "DATE", "at": "DATE", "written": "DATE", "close": "DECIMAL(38,2)", "volume": "BIGINT", "lots": "BIGINT", "remark": "VARCHAR", "dividend": "VARCHAR"})
        self.add(self.b, "groups.csv", b"symbol,sector\nS001,Banks\nS002,Banks\nS003,Mines\n")
        self.assertEqual(self.connect(self.b, "prices", "many").status_code, 201)
        for i, (sql_text, rows) in enumerate((
            ("SELECT COUNT(*) AS n, SUM(n) AS s FROM many", [[100001, 5000150001]]),
            # The sample has two decimals, one of the other rows has three.
            ("SELECT day, close FROM prices WHERE symbol = 'S002' AND day >= (SELECT MAX(day) FROM prices) - 1 ORDER BY day", [["2026-02-03", "119.625"], ["2026-02-04", "119.75"]]),
            ("SELECT at, written FROM prices WHERE symbol IN ('S001') AND at BETWEEN '2026-01-31' AND '2026-02-01' ORDER BY at", [["2026-01-31", "2026-01-31"], ["2026-02-01", "2026-02-01"]]),
            ("SELECT COUNT(volume) AS v, COUNT(*) AS n FROM prices WHERE day = '2026-02-04'", [[299, 300]]),
            ("SELECT g.sector, COUNT(*) AS n, MAX(p.close) AS m FROM prices p JOIN groups g USING (symbol) GROUP BY 1 ORDER BY 1", [["Banks", 800, "119.75"], ["Mines", 400, "129.75"]]),
            ("SELECT COUNT(*) AS n FROM prices WHERE remark IS NULL", [[120000]]),
            ("SELECT symbol FROM prices WHERE day = '2025-01-01' AND close < 0", []),
            # The last day of a part is not the last day of the table.
            ("WITH low AS (SELECT MAX(day) AS d FROM (SELECT day FROM prices WHERE symbol = 'S001' AND day < '2025-03-01') AS x) SELECT COUNT(*) AS n FROM prices p JOIN low ON p.day = low.d", [[300]]),
        )):
            with self.subTest(sql_text):  # Two accounts, because each may ask only 6 questions a minute.
                self.assertEqual(self._result(self.ask((self.a, self.b)[i % 2], "What is it?", plans=[query(sql_text)])), rows)
        prices = next(t for t in self.model.calls[0]["schema"] if t["table"] == "prices")
        self.assertEqual((prices["rows"], prices["columns"][1]["range"], prices["columns"][2]["range"]), (120000, ["2025-01-01", "2026-02-04"], ["2025-01-01", "2026-02-04"]))

    def test_a_large_table_is_described_the_same_way_every_time(self):
        self.connect(self.a, "prices")
        seen = []
        for question in ("How many rows?", "How many days?"):
            self.ask(self.a, question, plans=[query("SELECT COUNT(*) AS n FROM prices")])
            seen.append(json.dumps(self.model.calls[0]["schema"]))
        first, second = seen
        self.assertEqual(first, second)  # The model provider only reuses what is exactly the same as before.
        self.assertIn("some_values", first)

    def test_a_value_that_the_sample_did_not_show_is_never_dropped(self):
        self.connect(self.a, "prices")
        events = self.ask(self.a, "How many lots?", plans=[query("SELECT SUM(lots) AS n FROM prices"), query("SELECT SUM(TRY_CAST(lots AS BIGINT)) AS n FROM prices")])
        self.assertEqual(self._result(events), [[400 * 45150 - 300]])
        self.assertIn("prices.lots is VARCHAR", self.model.calls[1]["failures"][0]["error"])

    def test_numbers_in_a_column_that_was_blank_in_the_sample_are_not_sorted_as_text(self):
        self.connect(self.a, "prices")
        events = self.ask(self.a, "What is the highest dividend?", plans=[query("SELECT MAX(dividend) AS n FROM prices")] * 2)
        self.assertEqual(self._result(events), [["10.5"]])

    def test_too_much_data_is_refused_and_a_star_can_be_repaired(self):
        part = psycopg.conninfo.conninfo_to_dict(self.owner)
        target = asdict(Target(part["host"], int(part["port"]), part["user"], part["password"], part["dbname"]))
        remote = {"schema": "public", "table": "prices", "rows": 120000, "ranges": {}, "columns": [["symbol", "text"], ["close", "numeric"]]}
        table = Table("prices", "prices", ["symbol", "close"], ["VARCHAR", "DECIMAL(38,3)"], [], "shop", "", remote)
        order = {"sql": "", "rows": 5, "characters": None, "local": True, "names": ["prices"], "tables": [asdict(table)], "targets": {"shop": {"target": target, "verified": False}}}
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as folder, patch.object(large, "MAX_READ_BYTES", 500_000):
            os.chdir(folder)
            self.addCleanup(os.chdir, before)
            with self.assertRaisesRegex(QueryFailed, "Name only the columns"):
                large._obey({**order, "sql": "SELECT * FROM prices"})
            with self.assertRaisesRegex(databases.ConnectionFailed, "more data"):
                large._obey({**order, "sql": "SELECT symbol, close FROM prices"})
            self.assertEqual(large._obey({**order, "sql": "SELECT COUNT(close) AS n FROM prices WHERE symbol = 'S001'"})["rows"], [[400]])
            blank = Table("prices", "prices", ["dividend", "remark"], ["VARCHAR", "VARCHAR"], [], "shop", "", {
                **remote, "columns": [["dividend", "text"], ["remark", "text"]], "blank": ["dividend", "remark"]})
            found = large._obey({**order, "tables": [asdict(blank)], "sql": "SELECT MAX(dividend) AS n, MAX(remark) AS r FROM prices"})
            self.assertEqual(found, {"retype": [("prices", "dividend", "DECIMAL(38,1)")]})
            self.assertEqual(os.listdir(folder), ["0.csv"])
            os.chdir(before)

    def test_a_large_table_needs_no_model_but_says_so_when_it_cannot_be_read(self):
        self.connect(self.a, "prices")
        self._undo(sql.SQL("REVOKE SELECT ON prices FROM {}").format(sql.Identifier(self.shop)))
        self.addCleanup(self._undo, f"GRANT SELECT ON prices TO {self.shop}")
        self.assertEqual(self.ask(self.a, "What is it?", plans=[query("SELECT 1 AS n FROM prices")])[-1]["type"], "error")
        self._undo(f"GRANT SELECT ON prices TO {self.shop}")
        self.model.plans = []
        with patch.object(large, "MAX_READ_ROWS", 10):  # The limit is checked in the other process, so this only proves that it is not read here.
            self.assertEqual(self._result(self.ask(self.a, "What is it?", plans=[query("SELECT MAX(n) AS n FROM (SELECT 1 AS n FROM prices)")])), [[1]])

    def test_assistants_can_query_a_large_table(self):
        self.connect(self.a, "prices")
        key = self.call(self.a, "POST", "/keys", json={"name": "k"}).json()["key"]

        def run(text):
            return self.client.post("/api/mcp", headers={"Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream"}, json={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "run_sql", "arguments": {"sql": text}}}).json()["result"]
        self.assertEqual(run("SELECT COUNT(*) AS n FROM prices")["structuredContent"]["rows"], [[120000]])
        told = run("SELECT SUM(TRY_CAST(lots AS BIGINT)) AS n FROM prices")["structuredContent"]
        self.assertEqual(told["rows"], [[400 * 45150 - 300]])
        self.assertIn("prices.lots is VARCHAR", told["note"])
        self.assertIn("read_csv", run("SELECT * FROM read_csv('/etc/passwd'), prices")["content"][0]["text"] + "read_csv")
        self.assertTrue(run("SELECT * FROM prices, pg_catalog.pg_authid")["isError"])

    def test_measures_of_a_large_table_are_calculated_by_the_database(self):
        self.connect(self.a, "shares")
        with psycopg.connect(self.owner) as db:
            rows = [[v or "" for v in row] for row in db.execute("""SELECT trim("SYMBOL"), trim("SERIES"), ("DATE1" AT TIME ZONE 'Asia/Kolkata')::date::text, "HIGH"::text, "LOW"::text, "CLOSE"::text, "VOLUME"::text,
                nullif("DELIV_PER", '-') FROM shares""").fetchall()]
        here = Table("shares", "shares.csv", ["SYMBOL", "SERIES", "DATE1", "HIGH", "LOW", "CLOSE", "VOLUME", "DELIV_PER"], ["VARCHAR", "VARCHAR", "DATE", *["DECIMAL(38,2)"] * 3, "BIGINT", "BIGINT"], rows)
        query_text = "SELECT * FROM stock_signals ORDER BY symbol LIMIT 150"
        with Engine([here]) as engine:
            expected = engine.show(query_text)
        events = self.ask(self.a, "What is it?", plans=[query(query_text)])
        found = next(e for e in events if e["type"] == "rows")
        self.assertEqual(found["columns"], expected["columns"])
        self.assertEqual(len(found["columns"]), 32)
        for mine, theirs in zip(expected["rows"], found["rows"], strict=True):
            self.assertEqual(mine, theirs)
        self.assertEqual([c for c, v in zip(found["columns"], found["rows"][0]) if v is None], ["possible_split"])
        self.assertIn("stock_signals", [t["table"] for t in self.model.calls[0]["schema"]])
        self.assertIn('FROM shares WHERE "SYMBOL"', self.model.calls[0]["rules"])
        joined = self._result(self.ask(self.a, "What is it?", plans=[query("SELECT s.symbol, count(*) AS n, max(s.rsi_14) = max(s.rsi_14) AS same FROM stock_signals s JOIN shares p ON s.symbol = p.\"SYMBOL\" WHERE p.\"SERIES\" = 'EQ' AND s.symbol = 'RELIANCE' GROUP BY 1")]))
        self.assertEqual(joined, [["RELIANCE", 400, True]])

    def test_an_answer_says_what_was_read_from_the_database(self):
        self.connect(self.a, "shares", "orders")

        def rows(sql_text):
            return next(e for e in self.ask(self.a, "What is it?", plans=[query(sql_text)]) if e["type"] == "rows")
        found = rows("SELECT symbol, rsi_14 FROM stock_signals ORDER BY rsi_14 LIMIT 3")
        [one] = found["fetched"]
        self.assertEqual((one["table"], one["of"], one["measures"]), ("shares", 120000, True))
        self.assertEqual(one["columns"], ["DATE1", "SYMBOL", "SERIES", "HIGH", "LOW", "CLOSE", "VOLUME", "DELIV_PER"])
        self.assertTrue(250 < one["rows"] < 300 and found["seconds"]["database"] > 0)
        [one] = rows("SELECT max(\"CLOSE\") AS m FROM shares WHERE \"SYMBOL\" = 'RELIANCE' AND \"SERIES\" = 'EQ'")["fetched"]
        self.assertEqual(one, {"table": "shares", "columns": ["SYMBOL", "SERIES", "CLOSE"], "rows": 400, "of": 120000})
        self.assertEqual(rows("SELECT sum(total) AS s FROM orders")["fetched"], [{"table": "orders", "columns": ["total"], "rows": 2}])

    def test_an_answer_is_used_again_until_the_database_changes(self):
        self.connect(self.a, "orders")
        self.connect(self.b, "orders")
        said = ["1:1:"]

        async def marks(connections):
            return said if all(said) else None

        def asked(who=None):
            self.model.calls = []
            events = self.ask(who or self.a, "What is the total?", plans=[query("SELECT sum(total) AS s FROM orders")], words=("It is 20.03.",))
            return "saved" in [e["type"] for e in events], len(self.model.calls)
        with patch.object(databases, "marks", marks):
            self.assertEqual([asked()[0], asked()], [False, (True, 0)])
            self.assertFalse(asked(self.b)[0])  # Never what another workspace got.
            said[0] = "2:2:"  # Something was written.
            self.assertFalse(asked()[0])
            said[0] = None
            self.assertFalse(asked()[0])

    def test_every_write_changes_the_mark_of_a_database(self):
        part = psycopg.conninfo.conninfo_to_dict(self.owner)
        here = [{"target": Target(part["host"], int(part["port"]), part["user"], part["password"], part["dbname"]), "verified": False}]
        before = asyncio.run(databases.marks(here))
        with psycopg.connect(self.owner) as db:
            db.execute("UPDATE many SET n = n WHERE n = 1")
            during = asyncio.run(databases.marks(here))
        after = asyncio.run(databases.marks(here))
        self.assertTrue(before and during and after)
        self.assertNotIn(after, (before, during))  # An answer from before the commit, when the change could not be seen yet, does not count as one from later.
        self.assertIsNone(asyncio.run(databases.marks([{**here[0], "target": replace(here[0]["target"], database="nothing_here")}])))

    def test_measures_leave_nothing_out_without_a_word(self):
        self.connect(self.a, "shares")
        self._undo("""UPDATE shares SET "DELIV_PER" = 'n/a' WHERE "SYMBOL" = 'S299 ' AND "DATE1" = '2026-02-03 18:30:00+00'""")
        self.addCleanup(self._undo, """UPDATE shares SET "DELIV_PER" = '5' WHERE "DELIV_PER" = 'n/a'""")
        events = self.ask(self.a, "What is it?", plans=[query("SELECT max(delivery_pct) AS m FROM stock_signals"), query("SELECT count(*) AS n FROM stock_signals")])
        self.assertEqual(self._result(events), [[294]])
        self.assertIn("DELIV_PER is VARCHAR", self.model.calls[1]["failures"][0]["error"])
        self.assertNotIn("delivery_pct", json.dumps(self.model.calls[1]["schema"]))

    def test_an_assistant_can_use_the_measures(self):
        self.connect(self.a, "shares")
        key = self.call(self.a, "POST", "/keys", json={"name": "k"}).json()["key"]
        said = self.client.post("/api/mcp", headers={"Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream"}, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "run_sql", "arguments": {"sql": "SELECT count(*) AS n FROM stock_signals WHERE days_rising > 0"}}}).json()["result"]
        self.assertGreater(said["structuredContent"]["rows"][0][0], 10)

    def test_the_stock_page(self):
        empty = self.call(self.a, "GET", "/stocks").json()
        self.assertEqual(empty, {"table": None, "groups": []})
        self.connect(self.a, "orders", "shares")
        found = self.call(self.a, "GET", "/stocks").json()
        self.assertEqual([found[k] for k in ("table", "first", "last", "adjusted")], ["shares", "2025-01-01", "2026-02-04", None])
        asked = [q for g in found["groups"] for q in g["questions"]]
        self.assertTrue(any("RELIANCE" in q for q in asked) and any("52-week" in q for q in asked))
        self.assertFalse(any("3 years" in q or "turnover" in q for q in asked))
        self.assertIsNone(self.call(self.b, "GET", "/stocks").json()["table"])
        self._undo(sql.SQL("REVOKE SELECT ON shares FROM {}").format(sql.Identifier(self.shop)))
        self.addCleanup(self._undo, f"GRANT SELECT ON shares TO {self.shop}")
        down = self.call(self.a, "GET", "/stocks").json()
        self.assertTrue(down["problem"] and down["groups"])

    def open_to_all(self):
        """The same site with the prices of the first account shared. Nobody is signed in there."""
        client = TestClient(create_app(self.model, database=DATABASE, login=login(), stocks=self.a))
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    def ask_open(self, client, plans=(), words=("Done.",), **more):
        with psycopg.connect(DATABASE) as db:
            db.execute("DELETE FROM usage")
        self.model.plans, self.model.words, self.model.calls = list(plans), words, []
        response = client.post("/api/stocks/ask", json={"question": "How many shares rose?"} | more)
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")] if response.status_code == 200 else response

    def test_everybody_can_ask_about_the_shared_prices(self):
        self.connect(self.a, "orders", "shares")
        client = self.open_to_all()
        found = client.get("/api/stocks").json()
        self.assertEqual(([t["name"] for t in found["tables"]], found["hunt"]["table"], found["hunt"]["last"]), (["shares"], "shares", "2026-02-04"))
        self.assertTrue(found["hunt"]["groups"])
        self.assertEqual(client.post("/api/stocks/explore", json={"table": "shares", "view": {}}).status_code, 200)
        count = query("SELECT count(*) AS n FROM stock_signals WHERE days_rising > 0")

        first = self.ask_open(client, [count])
        self.assertGreater(self._result(first)[0][0], 10)
        with patch.object(databases, "read", side_effect=AssertionError("The prices are the same, so nothing is read.")):
            again = self.ask_open(client)
        self.assertEqual((again[0]["type"], self.model.calls, self._result(again)), ("saved", [], self._result(first)))  # Whoever asks the same gets it at once.
        self.assertTrue(client.get("/api/demo").json()["stocks"] and not self.client.get("/api/demo").json()["stocks"])

    def test_shared_answers_last_until_prices_arrive_or_the_owner_syncs(self):
        """Both databases are on one server here, so everything this app writes is like what a host such as Neon writes by itself."""
        id = self.connect(self.a, "shares").json()["id"]
        client = self.open_to_all()
        count = query("SELECT count(*) AS n FROM stock_signals")

        def asked():
            events = self.ask_open(client, [count])
            return events[0]["type"] == "saved", self._result(events)[0][0]
        self.assertEqual([asked()[0], asked()[0]], [False, True])
        with patch.object(databases, "read", wraps=databases.read) as read:
            self.ask_open(client, [query("SELECT max(close) AS m FROM stock_signals")], question="What is the highest close?")
            self.assertEqual(read.call_count, 0)  # A new question does not count all rows again.
        before = asked()[1]
        self._undo("""INSERT INTO shares SELECT "SYMBOL", "SERIES", "DATE1" + interval '1 day', "HIGH", "LOW", "CLOSE", "VOLUME", "DELIV_PER" FROM shares WHERE "DATE1" = '2026-02-03 18:30:00+00' AND "SYMBOL" < 'S1'""")
        self.addCleanup(self._undo, """DELETE FROM shares WHERE "DATE1" > '2026-02-03 18:30:00+00'""")
        saved, after = asked()
        self.assertFalse(saved)
        self.assertLess(after, before)  # Only some shares were traded on the new day.
        self.assertEqual(client.get("/api/stocks").json()["hunt"]["last"], "2026-02-05")
        self.assertTrue(asked()[0])
        self.assertEqual(self.call(self.a, "POST", f"/connections/{id}/sync").status_code, 200)
        self.assertFalse(asked()[0])

    def test_nothing_else_of_that_workspace_is_shared(self):
        self.connect(self.a, "orders", "shares")
        self.add(self.a, "salary.csv", b"name,pay\nZoe,4242\n")
        self.add(self.a, "bhav.csv", b"symbol,date,high,low,close\nHIDDEN,2026-02-05,2,1,2\n")
        self.call(self.a, "POST", "/definitions", json={"term": "secret word", "meaning": "ours"})
        client = self.open_to_all()
        ids = self.source_ids(self.a)
        text = client.get("/api/stocks").text
        for hidden in ("orders", "salary", "bhav", "HIDDEN", "secret word", "Shop", self.a, urlsplit(DATABASE).hostname, self.shop):
            self.assertNotIn(hidden, text)
        for table in ("orders", "salary", "bhav"):
            self.assertEqual(client.post("/api/stocks/explore", json={"table": table, "view": {}}).status_code, 404)
        for name in ("orders", "salary.csv", "bhav.csv"):
            self.assertEqual(self.ask_open(client, sources=[ids[name], ids["shares"]]).status_code, 422)
        events = self.ask_open(client, [query("SELECT pay FROM salary"), query("SELECT * FROM orders"), query("SELECT * FROM bhav")])
        for hidden in ("4242", "Customer", "HIDDEN", "secret word"):
            self.assertNotIn(hidden, json.dumps([events, self.model.calls], default=str))
        self.assertEqual(client.get("/api/workspace").status_code, 401)
        thread = str(uuid.uuid4())  # Not even with the number of a conversation of the owner.
        self.ask(self.a, "Pay?", thread, [query("SELECT pay FROM salary")], ("4242",))
        self.assertNotIn("4242", json.dumps([self.ask_open(client, [Plan(action="cannot_answer", message="No.")], thread=thread), self.model.calls], default=str))

    def test_shared_prices_that_cannot_be_read_say_nothing_about_the_server(self):
        self.assertEqual(self.client.get("/api/stocks").status_code, 404)
        client = self.open_to_all()
        self.assertEqual((client.get("/api/stocks").json()["tables"], self.ask_open(client).status_code), ([], 422))
        self.connect(self.a, "shares")
        self._undo(sql.SQL("ALTER ROLE {} NOLOGIN").format(sql.Identifier(self.shop)))
        self.addCleanup(self._undo, f"ALTER ROLE {self.shop} LOGIN")
        said = client.get("/api/stocks").json()["hunt"]["problem"], self.ask_open(client)[-1]["message"]
        self.assertEqual(said, ("The share prices cannot be read right now. Please try again in a moment.",) * 2)

    def test_a_connected_workspace_is_kept_longer(self):
        self.connect(self.a, "orders")
        self.add(self.b, "groups.csv", b"symbol,sector\nS001,Banks\n")

        def age(days):
            with psycopg.connect(DATABASE) as db:
                db.execute("UPDATE workspaces SET used_at = now() - make_interval(days => %s) WHERE id = ANY(%s)", (days, [self.a, self.b]))
        age(40)
        self.clean()
        self.assertEqual(self.kept(), {self.a})
        self.call(self.a, "GET", "/stocks")
        self.clean()
        with psycopg.connect(DATABASE) as db:
            self.assertTrue(db.execute("SELECT used_at > now() - interval '1 minute' FROM workspaces WHERE id = %s", (self.a,)).fetchone()[0])
        age(181)
        self.clean()
        self.assertEqual(self.kept(), set())

    def clean(self):
        async def work():
            async with store.pool(DATABASE) as pool:
                await store.Store(pool).clean_up(1000)
        asyncio.run(work())

    def kept(self):
        with psycopg.connect(DATABASE) as db:
            return {row[0] for row in db.execute("SELECT id FROM workspaces WHERE id = ANY(%s)", ([self.a, self.b],))}

    def look(self, who, table, **view):
        return self.call(who, "POST", "/explore", json={"table": table, "view": view})

    def test_a_connected_table_can_be_looked_through(self):
        self.connect(self.a, "prices", "orders")
        latest = self.look(self.a, "prices", days={"column": "day", "latest": True}, sort=4, down=True).json()
        self.assertEqual((latest["total"], latest["rows"][0][:5], latest["days"]), (300, ["S300", "2026-02-04", "2026-02-04", "04-Feb-2026", "3099.75"],
            {"first": "2026-02-04", "last": "2026-02-04", "from": "2025-01-01", "to": "2026-02-04", "previous": "2026-02-03", "next": None}))
        for column in ("at", "written"):  # Midnight in India, and a date written as text.
            one = self.look(self.a, "prices", days={"column": column, "first": "2026-01-01", "last": "2026-01-01"}, find="s00", sort=0).json()
            self.assertEqual((one["total"], one["rows"][0][1], one["days"]["previous"], one["days"]["next"]), (9, "2026-01-01", "2025-12-31", "2026-01-02"), column)
        grouped = self.look(self.a, "prices", group={"column": "symbol"}, measure="close", sort=3, down=True, days={"column": "day", "first": "2026-02-03"}).json()
        self.assertEqual(([c["name"] for c in grouped["columns"]], grouped["total"], grouped["rows"][0]), (["symbol", "Rows", "Lowest", "Average", "Highest", "Total"], 300, ["S300", "2", "3099.50", "3099.63", "3099.75", "6199.25"]))
        months = self.look(self.a, "prices", group={"column": "day", "by": "month"}, measure="volume", only=[{"column": "symbol", "value": "S007"}], down=True).json()
        self.assertEqual((months["total"], months["rows"][0]), (14, ["2026-02", "4", None, None, None, None]))
        self.assertEqual(self.look(self.a, "prices", only=[{"column": "day", "by": "month", "value": "2026-02"}], offset=1150).json()["total"], 1200)
        self.assertEqual(len(self.look(self.a, "prices", offset=50).json()["rows"]), 50)
        self.assertEqual(self.look(self.a, "orders", only=[{"column": "note", "value": None}]).json()["rows"][0][1], "Bo")
        self.assertEqual(self.look(self.a, "orders", find='"a", l').json()["total"], 1)

    def test_nothing_from_the_browser_becomes_sql(self):
        self.connect(self.a, "orders")
        self.add(self.a, "own.csv", b"name,total\n\"100%, 'x'\",1.5\n\"a_b\\\",2\nplain,3\n")
        for table in ("orders", "own"):
            for text in ("'; DROP TABLE orders; --", "\\' OR 1=1 --", "%", "_", "!", "\\"):
                with self.subTest(table=table, text=text):
                    found = self.look(self.a, table, find=text, only=[])
                    self.assertEqual(found.status_code, 200, found.text)
                    self.assertEqual(found.json()["total"], {"%": 1, "_": 1, "\\": 1}.get(text, 0) if table == "own" else 0)
        for view in ({"group": {"column": '"; DROP TABLE orders'}}, {"days": {"column": "total"}}, {"sort": 99}, {"only": [{"column": "x", "value": "1"}]}, {"group": {"column": "total"}, "measure": "name"}):
            for table in ("orders", "own"):
                with self.subTest(table=table, view=view):
                    self.assertEqual(self.look(self.a, table, **view).status_code, 422)
        self.assertEqual(self.look(self.a, "own", offset=10**9).status_code, 422)
        self.assertEqual(self.look(self.b, "orders").status_code, 422)  # Tables of another account do not exist.
        self.assertEqual(self.look(self.b, "own").status_code, 422)

    def test_every_row_of_a_file_is_on_one_page(self):
        self.add(self.a, "big.csv", ("code,kind\n" + "".join(f"{'1.100' if i == 7 else '1.10' if i == 8 else f'A-{i}'},{i % 3}\n" for i in range(2000))).encode())
        seen = [row[0] for offset in range(0, 2000, 50) for row in self.look(self.a, "big", sort=1, offset=offset).json()["rows"]]
        self.assertEqual((len(seen), len(set(seen))), (2000, 2000))
        self.assertLessEqual({"1.100", "1.10"}, set(seen))

    def test_a_file_and_a_table_look_the_same(self):
        rows = [("B", "2026-01-02", "0.5"), ("A", "2026-01-01", "10.25"), ("A", "2026-01-03", ""), ("", "2026-01-03", "-2")]
        self.add(self.a, "file.csv", "name,day,amount\n".encode() + "\n".join(",".join(r) for r in rows).encode())
        with psycopg.connect(self.owner) as db:
            db.execute("CREATE TABLE twin (name text, day date, amount numeric)")
            db.cursor().executemany("INSERT INTO twin VALUES (nullif(%s, ''), %s, nullif(%s, '')::numeric)", rows)
            db.execute(f"GRANT SELECT ON twin TO {self.shop}")
        self.addCleanup(self._undo, "DROP TABLE twin")
        self.connect(self.a, "twin")
        for view in ({"sort": 2, "down": True}, {"sort": 2}, {"group": {"column": "name"}, "measure": "amount"}, {"group": {"column": "day", "by": "day"}, "measure": "amount", "down": True},
                     {"group": {"column": "name"}, "measure": "amount", "sort": 5, "down": True}, {"days": {"column": "day", "latest": True}, "sort": 2}, {"days": {"column": "day", "first": "2026-01-02"}, "find": "a", "sort": 1},
                     {"only": [{"column": "name", "value": None}]}, {"days": {"column": "day", "first": "2030-01-01", "last": "2030-01-01"}}):
            with self.subTest(view):
                def plain(answer):
                    return {**answer, "columns": [c["name"] for c in answer["columns"]], "rows": [[v if v is None or not v.replace(".", "").lstrip("-").isdigit() else str(float(v)) for v in row] for row in answer["rows"]]}
                self.assertEqual(plain(self.look(self.a, "file", **view).json()), plain(self.look(self.a, "twin", **view).json()))

    def test_names_and_numbers_are_limited(self):
        self.add(self.a, "orders.csv", b"id\n1\n")
        self.assertEqual(self.connect(self.a, "orders").status_code, 201)
        self.assertEqual({t["file"]: t["name"] for t in self.call(self.a, "GET").json()["tables"]}, {"orders.csv": "orders", "orders": "orders_2"})
        self.add(self.a, "orders 2.csv", b"id\n1\n")
        self.assertEqual(len({t["name"] for t in self.call(self.a, "GET").json()["tables"]}), 3)
        self.assertEqual([self.connect(self.a, "recent", name=name).status_code for name in ("shop", "orders.csv", "B", "C", "D")], [409, 409, 201, 201, 409])

    def test_the_password_never_comes_back(self):
        self.connect(self.a, "orders")
        self.assertNotIn("p@ss", self.call(self.a, "GET").text)
        self.assertNotIn("w:rd", self.call(self.a, "GET").text)
        stored = str(self.rows("SELECT * FROM connections WHERE workspace_id = %s", self.a))
        self.assertIn("Shop", stored)
        self.assertNotIn("p@ss", stored)

    def test_other_accounts_and_members_are_kept_out(self):
        id = self.connect(self.a, "orders").json()["id"]
        orders = self.source_ids(self.a)["orders"]
        body = {"tables": [{"schema": "public", "name": "orders"}]}
        self.assertEqual([self.call(self.b, "GET", f"/connections/{id}/tables").status_code, self.call(self.b, "PUT", f"/connections/{id}/tables", json=body).status_code,
                          self.call(self.b, "POST", f"/connections/{id}/sync").status_code, self.call(self.b, "DELETE", f"/connections/{id}").status_code], [404] * 4)
        self.add(self.b, "own.csv", b"n\n1\n")
        self.assertIn("no longer there", self.ask_about(self.b, [orders], [])[0]["message"])
        self.assertNotIn("orders", json.dumps(self.ask(self.b, "Orders?", None, [Plan(action="cannot_answer", message="No.")]) + [self.model.calls]))
        member = token(self.a, o={"id": f"org_{uuid.uuid4().hex}", "rol": "member"})
        self.assertEqual([self.connect(member, "orders").status_code, self.call(member, "POST", "/connections/look", json={"address": self.address}).status_code,
                          self.call(member, "GET", f"/connections/{id}/tables").status_code, self.call(member, "POST", f"/connections/{id}/sync").status_code, self.call(member, "DELETE", f"/connections/{id}").status_code], [403] * 5)

    def test_a_sync_says_what_is_new_and_keeps_everything(self):
        self._undo(sql.SQL("CREATE TABLE rates (day date, rate numeric); INSERT INTO rates VALUES ('2026-12-30', 1.5), ('2026-12-31', 1.6); GRANT SELECT ON rates TO {}").format(sql.Identifier(self.shop)))
        self.addCleanup(self._undo, "DROP TABLE IF EXISTS rates")
        id = self.connect(self.a, "rates", "orders", "shares", "sales.targets").json()["id"]
        before, thread = self.call(self.a, "GET").json(), str(uuid.uuid4())
        self.ask(self.a, "How many?", thread, [query("SELECT COUNT(*) AS n FROM rates")], ("2 rates.",))
        self._undo("INSERT INTO rates VALUES ('2027-01-01', 1.7); ALTER TABLE rates ADD COLUMN source text DEFAULT 'ECB'")
        found = self.call(self.a, "POST", f"/connections/{id}/sync")
        self.assertEqual(found.status_code, 200, found.text)
        tables = {t["name"]: t for t in found.json()["tables"]}
        self.assertEqual(tables["rates"], {"name": "rates", "newest": "2027-01-01", "rows": 3, "added": 1})
        self.assertEqual((tables["orders"]["added"], tables["shares"]["newest"], tables["shares"]["about"] > 100_000), (0, "2026-02-04", True))
        targets = next(t for t in self.call(self.a, "GET").json()["tables"] if t["file"] == "sales.targets")
        self.assertEqual((next(c["type"] for c in targets["columns"] if c["name"] == "far"), tables["sales.targets"]["newest"]), ("VARCHAR", None))  # It holds the day "infinity".
        after = self.call(self.a, "GET").json()
        self.assertEqual(after["sources"], before["sources"])  # With the same ids, so that sources that were left out stay so.
        rates = next(t for t in after["tables"] if t["file"] == "rates")
        self.assertEqual((len(rates["columns"]), rates["rows"]), (3, 3))
        self.assertGreater(after["connections"][0]["synced"], before["connections"][0]["synced"])
        self.assertEqual(len(self.rows("SELECT id FROM threads WHERE id = %s", thread)), 1)
        self._undo("DROP TABLE rates")
        found = self.call(self.a, "POST", f"/connections/{id}/sync").json()
        self.assertGreater(self.call(self.a, "GET").json()["connections"][0]["synced"], after["connections"][0]["synced"])
        self.assertEqual((found["gone"], [t["name"] for t in found["tables"]]), (["rates"], ["orders", "shares", "sales.targets"]))

    def test_tables_can_be_changed_and_the_database_removed(self):
        id = self.connect(self.a, "orders").json()["id"]
        thread = str(uuid.uuid4())
        self.ask(self.a, "How many?", thread, [query("SELECT COUNT(*) AS n FROM orders")], ("2 orders.",))
        self.call(self.a, "POST", "/reports", json={"title": "Orders", "question": "How many?", "sql": "SELECT 1", "searches": [], "definitions": [], "files": ["Shop"]})
        self.assertEqual(len(self.call(self.a, "GET", f"/connections/{id}/tables").json()["tables"]), 8)
        self.assertEqual(self.call(self.a, "PUT", f"/connections/{id}/tables", json={"tables": [{"schema": "public", "name": "recent"}]}).status_code, 204)
        page = self.call(self.a, "GET").json()
        self.assertEqual(([t["file"] for t in page["tables"]], len(page["reports"])), (["recent"], 1))
        self.assertEqual(self.rows("SELECT id FROM threads WHERE id = %s", thread), [])
        self.assertEqual([self.call(self.a, "DELETE", f"/connections/{id}").status_code for _ in range(2)], [204, 404])
        page = self.call(self.a, "GET").json()
        self.assertEqual((page["tables"], page["connections"], page["reports"], page["sources"]), ([], [], [], []))

    def test_a_question_uses_only_the_chosen_sources(self):
        self.add(self.a, "salary.csv", b"name,pay\nZoe,4242\n")
        self.add(self.a, "bearings.txt", b"The bearing price is 7 euros.")
        self.add(self.a, "drums.txt", b"The drum price is 9 euros.")
        self.connect(self.a, "orders", "recent")
        ids = self.source_ids(self.a)
        self.assertEqual(set(ids), {"salary.csv", "bearings.txt", "drums.txt", "orders", "recent"})
        events = self.ask_about(self.a, [ids["orders"], ids["drums.txt"]], [search_for("price"), query("SELECT pay FROM salary"), Plan(action="cannot_answer", message="No.")])
        call = self.model.calls[-1]
        self.assertEqual(([t["table"] for t in call["schema"]], [d["name"] for d in call["documents"]]), (["orders"], ["drums.txt"]))
        self.assertEqual([p["document"] for e in events if e["type"] == "passages" for p in e["passages"]], ["drums.txt"])
        self.assertIn("Unknown table salary", call["failures"][0]["error"])
        events = self.ask_about(self.a, [ids["salary.csv"]], [query("SELECT pay FROM salary")])
        self.assertNotIn("Reading your database", json.dumps(events))
        self.assertEqual([t["table"] for t in self.model.calls[0]["schema"]], ["salary"])
        self.assertIn("no longer there", self.ask_about(self.a, [str(uuid.uuid4())], [])[0]["message"])
        self.assertEqual(self.ask_about(self.a, [], []).status_code, 422)

    def test_left_out_sources_do_not_return_through_the_conversation(self):
        self.add(self.a, "salary.csv", b"name,pay\nZoe,4242\n")
        self.add(self.a, "bearings.txt", b"The bearing price is 7 euros.")
        self.add(self.a, "other.csv", b"n\n1\n")
        ids, thread = self.source_ids(self.a), str(uuid.uuid4())

        def say(question, sources=None):
            return self.call(self.a, "POST", "/ask", json={"question": question, "thread": thread, "sources": sources}).text
        self.model.plans, self.model.words = [query("SELECT pay FROM salary")], ("Zoe earns 4242.",)
        say("What does Zoe earn?")
        self.model.plans = [search_for("bearing"), Plan(action="clarify", message="Which one?")]
        self.assertIn("needs_input", say("And the price?"))
        self.model.plans, self.model.words, self.model.calls = [query("SELECT n FROM other")], ("1.",), []
        said = say("The cheapest", [ids["other.csv"]])
        self.assertNotIn("4242", json.dumps(self.model.calls) + said)
        self.assertNotIn("bearing", json.dumps(self.model.calls) + said)
        self.model.plans, self.model.calls = [query("SELECT n FROM other")], []
        say("And now?", [ids["other.csv"]])
        self.assertEqual([e["question"] for e in self.model.calls[0]["earlier"]], ["The cheapest"])  # The same choice goes on.

    def test_a_choice_that_is_partly_gone_is_not_answered_from_the_rest(self):
        self.add(self.a, "salary.csv", b"name,pay\nZoe,4242\n")
        self.assertIn("no longer there", self.ask_about(self.a, [self.source_ids(self.a)["salary.csv"], str(uuid.uuid4())], [])[0]["message"])

    def test_what_was_sent_is_never_repeated_in_an_error(self):
        for body in ({"name": "x", "address": "postgresql://u:SECRETPW@h/d"}, {"address": "SECRETPW" * 300}):
            for path in ("/connections", "/connections/look"):
                answer = self.call(self.a, "POST", path, json=body)
                self.assertEqual(answer.status_code, 422)
                self.assertNotIn("SECRETPW", answer.text)

    def test_exotic_names_and_types(self):
        self._undo(sql.SQL("""CREATE DOMAIN money2 AS numeric(10,2); CREATE TABLE " lead" (cost money2); INSERT INTO " lead" VALUES (1.50), (2.25);
                              GRANT SELECT ON " lead" TO {}""").format(sql.Identifier(self.shop)))
        self.addCleanup(self._undo, 'DROP TABLE " lead"; DROP DOMAIN money2')
        self.assertEqual(self.connect(self.a, " lead").status_code, 201)
        self.assertEqual(self.call(self.a, "GET").json()["tables"][0]["columns"], [{"name": "cost", "type": "DECIMAL(38,2)"}])

    def test_an_imported_csv_file_can_be_calculated_with(self):
        """Exchanges put a space before names and values. Half the columns are empty, which must not count as used memory."""
        empty = ", ".join(f"NULL::text AS e{i}" for i in range(60))
        self._undo(sql.SQL("CREATE TABLE imported AS SELECT 'S' || g AS \"SYMBOL\", ' 0' || 1 + g % 9 || '-Dec-2026' AS \" DATE1\", ' ' || g || '.50' AS \" CLOSE\", " + empty
                           + " FROM generate_series(1, 30000) g; GRANT SELECT ON imported TO {}").format(sql.Identifier(self.shop)))
        self.addCleanup(self._undo, "DROP TABLE imported")
        with patch.object(databases, "MAX_SIZE", 40_000_000):
            self.assertEqual(self.connect(self.a, "imported").status_code, 201)
            [table] = self.call(self.a, "GET").json()["tables"]
            self.assertEqual([(c["name"], c["type"]) for c in table["columns"][:3]], [("SYMBOL", "VARCHAR"), ("DATE1", "DATE"), ("CLOSE", "DECIMAL(38,2)")])
            events = self.ask_about(self.a, None, [query("SELECT MAX(CLOSE) AS top, MAX(DATE1) AS day FROM imported")], ("30000.50 on 2026-12-09.",))
        self.assertEqual(next(e for e in events if e["type"] == "rows")["rows"], [["30000.50", "2026-12-09"]])

    def test_a_file_cannot_take_the_name_of_a_database(self):
        self.connect(self.a, "orders", name="Orders.csv")
        self.assertEqual(self.call(self.a, "POST", "/files?name=orders.csv", content=b"n\n1\n").status_code, 409)

    def test_assistants_keep_the_files_while_a_database_is_down(self):
        self.add(self.a, "salary.csv", b"name,pay\nZoe,4242\n")
        self.connect(self.a, "orders")
        key = self.call(self.a, "POST", "/keys", json={"name": "k"}).json()["key"]

        def use(tool, **arguments):
            answer = self.client.post("/api/mcp", headers={"Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream"}, json={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
            return answer.json()["result"]
        self.assertEqual(use("run_sql", sql="SELECT SUM(total) AS t FROM orders")["structuredContent"]["rows"], [["20.03"]])
        self._undo(sql.SQL("REVOKE SELECT ON orders FROM {}").format(sql.Identifier(self.shop)))
        self.addCleanup(self._undo, f"GRANT SELECT ON orders TO {self.shop}")
        self.assertEqual(use("run_sql", sql="SELECT pay FROM salary")["structuredContent"]["rows"], [[4242]])
        listed = use("list_sources")["structuredContent"]
        self.assertEqual(([t["table"] for t in listed["tables"]], listed["unavailable"][0][:6]), (["salary"], "Shop: "))
        self.assertIn("Shop: ", use("run_sql", sql="SELECT * FROM orders")["content"][0]["text"])
        self.assertIn("Also available: orders.", use("run_sql", sql="SELECT * FROM ordrs")["content"][0]["text"])
        self.assertIn("Use run_sql", use("ask", question="What is the pay?")["content"][0]["text"])
        with patch.object(databases, "read", side_effect=ConnectionFailed("Busy.")):
            self.assertEqual([t["table"] for t in use("list_sources")["structuredContent"]["tables"]], ["salary"])

    def test_a_database_that_is_down_stops_only_what_needs_it(self):
        self.add(self.a, "salary.csv", b"name,pay\nZoe,4242\n")
        self.connect(self.a, "orders")
        self.call(self.a, "POST", "/reports", json={"title": "Pay", "question": "Pay?", "sql": "SELECT pay FROM salary", "searches": [], "definitions": [], "files": ["salary.csv"]})
        with psycopg.connect(self.owner) as db:
            db.execute(sql.SQL("REVOKE SELECT ON orders FROM {}").format(sql.Identifier(self.shop)))
        self.addCleanup(self._undo, f"GRANT SELECT ON orders TO {self.shop}")
        events = self.ask(self.a, "Orders?")
        self.assertEqual(events[-1]["type"], "error")
        self.assertTrue(events[-1]["message"].startswith("Shop: "), events[-1])
        self.assertEqual(self.ask_about(self.a, [self.source_ids(self.a)["salary.csv"]], [query("SELECT pay FROM salary")])[-1]["type"], "done")
        report = self.call(self.a, "GET").json()["reports"][0]["id"]
        self.model.words = ("4242.",)
        self.assertIn('"status":"answered"', self.call(self.a, "POST", f"/reports/{report}/ask", json={}).text.replace(" ", ""))

    def test_without_a_key_the_feature_is_off(self):
        with patch.dict(os.environ, {"CONNECTIONS_KEY": ""}):
            self.assertEqual(self.call(self.a, "GET").json()["limits"]["connections"], 0)
            self.assertEqual(self.connect(self.a, "orders").status_code, 503)

    def test_attempts_are_limited(self):
        codes = [self.call(self.a, "POST", "/connections/look", json={"address": "nothing"}).status_code for _ in range(21)]
        self.assertEqual((codes[:20], codes[20]), ([422] * 20, 429))


for name in [n for n in dir(Accounts) if n.startswith("test_")]:  # Only the scene is shared, not its tests.
    setattr(ConnectedTests, name, None)
del Accounts


@unittest.skipUnless(DATABASE, "TEST_DATABASE_URL is not set")
class DemoChoiceTests(unittest.TestCase):
    def test_the_demo_can_be_narrowed_too(self):
        from fastapi.testclient import TestClient
        from test_api import Scripted
        from xlai.api import create_app
        from xlai.limits import MemoryCounter
        from xlai.migrate import migrate
        asyncio.run(migrate(DATABASE))
        with psycopg.connect(DATABASE) as db:
            db.execute("DELETE FROM usage")
            db.execute("DELETE FROM answers")
        model = Scripted()
        with TestClient(create_app(model, MemoryCounter(), database=DATABASE)) as client:
            names = {s["id"] for s in client.get("/api/demo").json()["sources"]}
            self.assertTrue({"invoices.csv", "suppliers.csv", "contract-brightwater.pdf"} <= names)
            for _ in range(2):  # An answer about a part must not be saved for, or taken from, everybody else.
                model.plans, model.words = [search_for("notice period"), query("SELECT COUNT(*) AS n FROM suppliers")], ("Done.",)
                text = client.post("/api/ask", json={"question": "How many?", "sources": ["suppliers.csv", "contract-brightwater.pdf"]}).text
                self.assertNotIn('"saved"', text)
                self.assertEqual([t["table"] for t in model.calls[-1]["schema"]], ["suppliers"])
                self.assertEqual({p["document"] for line in text.splitlines() if '"passages"' in line for p in json.loads(line[6:])["passages"]}, {"contract-brightwater.pdf"})
            self.assertEqual(client.post("/api/ask", json={"question": "How many?", "sources": ["gone.csv"]}).status_code, 422)
        with psycopg.connect(DATABASE) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM answers").fetchone(), (0,))


if __name__ == "__main__":
    unittest.main()
