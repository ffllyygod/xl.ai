import asyncio
import json
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from xlai.api import create_app
from xlai.graph import ask
from xlai.limits import Limiter
from xlai.llm import ModelUnavailable, Plan
from xlai.tables import Engine, read_table

UNRELATED = read_table("stations.csv", "Station,Temperature\nNorth,18\nEast,22\n")


class Scripted:
    """Stands in for the provider: replies with the given plans in order."""

    def __init__(self, *plans, words=("Done", "."), fail_answer=False):
        self.plans, self.words, self.fail_answer = list(plans), words, fail_answer
        self.calls, self.answered_with = [], None

    async def plan(self, question, schema, failures):
        self.calls.append({"question": question, "schema": schema, "failures": list(failures)})
        step = self.plans.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    async def answer(self, question, sql, result):
        self.answered_with = result
        for word in self.words:
            yield word
        if self.fail_answer:
            raise ModelUnavailable("Timeout")


def query(sql):
    return Plan(action="query", sql=sql)


def run(question, tables, model):
    async def collect():
        with Engine(tables) as engine:
            return [event async for event in ask(question, engine, model)]
    return asyncio.run(collect())


def kinds(events):
    return [e["type"] for e in events]


class GraphTests(unittest.TestCase):
    def test_answer_streams_with_its_evidence(self):
        model = Scripted(query('SELECT "Station" FROM stations WHERE "Temperature" > 20'), words=("East ", "is warm."))
        events = run("Which are warm?", [UNRELATED], model)
        self.assertEqual(kinds(events), ["step", "step", "sql", "rows", "step", "token", "token", "done"])
        self.assertEqual(events[3]["rows"], [["East"]])
        self.assertEqual(events[-1]["status"], "answered")

    def test_repair_sees_the_error_then_succeeds(self):
        model = Scripted(query("SELECT * FROM payroll"), query('SELECT COUNT(*) AS n FROM stations'))
        events = run("How many?", [UNRELATED], model)
        self.assertIn("Unknown table payroll", model.calls[1]["failures"][0]["error"])
        self.assertEqual(events[-1]["status"], "answered")

    def test_repair_stops_after_two(self):
        model = Scripted(*[query("DROP TABLE stations")] * 9)
        events = run("Break it", [UNRELATED], model)
        self.assertEqual(len(model.calls), 3)
        self.assertEqual(events[-1]["status"], "failed")
        self.assertNotIn("rows", kinds(events))

    def test_clarify_and_missing_data_run_no_sql(self):
        for action, status in (("clarify", "needs_input"), ("cannot_answer", "not_in_data")):
            events = run("Best?", [UNRELATED], Scripted(Plan(action=action, message="Best by what?")))
            self.assertEqual(events[-1]["status"], status)
            self.assertNotIn("sql", kinds(events))

    def test_model_sees_at_most_fifty_rows(self):
        table = read_table("n.csv", "n\n" + "\n".join(map(str, range(120))))
        model = Scripted(query("SELECT n FROM n"))
        events = run("All", [table], model)
        self.assertEqual(len(events[3]["rows"]), 120)
        self.assertEqual(len(model.answered_with["rows"]), 50)
        self.assertEqual(model.answered_with["row_count"], 120)
        self.assertTrue(model.answered_with["truncated"])


class ApiTests(unittest.TestCase):
    def post(self, model, question, limiter=None):
        client = TestClient(create_app(model, limiter))
        response = client.post("/api/ask", json={"question": question})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        return response, events

    def test_demo_question_over_http(self):
        model = Scripted(query("SELECT SUM(total_eur) AS total FROM invoices"))
        response, events = self.post(model, "Total spend?")
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertRegex(next(e for e in events if e["type"] == "rows")["rows"][0][0], r"^\d+\.\d{2}$")

    def test_exact_mode_covers_a_model_outage(self):
        _, events = self.post(Scripted(ModelUnavailable("RateLimitError")), "Total of total_eur")
        self.assertEqual(events[-1]["mode"], "exact")
        _, events = self.post(Scripted(ModelUnavailable("RateLimitError")), "Why is spend up?")
        self.assertEqual(events[-1]["type"], "error")

    def test_without_a_model_every_suggestion_still_works(self):
        with patch.dict(os.environ, {"LLM_API_KEY": ""}):
            client = TestClient(create_app())
        for question in client.get("/api/demo").json()["questions"]:
            self.assertIn('"mode":"exact"', client.post("/api/ask", json={"question": question}).text.replace(" ", ""))

    def test_interrupted_answer_is_reported(self):
        model = Scripted(query("SELECT 1 AS one FROM suppliers"), fail_answer=True)
        _, events = self.post(model, "Total of total_eur")
        self.assertEqual(events[-1]["type"], "error")
        self.assertNotIn("done", kinds(events))

    def test_limits_and_validation(self):
        limiter = Limiter(per_visitor=1)
        app = TestClient(create_app(Scripted(Plan(action="clarify", message="?")), limiter))
        self.assertEqual(app.post("/api/ask", json={"question": "hi there"}).status_code, 200)
        self.assertEqual(app.post("/api/ask", json={"question": "hi there"}).status_code, 429)
        fresh = TestClient(create_app(Scripted()))
        self.assertEqual(fresh.post("/api/ask", json={"question": "x" * 501}).status_code, 422)

    def test_limiter_window_and_overall_cap(self):
        now = [0.0]
        limiter = Limiter(per_visitor=2, overall=3, window=60, clock=lambda: now[0])
        self.assertEqual([limiter.allow(v) for v in "aaabb"], [True, True, False, True, False])
        now[0] = 61
        self.assertTrue(limiter.allow("a"))
        self.assertEqual(list(limiter.visitors), ["a"])
