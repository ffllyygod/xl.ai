"""Question → plan → checked SQL → answer. Failed SQL goes back to the planner twice at most."""
import asyncio
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from .guard import SqlRejected, check
from .tables import Engine, QueryFailed

MAX_REPAIRS = 2
ROWS_FOR_MODEL = 50


@dataclass
class Context:
    engine: Engine
    model: Any


class State(TypedDict, total=False):
    question: str
    action: str
    sql: str
    message: str
    failures: list[dict]
    result: dict | None
    status: str


def _plain(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _numeric(rows, index):
    values = [row[index] for row in rows if row[index] is not None]
    return bool(values) and all(isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) for v in values)


async def plan(state: State, runtime: Runtime[Context]):
    failures = state.get("failures", [])
    runtime.stream_writer({"type": "step", "id": "plan",
                           "label": "Fixing the query" if failures else "Planning the query"})
    decision = await runtime.context.model.plan(state["question"], runtime.context.engine.schema(), failures)
    return {"action": decision.action, "sql": decision.sql, "message": decision.message}


async def run_sql(state: State, runtime: Runtime[Context]):
    runtime.stream_writer({"type": "step", "id": "query", "label": "Running it over every row"})
    engine = runtime.context.engine
    try:
        sql = check(state["sql"], {t.name for t in engine.tables})
        result = await asyncio.to_thread(engine.run, sql)
    except (SqlRejected, QueryFailed) as error:
        failure = {"sql": state["sql"], "error": str(error)}
        return {"failures": [*state.get("failures", []), failure], "result": None}
    shown = {
        "columns": result.columns,
        "numeric": [_numeric(result.rows, i) for i in range(len(result.columns))],
        "rows": [[_plain(v) for v in row] for row in result.rows],
        "truncated": result.truncated,
    }
    runtime.stream_writer({"type": "sql", "sql": sql})
    runtime.stream_writer({"type": "rows", **shown})
    return {"sql": sql, "result": shown}


async def answer(state: State, runtime: Runtime[Context]):
    runtime.stream_writer({"type": "step", "id": "answer", "label": "Writing the answer"})
    result = state["result"]
    seen = {
        "columns": result["columns"],
        "row_count": len(result["rows"]),
        "rows": result["rows"][:ROWS_FOR_MODEL],
        "truncated": result["truncated"] or len(result["rows"]) > ROWS_FOR_MODEL,
    }
    async for text in runtime.context.model.answer(state["question"], state["sql"], seen):
        runtime.stream_writer({"type": "token", "text": text})
    return {"status": "answered"}


async def reply(state: State, runtime: Runtime[Context]):
    """End without a result: ask the user, say what is missing, or admit the query failed."""
    if state["action"] == "query":
        status, text = "failed", "I could not write a working query for this. Try naming the columns you need."
    elif state["action"] == "clarify":
        status, text = "needs_input", state["message"] or "Could you say more precisely what to measure?"
    else:
        status, text = "not_in_data", state["message"] or "These tables do not contain that information."
    runtime.stream_writer({"type": "token", "text": text})
    return {"status": status}


def after_plan(state: State):
    return "run_sql" if state["action"] == "query" else "reply"


def after_query(state: State):
    if state["result"] is not None:
        return "answer"
    return "plan" if len(state["failures"]) <= MAX_REPAIRS else "reply"


def build():
    graph = StateGraph(State, context_schema=Context)
    for node in (plan, run_sql, answer, reply):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", after_plan, ["run_sql", "reply"])
    graph.add_conditional_edges("run_sql", after_query, ["answer", "plan", "reply"])
    graph.add_edge("answer", END)
    graph.add_edge("reply", END)
    return graph.compile()


GRAPH = build()


async def ask(question, engine, model):
    """Yield progress events and finish with {"type": "done", "status": ...}."""
    status = "failed"
    async for mode, event in GRAPH.astream({"question": question}, context=Context(engine, model),
                                           stream_mode=["custom", "values"]):
        if mode == "custom":
            yield event
        else:
            status = event.get("status", status)
    yield {"type": "done", "status": status, "mode": "model"}
