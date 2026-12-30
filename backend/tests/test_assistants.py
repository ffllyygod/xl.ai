"""The MCP endpoint, used through the official client over a real connection."""
import asyncio
import json
import threading
import time
import unittest
import uuid

import httpx
import httpx2
import psycopg
import uvicorn
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from test_accounts import DATABASE, SAMPLES, login, token
from test_api import Scripted, query
from xlai.api import create_app
from xlai.limits import MemoryCounter
from xlai.llm import Plan
from xlai.migrate import migrate


class Served(unittest.TestCase):
    """Runs the app on a port of its own, because the official client needs one."""
    DATABASE = None

    def setUp(self):
        self.model = Scripted(words=("There are 132 invoices.",))
        self.server = uvicorn.Server(uvicorn.Config(create_app(self.model, MemoryCounter(), database=self.DATABASE, login=login() if self.DATABASE else None),
                                                    port=0, log_level="error"))
        thread = threading.Thread(target=self.server.run, daemon=True)
        thread.start()
        while not self.server.started:
            time.sleep(.01)
        self.base = f"http://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}"
        self.addCleanup(thread.join, 10)
        self.addCleanup(setattr, self.server, "should_exit", True)

    def use(self, name=None, key=None, **arguments):
        """Call a tool and return its result, or its error text. Without a name, list the tools."""
        async def run():
            async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"} if key else {}) as http:
                async with Client(streamable_http_client(f"{self.base}/api/mcp", http_client=http)) as client:
                    if name is None:
                        return (await client.list_tools()).tools
                    result = await client.call_tool(name, arguments)
                    if result.is_error:
                        return result.content[0].text
                    assert json.loads(result.content[0].text) == result.structured_content
                    return result.structured_content
        return asyncio.run(run())


class DemoTests(Served):
    def test_an_assistant_can_look_around_and_query(self):
        tools = {tool.name: tool for tool in self.use()}
        self.assertEqual(set(tools), {"list_sources", "ask", "run_sql", "search_documents"})
        self.assertTrue(all(tool.annotations.read_only_hint for tool in tools.values()))
        sources = self.use("list_sources")
        self.assertEqual([t["table"] for t in sources["tables"]], ["invoices", "suppliers"])
        found = self.use("run_sql", sql="SELECT COUNT(*) AS n, SUM(total_eur) AS total FROM invoices")
        self.assertEqual((found["rows"][0][0], found["truncated"]), (132, False))
        found = self.use("run_sql", sql="SELECT * FROM invoices")
        self.assertEqual((len(found["rows"]), found["truncated"]), (100, True))

    def test_only_reading_known_tables_is_possible(self):
        for sql in ("DROP TABLE invoices", "SELECT * FROM read_csv('/etc/passwd')", "SELECT 1; SELECT 2", "SELECT * FROM pg_catalog.pg_tables",
                    "COPY invoices TO '/tmp/x'", "SELECT getenv('DATABASE_URL')"):
            with self.subTest(sql):
                self.assertIsInstance(self.use("run_sql", sql=sql), str)

    def test_the_engine_itself_stays_hidden(self):
        for name in ("pg_settings", "duckdb_tables", "sqlite_master"):
            for sql in (f"SELECT * FROM {name}", f"SELECT * FROM {name} WHERE 1 IN (WITH {name} AS (SELECT 1 AS a) SELECT a FROM {name})"):
                with self.subTest(sql):
                    self.assertIsInstance(self.use("run_sql", sql=sql), str)

    def test_expensive_queries_cannot_take_the_server_down(self):
        text = "'" + "x" * 1000 + "'"
        for _ in range(4):
            text = f"replace({text}, 'x', '{'x' * 60}')"
        hungry = ("SELECT x, x, x, x, x, x FROM (SELECT list(a.invoice_id) AS x FROM invoices a, invoices b), invoices", f"SELECT length({text}) AS n FROM invoices")
        started = time.monotonic()
        for sql in hungry:
            with self.subTest(sql[:60]):
                self.assertRegex(str(self.use("run_sql", sql=sql)), "too much memory|too long|too large|Out of Memory|memory")
        self.assertLess(time.monotonic() - started, 40)
        self.assertEqual(self.use("run_sql", sql="SELECT COUNT(*) AS n FROM invoices")["rows"], [[132]])

    def test_infinity_is_valid_json(self):
        self.assertEqual(self.use("run_sql", sql="SELECT CAST('inf' AS DOUBLE) AS n FROM invoices LIMIT 1")["rows"], [["inf"]])

    def test_wrong_arguments_get_a_helpful_answer(self):
        for name, arguments, words in (("run_sql", {}, "Missing argument: sql"), ("run_sql", {"sql": "SELECT 1", "workspace": "x"}, "Unknown argument: workspace"),
                                       ("ask", {"question": 5}, "must be text"), ("ask", {"question": "x" * 501}, "500 characters"),
                                       ("ask", {"question": "How many?", "conversation": "x"}, "earlier answer returned"), ("drop", {}, "There is no tool")):
            with self.subTest(name, **arguments):
                self.assertIn(words, self.use(name, **arguments))

    def test_a_question_and_its_follow_up(self):
        self.model.plans = [query("SELECT COUNT(*) AS n FROM invoices")]
        found = self.use("ask", question="How many invoices?")
        self.assertEqual((found["answer"], found["status"], found["rows"], found["warnings"]), ("There are 132 invoices.", "answered", [[132]], []))
        self.model.plans = [Plan(action="clarify", message="Which year?"), query("SELECT COUNT(*) AS n FROM invoices")]
        found = self.use("ask", question="And of these?", conversation=found["conversation"])
        self.assertEqual((found["answer"], found["status"]), ("Which year?", "needs_input"))
        self.assertEqual(self.use("ask", question="All of them", conversation=found["conversation"])["status"], "answered")

    def test_questions_and_lookups_are_limited(self):
        self.model.plans = [query("SELECT COUNT(*) AS n FROM invoices") for _ in range(6)]
        for _ in range(6):
            self.assertEqual(self.use("ask", question="How many?")["status"], "answered")
        self.assertIn("6 questions a minute", self.use("ask", question="How many?"))
        # Other ways in share the limit of the same visitor.
        self.assertEqual(httpx.post(f"{self.base}/api/ask", json={"question": "How many?"}).status_code, 429)
        answers = [self.use("run_sql", sql="SELECT 1 AS n FROM invoices LIMIT 1") for _ in range(31)]
        self.assertEqual([type(a) for a in answers], [dict] * 30 + [str])

    def test_websites_and_bad_keys_are_refused(self):
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        headers = {"Accept": "application/json, text/event-stream"}
        def status(**more): return httpx.post(f"{self.base}/api/mcp", json=body, headers={**headers, **more}).status_code
        self.assertEqual(status(), 200)
        self.assertEqual(status(Origin="https://evil.example"), 403)
        self.assertEqual([status(Authorization=value) for value in ("Bearer xl_wrong", "Basic abc", "Bearer", "")], [401] * 4)


@unittest.skipUnless(DATABASE, "TEST_DATABASE_URL is not set")
class KeyTests(Served):
    DATABASE = DATABASE

    @classmethod
    def setUpClass(cls):
        asyncio.run(migrate(DATABASE))

    def setUp(self):
        with psycopg.connect(DATABASE) as db:
            db.execute("DELETE FROM usage")
        super().setUp()
        self.a, self.b = f"user_{uuid.uuid4().hex}", f"user_{uuid.uuid4().hex}"

    def call(self, who, method, path="", claims=None, **more):
        return httpx.request(method, f"{self.base}/api/workspace{path}", headers={"Authorization": f"Bearer {token(who, **claims or {})}"}, timeout=20, **more)

    def key(self, who, name="Laptop"):
        return self.call(who, "POST", "/keys", json={"name": name}).json()["key"]

    def test_a_key_opens_only_its_own_workspace(self):
        self.call(self.a, "POST", "/files", params={"name": "salary.csv"}, content=b"name,pay\nZoe,4242\n")
        self.call(self.a, "POST", "/files", params={"name": "secret.pdf"}, content=(SAMPLES / "contract-kestrel.pdf").read_bytes())
        self.call(self.b, "POST", "/files", params={"name": "notes.txt"}, content=b"Nothing about bearings here")
        a, b = self.key(self.a), self.key(self.b)
        self.assertEqual(self.use("run_sql", a, sql="SELECT pay FROM salary")["rows"], [[4242]])
        self.assertEqual({p["name"] for p in self.use("search_documents", a, query="bearing set price")["passages"]}, {"secret.pdf"})
        self.assertEqual({p["name"] for p in self.use("search_documents", b, query="bearing set price")["passages"]}, {"notes.txt"})
        self.assertEqual([d["name"] for d in self.use("list_sources", b)["documents"]], ["notes.txt"])
        for key in (b, None):
            self.assertIn("Unknown table", self.use("run_sql", key, sql="SELECT pay FROM salary"))
        self.model.plans, self.model.words = [query("SELECT pay FROM salary")], ("Zoe earns 4242.",)
        found = self.use("ask", a, question="What does Zoe earn?")
        self.assertEqual(found["answer"], "Zoe earns 4242.")
        self.assertIn("not available", self.use("ask", b, question="And then?", conversation=found["conversation"]))
        # A key is for the assistant only. It does not open the workspace itself.
        self.assertEqual(httpx.get(f"{self.base}/api/workspace", headers={"Authorization": f"Bearer {a}"}).status_code, 401)

    def test_a_wide_workspace_can_still_be_listed(self):
        rows = "\n".join([",".join(f"column_{i}" for i in range(60)), *(",".join(f"category {i} {r}" for i in range(60)) for r in range(8))]).encode()
        for i in range(8):
            self.call(self.a, "POST", "/files", params={"name": f"wide{i}.csv"}, content=rows)
        self.assertEqual(len(self.use("list_sources", self.key(self.a))["tables"]), 8)

    def test_all_keys_of_a_workspace_share_its_limit(self):
        one, two = self.key(self.a), self.key(self.a)
        found = [self.use("search_documents", (one, two)[i % 2], query="nothing") for i in range(31)]
        self.assertEqual([type(f) for f in found], [dict] * 30 + [str])
        self.assertIsInstance(self.use("search_documents", self.key(self.b), query="nothing"), dict)

    def test_removed_and_expired_keys_stop_working(self):
        body = {"json": {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}}
        def works(key): return httpx.post(f"{self.base}/api/mcp", headers={"Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream"}, **body).status_code
        one, two = self.key(self.a, "One"), self.key(self.a, "Two")
        self.assertEqual((works(one), works(two)), (200, 200))
        listed = {k["name"]: k for k in self.call(self.a, "GET").json()["keys"]}
        self.assertEqual(set(listed["One"]), {"id", "name", "made_by", "created_at", "expires_at", "used_at"})
        self.assertEqual(self.call(self.b, "DELETE", f"/keys/{listed['One']['id']}").status_code, 404)
        self.assertEqual(self.call(self.a, "DELETE", f"/keys/{listed['One']['id']}").status_code, 204)
        with psycopg.connect(DATABASE) as db:
            db.execute("UPDATE api_keys SET expires_at = now() WHERE workspace_id = %s", (self.a,))
            self.assertNotIn(two, str(db.execute("SELECT * FROM api_keys").fetchall()))
        self.assertEqual((works(one), works(two)), (401, 401))

    def test_only_admins_manage_keys_and_their_number_is_limited(self):
        organization = f"org_{uuid.uuid4().hex}"
        member, admin = ({"o": {"id": organization, "rol": role}} for role in ("member", "admin"))
        self.assertEqual(self.call(self.a, "POST", "/keys", member, json={"name": "x"}).status_code, 403)
        self.assertEqual([self.call(self.a, "POST", "/keys", admin, json={"name": "x"}).status_code for _ in range(11)], [201] * 10 + [409])
        id = self.call(self.a, "GET", "", member).json()["keys"][0]["id"]
        self.assertEqual(self.call(self.a, "DELETE", f"/keys/{id}", member).status_code, 403)


if __name__ == "__main__":
    unittest.main()
