import asyncio
import json
import os
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from xlai.api import create_app
from xlai.auth import Member
from xlai.graph import Context, ask, build
from xlai.limits import MemoryCounter, Rule, question_rules, refusal
from xlai.llm import ModelUnavailable, Plan, PlanWithoutSearch, offered
from xlai.store import pool
from xlai.tables import Engine, read_table

UNRELATED = read_table("stations.csv", "Station,Temperature\nNorth,18\nEast,22\n")


class Scripted:
    """Stands in for the provider: replies with the given plans in order."""

    def __init__(self, *plans, words=("Done", "."), fail_answer=False, drafts=()):
        self.plans, self.words, self.fail_answer = list(plans), words, fail_answer
        self.calls, self.answered_with, self.drafts = [], None, list(drafts)

    async def plan(self, question, schema, failures, sent, **known):
        self.calls.append({"question": question, "schema": schema, "failures": list(failures), **known})
        step = self.plans.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    async def answer(self, question, evidence, rules="", sent=None):
        self.answered_with, self.answer_rules = evidence, rules
        for word in self.drafts.pop(0) if self.drafts else self.words:
            yield word
        if self.fail_answer:
            raise ModelUnavailable("Timeout")


def query(sql):
    return Plan(action="query", sql=sql)


async def turn(graph, question, tables, model, search=None, thread="t", definitions=(), report=None):
    with Engine(tables) as engine:
        return [event async for event in ask(graph, thread, question, Context(engine, model, search, definitions=list(definitions)), report)
                if event["type"] != "independent"]  # A note to the server, tested with saved answers.


def run(question, tables, model, search=None, **more):
    return asyncio.run(turn(build(InMemorySaver()), question, tables, model, search, **more))


PAGE = {"name": "limits.pdf", "page": 3, "text": "North station: the limit is 17.5 degrees."}


async def find_page(queries):
    return [PAGE]


def search_for(*words):
    return Plan(action="search", searches=list(words))


def kinds(events):
    return [e["type"] for e in events]


def recipe_of(events):
    recipe = next(e for e in events if e["type"] == "recipe")
    return {"sql": recipe["sql"], "searches": recipe["searches"], "used": recipe["definitions"]}


class ReportTests(unittest.TestCase):
    SQL = """SELECT "Station" FROM stations WHERE "Temperature" > 20"""
    LIMIT = """WITH l(s, top) AS (VALUES ('North', CAST(17.5 AS DECIMAL(18,2)))) SELECT "Station", top FROM stations JOIN l ON s = "Station" """

    def test_a_report_runs_its_query_on_new_rows_without_planning(self):
        report = recipe_of(run("Which are warm?", [UNRELATED], Scripted(query(self.SQL), words=["East."])))
        later = read_table("stations.csv", "Station,Temperature\nNorth,30\nEast,2\n")
        model = Scripted(words=["North."])
        events = run("Which are warm?", [later], model, report=report)
        self.assertEqual(next(e for e in events if e["type"] == "rows")["rows"], [["North"]])
        self.assertEqual((model.calls, events[-1]["status"]), ([], "answered"))

    def test_a_query_that_no_longer_fits_is_planned_again(self):
        report = recipe_of(run("Which are warm?", [UNRELATED], Scripted(query(self.SQL))))
        later = read_table("stations.csv", "Station,Degrees\nNorth,30\n")
        model = Scripted(query('SELECT "Station" FROM stations WHERE "Degrees" > 20'))
        self.assertEqual(run("Which are warm?", [later], model, report=report)[-1]["status"], "answered")
        self.assertIn("Temperature", model.calls[0]["failures"][0]["error"])

    def test_a_changed_document_value_is_noticed(self):
        words = ["North is above 17.5 [1]."]
        report = recipe_of(run("Above the limit?", [UNRELATED], Scripted(search_for("limit"), query(self.LIMIT), words=words), find_page))
        self.assertEqual(report["searches"], ["limit"])
        model = Scripted(words=words)
        self.assertEqual(run("Above the limit?", [UNRELATED], model, find_page, report=report)[-1]["status"], "answered")
        self.assertEqual(model.calls, [])

        async def changed(queries):
            return [{**PAGE, "text": "North station: the limit is 16 degrees."}]
        model = Scripted(query(self.LIMIT.replace("17.5", "16")), words=["North is above 16 [1]."])
        events = run("Above the limit?", [UNRELATED], model, changed, report=report)
        self.assertIn("in no passage: 17.5", model.calls[0]["failures"][0]["error"])
        self.assertEqual([e["problems"] for e in events if e["type"] == "checked"], [[]])

    def test_definitions_reach_the_plan_and_their_numbers_count(self):
        warm = {"term": "Warm", "meaning": "Above 20.5 degrees"}
        plan = query("""SELECT "Station" FROM stations WHERE "Temperature" > 20.5""")
        plan.definitions = ["warm", "invented"]
        model = Scripted(plan, words=["East is above 20.5."])
        events = run("Which are warm?", [UNRELATED], model, definitions=[warm, {"term": "cold", "meaning": "Below 3"}])
        self.assertEqual(len(model.calls[0]["definitions"]), 2)
        self.assertEqual(next(e for e in events if e["type"] == "definitions")["used"], [warm])
        self.assertEqual(model.answered_with["definitions"], [warm])
        self.assertEqual(recipe_of(events)["used"], [warm])

    def test_a_definition_counts_when_the_question_names_it(self):
        large, late = {"term": "Large invoice", "meaning": "Above 5"}, {"term": "late", "meaning": "After 30 days"}
        for question, used in (("Any large invoices?", [large]), ("Is it LATE?", [late]), ("What is on the plate?", []), ("Later?", [])):
            with self.subTest(question):
                events = run(question, [UNRELATED], Scripted(query(self.SQL)), definitions=[large, late])
                self.assertEqual([e["used"] for e in events if e["type"] == "definitions"], [used] if used else [])


class GraphTests(unittest.TestCase):
    def test_answer_streams_with_its_evidence(self):
        model = Scripted(query('SELECT "Station" FROM stations WHERE "Temperature" > 20'), words=("East ", "is warm."))
        events = run("Which are warm?", [UNRELATED], model)
        self.assertEqual(kinds(events), ["step", "step", "sql", "rows", "step", "token", "token", "step", "recipe", "checked", "done"])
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

    def test_a_result_that_was_cut_has_no_exact_count(self):
        table = read_table("n.csv", "n\n" + "\n".join(map(str, range(300))))
        model = Scripted(query("SELECT n FROM n"), words=("More than 200 rows.",))
        self.assertEqual(run("All", [table], model)[-2]["problems"], [])
        self.assertEqual(model.answered_with["row_count"], "more than 200")

    def test_share_prices_bring_their_rules(self):
        prices = read_table("prices.csv", "symbol,series,day,high,low,close\n" + "\n".join(f"TCS,EQ,2026-01-{d:02},{d + 11}.50,{d + 9}.50,{d + 10}.50" for d in range(1, 6)))
        model = Scripted(query("SELECT max(close) AS m FROM prices"), query("SELECT symbol, close, moved FROM stock_signals"))
        events = run("What did TCS do?", [prices], model)
        self.assertEqual(next(e for e in events if e["type"] == "rows")["rows"], [["TCS", "15.50", "rose"]])
        self.assertIn("bonds", model.calls[1]["failures"][0]["error"])
        self.assertIn("stock_signals", model.calls[0]["rules"])
        self.assertIn("Never recommend", model.answer_rules)
        other = Scripted(query('SELECT "Station" FROM stations'))
        run("Which?", [UNRELATED], other)
        self.assertEqual((other.calls[0]["rules"], other.answer_rules), ("", ""))

    def test_document_value_joins_the_table(self):
        sql = ("WITH l(s, top) AS (VALUES ('North', CAST({} AS DECIMAL(18,2)))) SELECT \"Station\", \"Temperature\", top "
               "FROM stations JOIN l ON s = \"Station\" WHERE \"Temperature\" > top")
        model = Scripted(search_for("limit"), query(sql.format("71.5")), query(sql.format("17.5")),
                         words=("North is at 18, above its limit of 17.5 [1].",))
        events = run("Which stations are above their limit?", [UNRELATED], model, find_page)
        self.assertIn("71.5", model.calls[2]["failures"][0]["error"])  # A miscopied value never runs.
        self.assertEqual(next(e for e in events if e["type"] == "rows")["rows"], [["North", 18, "17.50"]])
        self.assertEqual(events[-2], {"type": "checked", "problems": []})

    def test_document_only_answer_and_search_limit(self):
        model = Scripted(search_for("limit"), Plan(action="answer"), words=("The limit is 17.5 degrees [1].",))
        events = run("What is the limit?", [UNRELATED], model, find_page)
        self.assertEqual((events[-1]["status"], events[-2]["problems"]), ("answered", []))
        model = Scripted(*[search_for(f"try {i}") for i in range(9)])
        self.assertEqual(run("What?", [UNRELATED], model, find_page)[-1]["status"], "failed")
        self.assertEqual([c["can_search"] for c in model.calls], [True, True, False])

    def test_unsupported_figure_gets_a_new_query_once_then_a_warning(self):
        plan = query('SELECT "Temperature" FROM stations')
        total = query('SELECT SUM("Temperature") AS total FROM stations')
        model = Scripted(plan, total, drafts=[("Together 40.",), ("Together 40.",)])
        events = run("How warm together?", [UNRELATED], model)
        self.assertIn("40", model.calls[1]["failures"][0]["error"])
        self.assertEqual(kinds(events).count("restart"), 1)
        self.assertEqual(events[-2]["problems"], [])
        model = Scripted(plan, plan, drafts=[("It is 99.",), ("It is 98.",), ("It is 97.",)])
        events = run("How warm?", [UNRELATED], model)
        self.assertEqual(len(model.drafts), 1)
        self.assertIn("98", events[-2]["problems"][0])

    def test_missing_citation_is_rewritten_without_a_new_plan(self):
        model = Scripted(search_for("limit"), Plan(action="answer"), drafts=[("It is 17.5.",), ("It is 17.5 [1].",)])
        events = run("What is the limit?", [UNRELATED], model, find_page)
        self.assertEqual((len(model.calls), events[-2]["problems"]), (2, []))

    def test_search_when_not_offered_means_not_found(self):
        self.assertEqual(PlanWithoutSearch(action="search").action, "cannot_answer")

    def test_follow_up_sees_earlier_turns_but_not_old_evidence(self):
        async def talk():
            graph = build(InMemorySaver())
            await turn(graph, "What is the limit?", [UNRELATED], Scripted(
                search_for("limit"), Plan(action="answer"), words=("17.5 [1]",)), find_page)
            model = Scripted(query("SELECT 22 AS t FROM stations"), words=("22",))
            await turn(graph, "And for East?", [UNRELATED], model, find_page)
            self.assertEqual(model.answered_with["earlier_question"], "What is the limit?")
            return model.calls[0]
        seen = asyncio.run(talk())
        self.assertEqual(seen["earlier"][0]["question"], "What is the limit?")
        self.assertEqual((seen["passages"], seen["question"]), ([], "And for East?"))

    def test_question_after_an_interrupted_one_starts_clean(self):
        async def talk():
            graph = build(InMemorySaver())
            with self.assertRaises(ModelUnavailable):
                await turn(graph, "First?", [UNRELATED], Scripted(query("SELECT 1 AS a FROM stations"), fail_answer=True))
            model = Scripted(query('SELECT COUNT(*) AS n FROM stations'), words=("2",))
            return model, await turn(graph, "How many?", [UNRELATED], model)
        model, events = asyncio.run(talk())
        self.assertEqual(model.calls[0]["question"], "How many?")
        self.assertEqual(events[-1]["status"], "answered")


class ReplyTests(unittest.TestCase):
    def talk(self, *plans):
        async def both():
            graph, model = build(InMemorySaver()), Scripted(Plan(action="clarify", message="Warmest or coolest?"), *plans)
            await turn(graph, "Best station?", [UNRELATED], model)
            return model, await turn(graph, "warmest", [UNRELATED], model)
        return asyncio.run(both())

    def test_reader_is_asked_back_only_once(self):
        model, events = self.talk(query('SELECT MAX("Temperature") AS t FROM stations'))
        self.assertEqual([c["can_clarify"] for c in model.calls], [True, False])
        self.assertEqual(events[-1]["status"], "answered")
        _, events = self.talk(Plan(action="clarify", message="I can answer that."))
        self.assertEqual(events[-1]["status"], "failed")

    def test_nobody_is_asked_back_about_shares(self):
        prices = read_table("prices.csv", "symbol,series,day,high,low,close\n" + "".join(f"{s},EQ,2026-12-{d},12,9,{c}\n" for d in (30, 31) for s, c in (("TCS", d - 20), ("INFY", 10))))
        ranked = query("SELECT symbol, change_pct FROM stock_signals ORDER BY change_pct DESC")
        model = Scripted(ranked)
        self.assertEqual(run("recommend 10 best stock", [prices], model)[-1]["status"], "answered")
        self.assertEqual([c["can_clarify"] for c in model.calls], [False])
        model = Scripted(Plan(action="clarify", message="Which measure for these stocks (change_pct)?"), ranked)  # The typing error hides what it is about.
        self.assertEqual(run("10 best stcok", [prices], model)[-1]["status"], "answered")
        self.assertEqual([c["can_clarify"] for c in model.calls], [True, False])
        model = Scripted(Plan(action="clarify", message="Total or average?"))  # Other tables of the same workspace are still asked about.
        self.assertEqual(run("Which station is the best?", [prices, UNRELATED], model)[-1]["status"], "needs_input")

    def test_asking_back_is_not_offered_after_a_reply(self):
        for can_search, left in ((True, ["search", "query", "answer", "cannot_answer"]), (False, ["query", "answer", "cannot_answer"])):
            schema = offered(can_search, can_clarify=False)
            action = schema.model_json_schema()["properties"]["action"]
            self.assertEqual(action["enum"], left)
            self.assertNotIn("clarify", action["description"])
            with self.assertRaises(ValueError):
                schema(action="clarify")
        self.assertEqual(offered(False, can_clarify=False)(action="search").action, "cannot_answer")
        self.assertIs(offered(True, can_clarify=True), Plan)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL is not set")
class ResumeTests(unittest.TestCase):
    def test_reply_resumes_on_another_instance(self):
        thread = str(uuid.uuid4())

        async def instance(text, model):
            async with pool(os.environ["TEST_DATABASE_URL"]) as connections:
                saver = AsyncPostgresSaver(connections)
                await saver.setup()
                return await turn(build(saver), text, [UNRELATED], model, thread=thread)

        first = asyncio.run(instance("Best station?", Scripted(Plan(action="clarify", message="Warmest or coolest?"))))
        self.assertEqual((first[-2]["text"], first[-1]["status"]), ("Warmest or coolest?", "needs_input"))
        model = Scripted(query('SELECT MAX("Temperature") AS t FROM stations'), words=("22",))
        second = asyncio.run(instance("warmest", model))
        self.assertEqual(second[-1]["status"], "answered")
        for part in ("Best station?", "Warmest or coolest?", "warmest"):
            self.assertIn(part, model.calls[0]["question"])


class ApiTests(unittest.TestCase):
    def post(self, model, question):
        client = TestClient(create_app(model))
        response = client.post("/api/ask", json={"question": question})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        return response, events

    def test_demo_question_over_http(self):
        model = Scripted(query("SELECT SUM(total_eur) AS total FROM invoices"))
        response, events = self.post(model, "Total spend?")
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertRegex(next(e for e in events if e["type"] == "rows")["rows"][0][0], r"^\d+\.\d{2}$")

    def test_unreachable_database_still_leaves_exact_answers(self):
        with patch("xlai.api.pool", lambda url: pool(url, timeout=0.5)):
            client = TestClient(create_app(Scripted(), database="postgresql://nobody@127.0.0.1:1/none"))
            self.assertIn('"exact"', client.post("/api/ask", json={"question": "Total of total_eur"}).text)

    def test_documents_are_listed_and_nothing_else_is_served(self):
        client = TestClient(create_app(Scripted()))
        documents = client.get("/api/demo").json()["documents"]
        self.assertEqual(len(documents), 7)
        self.assertEqual(client.get(f"/api/demo/files/{documents[0]['name']}").headers["content-type"], "application/pdf")
        for name in ("generate.py", "..%2F..%2Fmain.py", "invoices.csv"):
            self.assertEqual(client.get(f"/api/demo/files/{name}").status_code, 404)

    def test_exact_mode_covers_a_model_outage(self):
        _, events = self.post(Scripted(ModelUnavailable("RateLimitError")), "Total of total_eur")
        self.assertEqual(events[-1]["mode"], "exact")
        _, events = self.post(Scripted(ModelUnavailable("RateLimitError")), "Why is spend up?")
        self.assertEqual(events[-1]["type"], "error")

    def test_without_a_model_every_suggestion_still_works(self):
        with patch.dict(os.environ, {name: "" for name in ("LLM_BASE_URL", "AI_GATEWAY_API_KEY", "VERCEL_OIDC_TOKEN", "VERCEL")}):
            client = TestClient(create_app())
        for question in client.get("/api/demo").json()["questions"]:
            self.assertIn('"mode":"exact"', client.post("/api/ask", json={"question": question}).text.replace(" ", ""))

    def test_interrupted_answer_is_reported(self):
        model = Scripted(query("SELECT 1 AS one FROM suppliers"), fail_answer=True)
        _, events = self.post(model, "Total of total_eur")
        self.assertEqual(events[-1]["type"], "error")
        self.assertNotIn("done", kinds(events))

    def test_limits_and_validation(self):
        app = TestClient(create_app(Scripted(*[Plan(action="clarify", message="?")] * 9)))
        codes = [app.post("/api/ask", json={"question": "hi there"}).status_code for _ in range(7)]
        self.assertEqual(codes, [200] * 6 + [429])
        fresh = TestClient(create_app(Scripted()))
        self.assertEqual([fresh.post("/api/ask", json={"question": q}).status_code for q in ("x" * 501, "", "  ")], [422] * 3)

    def test_a_reply_can_be_one_character(self):
        model = Scripted(Plan(action="clarify", message="1. Total or 2. average?"), Plan(action="cannot_answer", message="No."))
        app, asked = TestClient(create_app(model)), {"thread": "5b0f8a52-6c0e-4d0e-9a55-0d3a3a8f0c11"}
        self.assertIn("needs_input", app.post("/api/ask", json=asked | {"question": "Best?"}).text)
        self.assertIn("not_in_data", app.post("/api/ask", json=asked | {"question": "1"}).text)
        self.assertIn("The user replied: 1", model.calls[-1]["question"])


class LimitTests(unittest.TestCase):
    def test_window_restarts(self):
        now = [0.0]
        counter, rules = MemoryCounter(clock=lambda: now[0]), [Rule("a", 2, 60, "wait")]
        ask_once = lambda: asyncio.run(refusal(counter, rules))
        self.assertEqual([ask_once(), ask_once(), ask_once()], [None, None, "wait"])
        now[0] = 61
        self.assertIsNone(ask_once())

    def test_demo_visitors_cannot_lock_out_members(self):
        async def crowd():
            counter = MemoryCounter()
            demo = [await refusal(counter, question_rules(visitor=f"v{i}")) for i in range(40)]
            return demo.count(None), await refusal(counter, question_rules(member=Member("user_a", "org_a", False)))
        self.assertEqual(asyncio.run(crowd()), (8, None))

    def test_one_person_cannot_use_up_the_day(self):
        async def day(rules):
            now, allowed = [0.0], 0
            counter = MemoryCounter(clock=lambda: now[0])
            for i in range(300):
                now[0] += 60
                allowed += await refusal(counter, rules(i)) is None
            return allowed
        self.assertEqual(asyncio.run(day(lambda i: question_rules(visitor="v"))), 60)
        self.assertEqual(asyncio.run(day(lambda i: question_rules(member=Member("user_a", f"org_{i % 6}", False)))), 100)

    def test_a_busy_demo_day_leaves_questions_for_members(self):
        async def day():
            now = [0.0]
            counter, allowed = MemoryCounter(clock=lambda: now[0]), 0
            for i in range(300):
                now[0] += 60
                allowed += await refusal(counter, question_rules(visitor=f"v{i}")) is None
            return allowed, await refusal(counter, question_rules(member=Member("user_a", "org_a", False)))
        self.assertEqual(asyncio.run(day()), (200, None))
