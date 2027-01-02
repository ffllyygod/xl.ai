"""Login and isolation. Tokens are signed with a throwaway key that stands in for Clerk's."""
import asyncio
import base64
import json
import os
import time
import unittest
import uuid
from types import SimpleNamespace

import jwt
import psycopg
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from test_api import Scripted, query, search_for
from xlai.api import SAMPLES, create_app
from xlai.auth import Login, NotSignedIn
from xlai.llm import Plan
from xlai.migrate import migrate

DATABASE = os.getenv("TEST_DATABASE_URL")
KEY, OTHER_KEY = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))
ISSUER = "https://test.clerk.accounts.dev"
SITE = "testserver"


def login():
    made = Login("pk_test_" + base64.b64encode(b"test.clerk.accounts.dev$").decode().rstrip("="), [SITE])
    made.keys = SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key=KEY.public_key()))
    return made


def token(user="user_a", key=KEY, algorithm="RS256", **changes):
    now = int(time.time())
    claims = {"sub": user, "iss": ISSUER, "azp": f"http://{SITE}", "exp": now + 60, "nbf": now - 5, "v": 2, **changes}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm=algorithm)


class LoginTests(unittest.TestCase):
    def test_workspace_comes_from_the_token(self):
        self.assertEqual(login().issuer, ISSUER)
        self.assertEqual(login().member(token()).workspace, "user_a")
        member = login().member(token(o={"id": "org_1", "rol": "member"}))
        self.assertEqual((member.user, member.workspace, member.admin), ("user_a", "org_1", False))

    def test_bad_tokens_are_refused(self):
        now = int(time.time())
        unsigned = jwt.encode({"sub": "user_a", "iss": ISSUER, "exp": now + 60, "nbf": now}, None, algorithm="none")
        for reason, bad in {"expired": token(exp=now - 60), "other key": token(key=OTHER_KEY), "unsigned": unsigned, "garbage": "x.y.z",
                            "shared secret": token(key="x" * 40, algorithm="HS256"), "other instance": token(iss="https://evil.example"),
                            "other site": token(azp="https://evil.example"), "no user": token(sub=None), "no expiry": token(exp=None),
                            "unfinished": token(sts="pending"), "early": token(nbf=now + 60), "broken org": token(o={"rol": "admin"})}.items():
            with self.subTest(reason), self.assertRaises(NotSignedIn):
                login().member(bad)

    def test_a_wrong_key_setting_fails_at_start(self):
        for key in ("", "pk_test_%%%", "pk_test_" + base64.b64encode(b"evil.example/path$").decode()):
            with self.subTest(key), self.assertRaises(ValueError):
                Login(key, [SITE])


@unittest.skipUnless(DATABASE, "TEST_DATABASE_URL is not set")
class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        asyncio.run(migrate(DATABASE))

    def setUp(self):
        with psycopg.connect(DATABASE) as db:
            db.execute("DELETE FROM usage")  # The limits count across tests too.
        self.model = Scripted()
        self.app = create_app(self.model, database=DATABASE, login=login())
        client = TestClient(self.app)
        client.__enter__()  # One event loop for the whole test, as on a server.
        self.addCleanup(client.__exit__, None, None, None)
        self.client = client
        self.a, self.b = f"user_{uuid.uuid4().hex}", f"user_{uuid.uuid4().hex}"

    def call(self, who, method, path="", **more):
        headers = {"Authorization": f"Bearer {who if '.' in who else token(who)}"} if who else {}
        return self.client.request(method, f"/api/workspace{path}", headers=headers, **more)

    def add(self, who, name, content):
        return self.call(who, "POST", "/files", params={"name": name}, content=content)

    def ask(self, who, question, thread=None, plans=(), words=("Done.",)):
        self.model.plans, self.model.words, self.model.calls = list(plans), words, []
        response = self.call(who, "POST", "/ask", json={"question": question, "thread": thread or str(uuid.uuid4())})
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]

    def rows(self, sql, *values):
        with psycopg.connect(DATABASE) as db:
            return db.execute(sql, values).fetchall()

    def test_every_private_route_needs_a_login(self):
        spec = [(path, method.upper()) for path, methods in self.app.openapi()["paths"].items() for method in methods
                if path not in ("/api/health", "/api/demo", "/api/demo/stats", "/api/demo/files/{name}", "/api/demo/explore", "/api/ask", "/api/stocks", "/api/stocks/explore", "/api/stocks/ask")]
        self.assertGreaterEqual(len(spec), 6)
        for path, method in spec:
            for headers in ({}, {"Authorization": "Bearer x.y.z"}, {"Cookie": f"__session={token(self.a)}"}):
                with self.subTest(f"{method} {path}", headers=list(headers)):
                    url = path.replace("{id}", str(uuid.uuid4()))
                    self.assertEqual(self.client.request(method, url, headers=headers, params={"name": "a.csv"},
                                                         json={"question": "hello"} if path.endswith("ask") else None).status_code, 401)

    def test_two_accounts_cannot_reach_each_other(self):
        self.assertEqual(self.add(self.a, "salary.csv", b"name,pay\nZoe,4242\n").status_code, 201)
        contract = (SAMPLES / "contract-kestrel.pdf").read_bytes()
        self.assertEqual(self.add(self.a, "secret.pdf", contract).status_code, 201)
        files = {f["name"]: f["id"] for f in self.call(self.a, "GET").json()["files"]}
        self.assertEqual(self.call(self.a, "GET", f"/files/{files['secret.pdf']}").content, contract)

        seen = self.call(self.b, "GET").json()
        self.assertEqual((seen["files"], seen["tables"], seen["documents"]), ([], [], []))
        for id in files.values():
            self.assertEqual(self.call(self.b, "GET", f"/files/{id}").status_code, 404)
            self.assertEqual(self.call(self.b, "DELETE", f"/files/{id}").status_code, 404)
        self.assertEqual(self.ask(self.b, "What does Zoe earn?")[0]["message"], "Add a file first.")

        # With a file of their own, neither the table, the pages nor the conversation of A are reachable.
        self.add(self.b, "notes.txt", b"Nothing about bearings here")
        thread = str(uuid.uuid4())
        self.ask(self.a, "Pay?", thread, [query("SELECT pay FROM salary")], ("4242",))
        self.assertIn("not available", self.ask(self.b, "And then?", thread)[0]["message"])
        events = self.ask(self.b, "Pay?", None, [query("SELECT pay FROM salary")] * 3)
        self.assertNotIn("4242", json.dumps(events))
        events = self.ask(self.b, "Price?", None, [search_for("bearing set price"), Plan(action="cannot_answer", message="No.")])
        self.assertNotIn("23.90", json.dumps([events, self.model.calls]))
        self.call(self.b, "DELETE")
        self.assertEqual(len(self.call(self.a, "GET").json()["files"]), 2)

    def test_same_user_has_separate_data_per_organization(self):
        first, second = (token(self.a, o={"id": f"org_{uuid.uuid4().hex}", "rol": role}) for role in ("admin", "member"))
        self.add(first, "a.csv", b"n\n1")
        self.assertEqual([len(self.call(who, "GET").json()["files"]) for who in (first, second, self.a)], [1, 0, 0])
        self.assertEqual([self.call(who, "DELETE").status_code for who in (second, first)], [403, 204])

    def test_removing_a_file_removes_every_trace(self):
        secret = f"walrus{uuid.uuid4().hex}"
        self.add(self.a, "notes.txt", f"The code word is {secret}".encode())
        self.add(self.a, "t.csv", f"word\n{secret}\n".encode())
        thread = str(uuid.uuid4())
        self.ask(self.a, "Which word?", thread, [search_for("code word"), query("SELECT word FROM t")], (secret,))
        self.assertTrue(self.rows("SELECT 1 FROM checkpoints WHERE thread_id = %s", thread))
        for file in self.call(self.a, "GET").json()["files"]:
            self.assertEqual(self.call(self.a, "DELETE", f"/files/{file['id']}").status_code, 204)
        for table in ("sources", "passages", "tables", "threads", "reports", "checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            with self.subTest(table):
                self.assertEqual(self.rows(f"SELECT 1 FROM {table} t WHERE t::text LIKE %s OR t::text LIKE %s", f"%{secret}%", f"%{thread}%"), [])
        for table in ("checkpoint_blobs", "checkpoint_writes"):  # These hold binary columns.
            self.assertEqual(self.rows(f"SELECT 1 FROM {table} WHERE position(%s::bytea IN blob) > 0", secret.encode()), [])

    def save(self, who, events, title="Weekly"):
        recipe = next(e for e in events if e["type"] == "recipe")
        body = {"title": title, **{k: recipe[k] for k in ("question", "sql", "searches", "definitions", "files")}}
        return self.call(who, "POST", "/reports", json=body).status_code

    def run_report(self, who, id, plans=(), words=("Done.",)):
        self.model.plans, self.model.words, self.model.calls = list(plans), words, []
        text = self.call(who, "POST", f"/reports/{id}/ask", json={}).text
        return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]

    def test_a_report_follows_its_file(self):
        self.add(self.a, "pay.csv", b"name,pay\nZoe,4242\n")
        self.add(self.a, "other.csv", b"n\n1")
        self.assertEqual(self.save(self.a, self.ask(self.a, "Pay?", None, [query("SELECT pay FROM pay")], ("4242",))), 204)
        report, = self.call(self.a, "GET").json()["reports"]
        self.assertEqual((report["title"], report["files"]), ("Weekly", ["pay.csv"]))
        self.assertEqual(self.rows("SELECT 1 FROM reports t WHERE t::text LIKE %s", "%4242%"), [])

        # Next month's file has the same name. The report stays and shows the new rows.
        self.add(self.a, "pay.csv", b"name,pay\nZoe,5000\n")
        events = self.run_report(self.a, report["id"], words=("5000",))
        self.assertEqual(next(e for e in events if e["type"] == "rows")["rows"], [[5000]])
        self.assertEqual((events[-1]["status"], self.model.calls), ("answered", []))

        # Another account can neither run nor delete it.
        self.add(self.b, "pay.csv", b"name,pay\nB,1\n")
        self.assertEqual(self.run_report(self.b, report["id"])[0]["message"], "This report was removed.")
        self.assertEqual(self.call(self.b, "DELETE", f"/reports/{report['id']}").status_code, 404)
        self.assertEqual(self.call(self.b, "GET").json()["reports"], [])

        files = {f["name"]: f["id"] for f in self.call(self.a, "GET").json()["files"]}
        self.call(self.a, "DELETE", f"/files/{files['other.csv']}")
        self.assertEqual(len(self.call(self.a, "GET").json()["reports"]), 1)
        self.call(self.a, "DELETE", f"/files/{files['pay.csv']}")
        self.assertEqual(self.call(self.a, "GET").json()["reports"], [])

    def test_a_report_cannot_carry_a_harmful_query(self):
        self.add(self.a, "pay.csv", b"name,pay\nZoe,4242\n")
        for sql in ("SELECT * FROM read_csv('/etc/passwd')", "DROP TABLE pay", "SELECT * FROM reports"):
            with self.subTest(sql):
                body = {"title": "x", "question": "Pay?", "sql": sql, "searches": [], "definitions": [], "files": []}
                self.assertEqual(self.call(self.a, "POST", "/reports", json=body).status_code, 204)
                id = self.call(self.a, "GET").json()["reports"][0]["id"]
                events = self.run_report(self.a, id, [Plan(action="cannot_answer", message="No.")])
                self.assertNotIn("rows", [e["type"] for e in events])

    def test_definitions(self):
        self.add(self.a, "pay.csv", b"name,pay\nZoe,4242\nAda,90\n")
        define = lambda who, meaning: self.call(who, "POST", "/definitions", json={"term": "High pay", "meaning": meaning}).status_code  # noqa: E731
        self.assertEqual((define(self.a, "Above 100"), define(self.a, " "), define(self.a, "x" * 401)), (204, 422, 422))
        plan = query("SELECT name FROM pay WHERE pay > 100")
        plan.definitions = ["high pay"]
        self.assertEqual(self.save(self.a, self.ask(self.a, "Who has high pay?", None, [plan], ("Zoe",))), 204)
        report = self.call(self.a, "GET").json()["reports"][0]["id"]
        self.run_report(self.a, report)
        self.assertEqual(self.model.calls, [])

        # A changed meaning makes the saved query outdated, so the question is planned again.
        self.assertEqual(self.call(self.a, "POST", "/definitions", json={"term": "high PAY", "meaning": "Above 50"}).status_code, 204)
        self.run_report(self.a, report, [query("SELECT name FROM pay WHERE pay > 50")])
        self.assertEqual(self.model.calls[0]["definitions"], [{"term": "high PAY", "meaning": "Above 50"}])

        found, = self.call(self.a, "GET").json()["definitions"]
        self.assertEqual(self.call(self.b, "GET").json()["definitions"], [])
        self.assertEqual([self.call(who, "DELETE", f"/definitions/{found['id']}").status_code for who in (self.b, self.a, self.a)], [404, 204, 404])
        codes = [self.call(self.a, "POST", "/definitions", json={"term": f"t{i}", "meaning": "m"}).status_code for i in range(41)]
        self.assertEqual(codes, [204] * 40 + [409])

    def test_rows_are_shown_when_only_the_summary_fails(self):
        self.add(self.a, "pay.csv", b"name,pay\nZoe,4242\n")
        self.model.fail_answer = True
        events = self.ask(self.a, "Pay?", None, [query("SELECT pay FROM pay")], ())
        self.assertEqual(events[-1], {"type": "done", "status": "answered", "mode": "rows"})

    def test_limits_hold_and_replacing_is_not_adding(self):
        for i in range(20):
            self.assertEqual(self.add(self.a, f"f{i}.csv", b"n\n1").status_code, 201)
        self.assertEqual(self.add(self.a, "one-more.csv", b"n\n1").status_code, 409)
        self.assertEqual(self.add(self.a, "f0.csv", b"n\n2\n3").status_code, 201)
        table = next(t for t in self.call(self.a, "GET").json()["tables"] if t["file"] == "f0.csv")
        self.assertEqual((table["name"], table["rows"], table["preview"]), ("f0", 2, [["2"], ["3"]]))
        big = b"n\n" + b"123456789\n" * 99_000
        for i in range(12):
            last = self.add(self.b, f"b{i}.csv", big).status_code
        self.assertEqual(last, 201 if 12 * len(big) * 1.2 < 12 * 1024 * 1024 else 409)
        self.assertEqual(self.add(self.b, "c.csv", b"x" * (4 * 1024 * 1024 + 1)).status_code, 413)
        self.assertEqual(self.add(self.b, "c.docx", b"x").status_code, 422)

    def test_question_limit_is_shared_between_instances(self):
        self.add(self.a, "n.csv", b"n\n1")
        self.model.plans = [Plan(action="clarify", message="?")] * 8
        other = create_app(self.model, database=DATABASE, login=login())
        body = {"question": "hello"}
        with TestClient(other) as second:
            codes = [client.post("/api/workspace/ask", json=body, headers={"Authorization": f"Bearer {token(self.a)}"}).status_code
                     for client in (self.client, second) * 4]
        self.assertEqual(codes, [200] * 6 + [429] * 2)


if __name__ == "__main__":
    unittest.main()
