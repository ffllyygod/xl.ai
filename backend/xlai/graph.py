"""The question flow.

    plan ─┬─ search ──→ plan            (at most 2 rounds)
          ├─ run_sql ─┬→ answer → verify → finish   (one correction: a new query or a rewrite)
          │           └→ plan           (at most 2 repairs)
          ├─ answer                     (documents only)
          ├─ clarify ⏸ → plan           (waits for the user's reply)
          └─ reply                      (nothing to compute)

A saved report starts at search or run_sql. It reaches plan only if its query no longer fits the files.
"""
import asyncio
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from .describe import fit
from . import large, market
from .guard import SqlRejected, check, tables_in
from .llm import recorded
from .tables import Engine, QueryFailed
from .verify import check_answer, check_copied_values, crossed, first_of_all, pages_behind, repeated

MAX_REPAIRS = 2
MAX_SEARCHES = 2
MAX_CLARIFY = 1
ROWS_FOR_MODEL = 50
PASSAGES_FOR_MODEL = 14
KEEP_TURNS = 4
SAME = "The question asks for different ones, but several rows are about the same"


@dataclass
class Context:
    engine: Engine
    model: Any
    search: Any = None
    documents: list[dict] = field(default_factory=list)
    definitions: list[dict] = field(default_factory=list)
    large: Any = None  # Answers a query about tables that are too large to be in the engine.


class State(TypedDict, total=False):
    question: str
    earlier: list[dict]
    action: str
    sql: str
    message: str
    searches: list[str]
    searched: list[str]
    rounds: int
    failures: list[dict]
    passages: list[dict]
    result: dict | None
    behind: list[int]
    text: str
    problems: list[str]
    drafts: int
    clarified: int
    status: str
    used: list[dict]


def fresh(question, report=None):
    """Input for a new question, or for a saved report, which brings its query and searches along.

    Only `earlier` survives from the turns before.
    """
    empty = {"question": question, "action": "", "sql": "", "message": "", "searches": [], "searched": [], "rounds": 0, "failures": [],
            "passages": [], "result": None, "behind": [], "text": "", "problems": [], "drafts": 0, "clarified": 0, "status": "", "used": []}
    return {**empty, **({key: report[key] for key in ("sql", "searches", "used")} if report else {})}


def _asked(state):
    """The question with the definitions it follows. Their numbers count as given by the user."""
    return "\n".join([state["question"], *(d["meaning"] for d in state.get("used", []))])


def _mentions(question, term):
    """Whether a term is in the question, also as a plural."""
    return bool(re.search(rf"(?<!\w){re.escape(term.casefold().removesuffix('s'))}(?:s|es)?(?!\w)", question.casefold()))


def _sent(runtime, purpose):
    return lambda messages: runtime.stream_writer({"type": "sent", "purpose": purpose, "messages": [text for _, text in messages]})


@contextmanager
def _timed(runtime):
    """Report the model calls made inside, also those that failed."""
    with recorded() as calls:
        try:
            yield
        finally:
            for call in calls:
                runtime.stream_writer({"type": "call", **call})


def _numbered(passages):
    return [{"number": i, "document": p["name"], "page": p["page"], "text": p["text"]}
            for i, p in enumerate(passages, 1)]


async def plan(state: State, runtime: Runtime[Context]):
    context = runtime.context
    label = ("Fixing the query" if state["failures"] else "Working out the answer" if state["passages"]
             else "Planning the steps")
    runtime.stream_writer({"type": "step", "id": "plan", "label": label})
    schema = fit(await asyncio.to_thread(lambda: context.engine.schema), state["question"])
    signals, can_ask = context.engine.signals, state["clarified"] < MAX_CLARIFY

    def planned(can_clarify):
        return context.model.plan(
            state["question"], schema, state["failures"], documents=context.documents,
            passages=_numbered(state["passages"]), earlier=state.get("earlier", []), searched=state["searched"],
            can_search=bool(context.search) and state["rounds"] < MAX_SEARCHES and not state["drafts"],
            can_clarify=can_clarify, definitions=context.definitions,
            rules=market.plan_rules(signals), hint=market.reading(state["question"], signals, [h for t in context.engine.tables for h in t.headers]), sent=_sent(runtime, "plan"))
    with _timed(runtime):
        decision = await planned(can_ask and not market.settled(state["question"], signals))
        if decision.action == "clarify" and can_ask and market.settled(decision.message, signals):  # Such as a question with a typing error.
            decision = await planned(False)
    # Models follow a definition without always naming it, so a term in the question counts as well.
    named = {term.casefold() for term in decision.definitions} if decision.action == "query" else set()
    used = [d for d in context.definitions
            if d["term"].casefold() in named or _mentions(state["question"], d["term"]) or d in state.get("used", [])]
    if used != state.get("used", []):
        runtime.stream_writer({"type": "definitions", "used": used})
    return {"used": used, "action": decision.action, "sql": decision.sql, "message": market.in_words(decision.message, signals),
            "searches": [s for s in decision.searches if s.strip()][:3]}


async def search(state: State, runtime: Runtime[Context]):
    runtime.stream_writer({"type": "step", "id": "search", "label": "Reading the documents"})
    queries = state["searches"] or [state["question"]]
    found = await runtime.context.search(queries)
    known = {(p["name"], p["page"], p["text"]) for p in state["passages"]}
    # Append only, so numbers already used for citations never move.
    passages = [*state["passages"], *(p for p in found if (p["name"], p["page"], p["text"]) not in known)]
    passages = passages[:PASSAGES_FOR_MODEL]
    runtime.stream_writer({"type": "passages", "passages": _numbered(passages)})
    return {"passages": passages, "searched": [*state["searched"], *queries], "rounds": state["rounds"] + 1}


async def run_sql(state: State, runtime: Runtime[Context]):
    runtime.stream_writer({"type": "step", "id": "query", "label": "Running it over every row"})
    engine = runtime.context.engine
    try:
        sql = check(state["sql"], engine.names)
        wrong = check_copied_values(sql, state["passages"], _asked(state))
        if wrong:
            raise SqlRejected(f"These values are in no passage: {', '.join(map(str, wrong))}. Copy them exactly.")
        prices = engine.signals and engine.signals.source.name in tables_in(sql)
        mixed = state["action"] and (crossed(sql) or prices and first_of_all(sql) or market.overlooked(sql, engine.signals))  # A saved report was checked before.
        if mixed and not any(mixed == failure["error"] for failure in state["failures"]):  # Said once, because it can be meant.
            raise SqlRejected(mixed)
        if engine.large(tables_in(sql)):
            runtime.stream_writer({"type": "step", "id": "query", "label": "Reading what it needs from your database"})
            shown = await runtime.context.large(engine, sql)
        else:
            began = time.monotonic()
            shown = await asyncio.to_thread(engine.show, sql)
            shown |= {"fetched": large.used_in(engine, sql), "seconds": {"query": round(time.monotonic() - began, 3)}}
        twice = repeated(state["question"], shown)
        if twice and not any(SAME in failure["error"] for failure in state["failures"]):  # Said once. After that the model knows better.
            raise SqlRejected(f"{SAME}: {twice}. First bring the rows down to one for each, then choose the first ones. "
                              "A date or another detail has to come from that same row: arg_max(day, price) next to max(price), arg_min(day, price) next to min(price). max(day) would be a different row.")
    except (SqlRejected, QueryFailed) as error:
        failure = {"sql": state["sql"], "error": str(error)}
        return {"failures": [*state["failures"], failure], "result": None}
    runtime.stream_writer({"type": "sql", "sql": sql})
    runtime.stream_writer({"type": "rows", **shown})
    return {"sql": sql, "result": shown, "problems": [],
            "behind": pages_behind(sql, state["passages"], _asked(state))}


async def answer(state: State, runtime: Runtime[Context]):
    again = state["drafts"] > 0
    runtime.stream_writer({"type": "step", "id": "answer", "label": "Correcting the answer" if again else "Writing the answer"})
    evidence, result = {}, state["result"]
    if result:
        evidence = {
            "sql": state["sql"], "columns": result["columns"], "row_count": f"more than {len(result['rows'])}" if result["truncated"] else len(result["rows"]),
            "rows": result["rows"][:ROWS_FOR_MODEL],
            "truncated": result["truncated"] or len(result["rows"]) > ROWS_FOR_MODEL,
        }
    if state["passages"]:
        evidence["pages"] = [p for p in _numbered(state["passages"]) if not state["behind"] or p["number"] in state["behind"]]
    if state.get("used", []):
        evidence["definitions"] = state.get("used", [])
    if state.get("earlier"):
        evidence["earlier_question"] = state["earlier"][-1]["question"]
    if state["problems"]:
        evidence["problems"] = state["problems"]
    if again:
        runtime.stream_writer({"type": "restart"})
    prices = result and runtime.context.engine.priced & tables_in(state["sql"])
    text = ""
    with _timed(runtime):
        async for piece in runtime.context.model.answer(state["question"], evidence, rules=market.answer_rules(result, state["sql"], state["question"]) if prices else "", sent=_sent(runtime, "answer")):
            if piece is None:
                text = ""
                runtime.stream_writer({"type": "restart"})
                continue
            text += piece
            runtime.stream_writer({"type": "token", "text": piece})
    return {"text": text, "drafts": state["drafts"] + 1}


async def verify(state: State, runtime: Runtime[Context]):
    runtime.stream_writer({"type": "step", "id": "verify", "label": "Checking every figure"})
    problems = check_answer(state["text"], _asked(state), state["result"], state["passages"], state["sql"],
                            state["behind"])
    if problems and state["result"] and state["drafts"] < 2 and any(p.startswith("Not found") for p in problems):
        # The writer needed a figure that no query computed. Ask for a query that returns it.
        failure = {"sql": state["sql"], "error": f"The answer needs figures these rows do not contain. {problems[0]} "
                                                 "Return every figure the question asks for as a column."}
        return {"problems": problems, "failures": [*state["failures"], failure]}
    return {"problems": problems}


async def finish(state: State, runtime: Runtime[Context]):
    if not state["problems"]:
        runtime.stream_writer({"type": "recipe", **_recipe(state, runtime.context.engine)})
    runtime.stream_writer({"type": "checked", "problems": state["problems"]})
    _independent(state, runtime)
    return {"status": "answered", **_remember(state, state["text"])}


def _recipe(state, engine):
    """What a report needs to answer this again: no rows and no answer text."""
    question = state["question"]
    if state.get("earlier") and len(question.split()) <= 6:
        question += f"\n(Asked after: {state['earlier'][-1]['question'][:300]})"
    sql = state["sql"] if state["result"] else ""
    cited = [p["name"] for i, p in enumerate(state["passages"], 1) if i in state["behind"] or not sql]
    return {"question": question, "sql": sql, "searches": state["searched"] if cited else [], "definitions": state.get("used", []),
            "files": sorted(engine.files(tables_in(sql)) | set(cited))}


async def clarify(state: State, runtime: Runtime[Context]):
    # Everything before interrupt() runs again on resume, so nothing is emitted here.
    reply = interrupt({"question": state["message"] or "Could you say more precisely what to measure?"})
    return {"question": f"{state['question']}\n(You asked: {state['message']}\nThe user replied: {reply})",
            "clarified": state["clarified"] + 1}


async def reply(state: State, runtime: Runtime[Context]):
    """End without a result: say what is missing, or admit that no working query was found."""
    if state["action"] == "cannot_answer":
        status, text = "not_in_data", state["message"] or "The tables and documents do not contain that information."
    else:
        status, text = "failed", "I could not work this out from the files. Try naming the columns or documents you mean."
    if state["drafts"]:
        runtime.stream_writer({"type": "restart"})
    runtime.stream_writer({"type": "token", "text": text})
    _independent(state, runtime)
    return {"status": status, **_remember(state, text)}


def _independent(state, runtime):
    """Say that nothing earlier in the conversation shaped this answer. Only the run itself knows this for certain:
    two questions sent at the same moment may both look like the first one from outside."""
    if not state.get("earlier") and not state["clarified"]:
        runtime.stream_writer({"type": "independent"})


def _remember(state, text):
    turn = {"question": state["question"], "answer": text[:800]}
    if state["result"]:
        turn["sql"] = state["sql"][:1500]
    return {"earlier": [*state.get("earlier", []), turn][-KEEP_TURNS:]}


def start(state: State, runtime: Runtime[Context]):
    """A saved report skips the planning. Its pages are searched again, because the values in its query must be in them."""
    if state["searches"] and runtime.context.search:
        return "search"
    return "run_sql" if state["sql"] else "plan"


def after_search(state: State):
    return "run_sql" if state["sql"] and state["rounds"] == 1 and not state["failures"] and not state["action"] else "plan"


def after_plan(state: State, runtime: Runtime[Context]):
    action = state["action"]
    if action == "search" and runtime.context.search and state["rounds"] < MAX_SEARCHES:
        return "search"
    if action == "query":
        return "run_sql"
    if action == "answer" and state["passages"]:
        return "answer"
    if action == "clarify" and state["clarified"] < MAX_CLARIFY:
        return "clarify"
    return "reply"


def after_query(state: State):
    if state["result"] is not None:
        return "answer"
    return "plan" if len(state["failures"]) <= MAX_REPAIRS else "reply"


def after_verify(state: State):
    if not state["problems"] or state["drafts"] >= 2:
        return "finish"
    requery = state["result"] and state["failures"] and state["failures"][-1]["sql"] == state["sql"]
    return "plan" if requery else "answer"


def build(checkpointer):
    graph = StateGraph(State, context_schema=Context)
    for node in (plan, search, run_sql, answer, verify, finish, clarify, reply):
        graph.add_node(node.__name__, node)
    graph.add_conditional_edges(START, start, ["search", "run_sql", "plan"])
    graph.add_conditional_edges("plan", after_plan, ["search", "run_sql", "answer", "clarify", "reply"])
    graph.add_conditional_edges("search", after_search, ["run_sql", "plan"])
    graph.add_conditional_edges("run_sql", after_query, ["answer", "plan", "reply"])
    graph.add_edge("answer", "verify")
    graph.add_conditional_edges("verify", after_verify, ["plan", "answer", "finish"])
    graph.add_edge("clarify", "plan")
    graph.add_edge("finish", END)
    graph.add_edge("reply", END)
    return graph.compile(checkpointer=checkpointer)


def _config(thread):
    return {"configurable": {"thread_id": thread}}


async def is_new(graph, thread):
    """Whether nothing was asked in this conversation yet."""
    return not (await graph.aget_state(_config(thread))).values


async def remember(graph, thread, question, text, sql):
    """Note a saved answer in the conversation, so that follow-up questions can refer to it."""
    state = {**fresh(question), "text": text, "sql": sql, "result": {} if not sql else {"rows": []}, "status": "answered"}
    await graph.aupdate_state(_config(thread), {**state, **_remember(state, text)}, as_node="finish")


async def ask(graph, thread, question, context, report=None):
    """Yield progress events, ending with {"type": "done"}. A waiting clarification takes `question` as its reply."""
    config = _config(thread)
    waiting = (await graph.aget_state(config)).interrupts
    data = Command(resume=question) if waiting and not report else fresh(question, report)
    if report and report["used"]:
        yield {"type": "definitions", "used": report["used"]}
    async for event in graph.astream(data, config, context=context, stream_mode="custom", durability="exit"):
        yield event
    state = await graph.aget_state(config)
    if state.interrupts:
        yield {"type": "token", "text": state.interrupts[0].value["question"]}
        yield {"type": "done", "status": "needs_input", "mode": "model"}
    else:
        yield {"type": "done", "status": state.values["status"], "mode": "model"}
