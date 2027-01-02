"""Traces, run records and saved answers."""
import asyncio
import json
import unittest
import uuid
from types import SimpleNamespace

import httpx
import openai
import psycopg
from fastapi.testclient import TestClient

from test_accounts import DATABASE, login, token
from test_api import Scripted, query
from test_llm import Chat, Quick
from xlai import saved
from xlai.api import create_app
from xlai.llm import CALLS, GATEWAY, Model, ModelUnavailable, Plan, Tokens, recorded
from xlai.llm import Chat as Priced
from xlai.migrate import migrate
from xlai.tables import read_table
from xlai.trace import Trace


class TraceTests(unittest.TestCase):
    def test_a_step_lasts_until_the_next(self):
        now = [100.0]
        trace = Trace(lambda: now[0])
        for at, event in ((0, {"type": "step", "id": "plan", "label": "Planning"}),
                          (2, {"type": "call", "purpose": "plan", "model": "m", "at": 100.5, "seconds": 1.5, "input": 900, "output": 40, "cached": 700, "cost": .0002, "error": None}),
                          (2, {"type": "step", "id": "answer", "label": "Writing"}), (3, {"type": "token", "text": "secret"}),
                          (4, {"type": "token", "text": "words"})):
            now[0] = 100 + at
            trace.see(event)
        now[0] = 105
        end = trace.end()
        self.assertEqual([(s["id"], s["start"], s["seconds"]) for s in end["spans"]], [("plan", 0, 2), ("answer", 2, 3)])
        self.assertEqual((end["seconds"], end["first_word"], end["input"], end["output"]), (5, 3, 900, 40))
        self.assertEqual((end["cost"], end["calls"][0]["cached"]), (.0002, 700))
        self.assertEqual((end["calls"][0]["start"], end["calls"][0]["step"]), (.5, 0))
        self.assertNotIn("secret", json.dumps(end))

    def test_unknown_tokens_are_not_zero(self):
        self.assertIsNone(Trace().end()["input"])


class CallTests(unittest.TestCase):
    def test_failed_and_repeated_calls_are_recorded(self):
        async def collect(*chats):
            with recorded() as calls:
                try:
                    [_ async for _ in Quick(*chats).answer("?", {})]
                except ModelUnavailable:
                    pass
            return [c["error"] for c in calls]
        self.assertEqual(asyncio.run(collect(Chat(60), Chat("ok"))), ["TimeoutError", None])
        self.assertEqual(asyncio.run(collect(Chat(), Chat())), ["ValueError", "ValueError"])

    def test_reported_tokens_reach_the_running_call(self):
        message = SimpleNamespace(response_metadata={"token_usage": {"cost": 0.0003, "market_cost": 0.0045}}, usage_metadata={"input_tokens": 812, "output_tokens": 33, "total_tokens": 845})
        response = SimpleNamespace(generations=[[SimpleNamespace(message=message)]])

        async def finish():
            with recorded() as calls:
                calls.append({"input": None, "output": None})
                await asyncio.create_task(Tokens().on_llm_end(response))  # The provider library reports from its own task.
                return calls
        self.assertEqual(asyncio.run(finish()), [{"input": 812, "output": 33, "cached": None, "cost": 0.0003, "list": 0.0045}])
        self.assertIsNone(CALLS.get())

    def test_only_the_rules_that_never_change_are_marked_for_the_cache(self):
        messages, tools = [("system", "rules"), ("user", "question")], [{"type": "function", "function": {"name": "plan", "parameters": {"type": "object", "properties": {}}}}]

        def marked(url, **more):
            return ["cache_control" in m for m in Priced(api_key="k", base_url=url, model="m")._get_request_payload(messages, **more)["messages"]]
        self.assertEqual(marked(GATEWAY, tools=tools), [True, False])
        self.assertEqual(marked(GATEWAY), [False, False])
        self.assertEqual(marked("https://other.test/v1", tools=tools), [False, False])  # Another provider may not know it.

    def test_the_price_of_a_streamed_answer_is_kept(self):
        async def send(request):
            pieces = [{"choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}]} for text in ("It ", "is 7.")]
            pieces.append({"choices": [], "usage": {"prompt_tokens": 90, "completion_tokens": 5, "total_tokens": 95, "cost": 3.2e-06, "market_cost": 4.8e-05, "prompt_tokens_details": {"cached_tokens": 64}}})
            body = "".join(f"data: {json.dumps({'id': 'x', 'object': 'chat.completion.chunk', 'created': 1, 'model': 'm', **piece})}\n\n" for piece in pieces)
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body + "data: [DONE]\n\n")

        async def stream():
            async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
                chat = Priced(api_key="k", base_url="https://model.test/v1", model="m", stream_usage=True, callbacks=[Tokens()], http_async_client=client)
                with recorded() as calls:
                    text = "".join([piece async for piece in Model(chat).answer("?", {})])
                    return text, calls
        text, [call] = asyncio.run(stream())
        self.assertEqual((text, call["input"], call["output"], call["cached"], call["cost"], call["list"]), ("It is 7.", 90, 5, 64, 3.2e-06, 4.8e-05))


class SavedTests(unittest.TestCase):
    DONE = {"type": "done", "status": "answered", "mode": "model"}
    ALONE = {"type": "independent"}

    def test_the_version_follows_files_and_definitions(self):
        table = read_table("a.csv", "x\n1\n")
        first = saved.version(None, [table], [], [])
        self.assertEqual(first, saved.version(None, [table], [], []))
        self.assertNotEqual(first, saved.version(None, [read_table("a.csv", "x\n2\n")], [], []))
        self.assertNotEqual(first, saved.version(None, [table], [], [{"term": "x", "meaning": "y"}]))

    def test_only_spelling_details_are_ignored(self):
        self.assertEqual(saved.key("v", "Total  spend?"), saved.key("v", "total spend"))
        self.assertNotEqual(saved.key("v", "Spend above 10"), saved.key("v", "Spend above 1"))
        self.assertNotEqual(saved.key("v", "Total spend"), saved.key("w", "Total spend"))

    def test_only_checked_answers_are_kept_and_drafts_are_dropped(self):
        events = [{"type": "token", "text": "wrong"}, {"type": "restart"}, {"type": "token", "text": "It is "}, {"type": "token", "text": "7."},
                  {"type": "step", "id": "verify", "label": "Checking"}, {"type": "checked", "problems": []}, self.ALONE, self.DONE]
        self.assertEqual([e.get("text", e["type"]) for e in saved.keepable(events)], ["It is 7.", "step", "checked", "done"])
        self.assertIsNone(saved.keepable([{"type": "checked", "problems": ["Not found: 7"]}, self.DONE]))
        for last in ({**self.DONE, "status": "needs_input"}, {**self.DONE, "mode": "exact"}, {"type": "error", "message": ""}):
            self.assertIsNone(saved.keepable([self.ALONE, last]))
        self.assertIsNone(saved.keepable([{"type": "token", "text": "7"}, self.DONE]))
        self.assertIsNone(saved.keepable([{"type": "sql", "sql": "SELECT CURRENT_DATE - due_date"}, self.ALONE, self.DONE]))


@unittest.skipUnless(DATABASE, "TEST_DATABASE_URL is not set")
class RunTests(unittest.TestCase):
    SQL = "SELECT COUNT(*) AS n FROM invoices"

    @classmethod
    def setUpClass(cls):
        asyncio.run(migrate(DATABASE))

    def setUp(self):
        with psycopg.connect(DATABASE) as db:
            for table in ("usage", "answers", "runs"):
                db.execute(f"DELETE FROM {table}")
        self.model = Scripted(words=("There are 132 invoices.",))
        client = TestClient(create_app(self.model, database=DATABASE, login=login()))
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        self.client = client

    def ask(self, question, *plans, thread=None, path="/api/ask", headers=None):
        self.model.plans, self.model.calls = list(plans), []
        response = self.client.post(path, json={"question": question, "thread": thread or str(uuid.uuid4())}, headers=headers)
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]

    def test_a_repeated_question_is_answered_without_the_model(self):
        first = self.ask("How many invoices?", query(self.SQL))
        thread = str(uuid.uuid4())
        again = self.ask("how many  invoices", thread=thread)
        self.assertEqual((again[0]["type"], self.model.calls), ("saved", []))
        shown = lambda events, kind: [e for e in events if e["type"] == kind]
        for kind in ("rows", "sql", "checked", "recipe", "trace", "done"):
            self.assertEqual(shown(first, kind), shown(again, kind))
        self.assertEqual(shown(again, "token")[0]["text"], "There are 132 invoices.")

        # A follow-up knows the saved answer, and asking the same again in that conversation reaches the model.
        self.ask("And how many in May?", query(self.SQL), thread=thread)
        self.assertEqual([t["answer"] for t in self.model.calls[0]["earlier"]], ["There are 132 invoices."])
        self.ask("How many invoices?", query(self.SQL), thread=thread)
        self.assertEqual(len(self.model.calls), 1)

    def test_saved_answers_expire(self):
        self.ask("How many invoices?", query(self.SQL))
        with psycopg.connect(DATABASE) as db:
            db.execute("UPDATE answers SET made_at = now() - interval '8 days'")
        self.assertNotEqual(self.ask("How many invoices?", query(self.SQL))[0]["type"], "saved")
        self.assertEqual(self.ask("How many invoices?")[0]["type"], "saved")

    def test_refused_calls_are_counted(self):
        class Refusing:
            model_name = "m"
            def with_structured_output(self, *_, **__): return self
            async def ainvoke(self, _): raise openai.RateLimitError("", response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=None)
        with TestClient(create_app(Quick(Refusing(), Refusing()), database=DATABASE, login=login())) as client:
            self.assertIn("not available right now", client.post("/api/ask", json={"question": "Why are some late?"}).text)
            self.assertEqual({k: client.get("/api/demo/stats").json()[k] for k in ("calls", "refused", "without_model")},
                             {"calls": 2, "refused": 2, "without_model": 1})

    def test_saved_answers_do_not_use_up_the_shared_limit(self):
        def ask(question, visitor):
            self.model.plans = [query(self.SQL)]
            return self.client.post("/api/ask", json={"question": question}, headers={"x-real-ip": visitor}).status_code
        self.assertEqual([ask("How many invoices?", f"10.0.0.{i}") for i in range(20)], [200] * 20)
        self.assertEqual([ask(f"How many in month {i}?", f"10.0.1.{i}") for i in range(9)], [200] * 7 + [429] * 2)
        self.assertEqual(ask("How many invoices?", "10.0.2.1"), 200)
        self.assertEqual([ask("How many invoices?", "10.0.3.1") for _ in range(7)], [200] * 6 + [429])

    def test_a_question_that_only_looked_like_the_first_is_not_saved(self):
        """Somebody could send a leading question at the same moment, to shape the answer that others get."""
        from unittest.mock import patch

        async def yes(*_):
            return True
        for plans in ([query(self.SQL)], [Plan(action="clarify", message="Which?")]):
            thread = str(uuid.uuid4())
            self.ask("Only count May from now on", *plans, thread=thread)
            with patch("xlai.api.is_new", yes):
                self.ask("How many invoices?", query(self.SQL), thread=thread)
            self.assertNotEqual(self.ask("How many invoices?", query(self.SQL))[0]["type"], "saved")
            with psycopg.connect(DATABASE) as db:
                db.execute("DELETE FROM answers")

    def test_a_follow_up_knows_the_corrected_query(self):
        better = "SELECT COUNT(*) AS n FROM invoices WHERE TRUE"
        words = iter([("There are 999 invoices.",), ("There are 132 invoices.",)])
        original = self.model.answer

        async def answer(*given, **more):
            self.model.words = next(words, self.model.words)
            async for piece in original(*given, **more):
                yield piece
        self.model.answer = answer
        events = self.ask("How many invoices?", query(self.SQL), query(better))
        self.assertEqual(events[-1]["status"], "answered")
        thread = str(uuid.uuid4())
        self.assertEqual(self.ask("How many invoices?", thread=thread)[0]["type"], "saved")
        shown = [e["sql"] for e in events if e["type"] == "sql"]
        self.ask("And in May?", query(self.SQL), thread=thread)
        self.assertEqual(self.model.calls[0]["earlier"][0]["sql"], shown[-1])

    def test_a_doubtful_answer_is_asked_again(self):
        self.model.words = ("There are 999 invoices.",)
        self.assertTrue([e for e in self.ask("How many?", query(self.SQL), query(self.SQL)) if e["type"] == "checked"][0]["problems"])
        self.ask("How many?", query(self.SQL), query(self.SQL))
        self.assertTrue(self.model.calls)

    def test_private_answers_are_used_again_only_in_their_workspace_and_go_with_the_file(self):
        headers = {"Authorization": f"Bearer {token(f'user_{uuid.uuid4().hex}')}"}
        others = {"Authorization": f"Bearer {token(f'user_{uuid.uuid4().hex}')}"}

        def add(who, content=b"id\n1\n"):
            return self.client.post("/api/workspace/files", params={"name": "invoices.csv"}, content=content, headers=who).json()

        def asked(who):
            self.model.words = ("It is 1.",)
            self.ask("How many?", query(self.SQL), path="/api/workspace/ask", headers=who)
            return bool(self.model.calls)

        def kept():
            with psycopg.connect(DATABASE) as db:
                return db.execute("SELECT count(*) FROM answers").fetchone()[0]
        add(headers), add(others)
        self.assertEqual([asked(headers), asked(headers), asked(others)], [True, False, True])
        self.client.post("/api/workspace/definitions", json={"term": "many", "meaning": "the number of rows"}, headers=headers)
        self.assertTrue(asked(headers))
        self.assertEqual(kept(), 3)
        add(headers, b"id\n1\n2\n")
        self.assertEqual(kept(), 1)  # Only what the other workspace got.

    def test_records_count_questions_without_their_content(self):
        for _ in range(2):
            self.ask("How many invoices?", query(self.SQL))
        self.ask("Why is Zoe late?", ModelUnavailable("Timeout"))
        with psycopg.connect(DATABASE) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone(), (3,))
        stats = self.client.get("/api/demo/stats").json()
        self.assertEqual({k: stats[k] for k in ("questions", "saved", "made", "answered", "without_model", "warned")},
                         {"questions": 3, "saved": 1, "made": 1, "answered": 2, "without_model": 1, "warned": 0})
        self.assertEqual(set(stats["steps"]), {"plan", "query", "answer", "verify"})
        with psycopg.connect(DATABASE) as db:
            stored = str(db.execute("SELECT to_jsonb(runs) - 'id' - 'at' FROM runs").fetchall())
        for word in ("Zoe", "invoices"):
            self.assertNotIn(word, stored)
        # The answer's figure as a whole number. A random id, a time or 0.132 seconds may contain the same digits.
        self.assertNotRegex(stored, r"(?<![\w.])132(?![\w.])")


if __name__ == "__main__":
    unittest.main()
