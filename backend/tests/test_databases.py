"""Connected databases, against a second real Postgres database that plays the customer's."""
import asyncio
import base64
import json
import os
import socket
import unittest
import uuid
from unittest.mock import patch
from urllib.parse import quote, urlsplit

import psycopg
from psycopg import sql

from test_accounts import DATABASE, WorkspaceTests as Accounts, token
from test_api import query, search_for
from xlai import databases
from xlai.databases import ConnectionFailed, Target, _number, parse, seal, unseal
from xlai.llm import Plan
from xlai.tables import Engine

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
                asyncio.run(databases.look(Target("db.example.com", 5432, "u", "p", "d"), verified))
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
                asyncio.run(databases.look(Target("db.example.com", 5432, "u", "p", "d")))
        self.assertEqual(tried, ["verify-full"])  # No second try with less care.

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
                GRANT USAGE ON SCHEMA sales TO {cls.shop};
                GRANT SELECT ON orders, sales.targets, recent, empty, nothing, many TO {cls.shop};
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
                         [("public", "empty", False), ("public", "many", False), ("public", "nothing", False), ("public", "orders", False), ("public", "recent", True), ("sales", "targets", False)])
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

    def test_every_kind_of_value_arrives(self):
        async def read():
            return await databases.read(parse(self.address), False, "Shop", [{"schema": s, "table": t, "name": t} for s, t in (("public", "orders"), ("sales", "targets"), ("public", "empty"))])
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
            async with databases._Reading(parse(self.login_as(at.username, at.password)), False) as db:
                await db.execute("DELETE FROM orders")
        with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
            asyncio.run(write())

    def test_what_cannot_work_is_said_at_once(self):
        def refused(*tables, **more):
            answer = self.connect(self.a, *tables, **more)
            self.assertEqual(answer.status_code, 422, answer.text)
            return answer.json()["detail"]
        self.assertIn("more than 100,000 rows", refused("many"))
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
                          self.call(self.b, "DELETE", f"/connections/{id}").status_code], [404, 404, 404])
        self.add(self.b, "own.csv", b"n\n1\n")
        self.assertIn("no longer there", self.ask_about(self.b, [orders], [])[0]["message"])
        self.assertNotIn("orders", json.dumps(self.ask(self.b, "Orders?", None, [Plan(action="cannot_answer", message="No.")]) + [self.model.calls]))
        member = token(self.a, o={"id": f"org_{uuid.uuid4().hex}", "rol": "member"})
        self.assertEqual([self.connect(member, "orders").status_code, self.call(member, "POST", "/connections/look", json={"address": self.address}).status_code,
                          self.call(member, "GET", f"/connections/{id}/tables").status_code, self.call(member, "DELETE", f"/connections/{id}").status_code], [403] * 4)

    def test_tables_can_be_changed_and_the_database_removed(self):
        id = self.connect(self.a, "orders").json()["id"]
        thread = str(uuid.uuid4())
        self.ask(self.a, "How many?", thread, [query("SELECT COUNT(*) AS n FROM orders")], ("2 orders.",))
        self.call(self.a, "POST", "/reports", json={"title": "Orders", "question": "How many?", "sql": "SELECT 1", "searches": [], "definitions": [], "files": ["Shop"]})
        self.assertEqual(len(self.call(self.a, "GET", f"/connections/{id}/tables").json()["tables"]), 6)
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
