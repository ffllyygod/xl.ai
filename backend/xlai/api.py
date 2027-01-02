"""HTTP API. Everything lives under /api."""
import asyncio
import json
import logging
import os
import re
import time
import random
from collections.abc import Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import date, timedelta
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4, uuid5

import psycopg
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import BaseModel, Field, StringConstraints
from starlette.routing import Route

from . import databases, exact, explore, large, market, saved
from .assistants import Desk, Endpoint, Refused, key_hash, new_key
from .auth import Login, LoginUnavailable, Member, NotSignedIn
from .databases import ConnectionFailed
from .documents import read_pages
from .graph import Context, ask, build, is_new, remember
from .files import read_file
from .limits import MemoryCounter, anonymous, connection_rules, lookup_rules, question_rules, refusal, upload_rules, view_rules
from .llm import Model, ModelUnavailable, VercelToken
from .store import MAX_CONNECTIONS, MAX_FILES, MAX_WORKSPACE_BYTES, SharedCounter, Store, WorkspaceFull, pool
from .tables import MAX_BYTES, MAX_ROWS, Engine, QueryFailed, Table, read_table
from .suggest import has_share_prices, questions
from .trace import Trace
from .watch import watched

log = logging.getLogger("xlai")
SAMPLES = Path(__file__).resolve().parents[1] / "samples"
DEMO = [read_table(name, (SAMPLES / name).read_text("utf-8")) for name in ("invoices.csv", "suppliers.csv")]
DOCUMENTS = [{"name": file.name, "pages": read_pages(file.name, file.read_bytes())}
             for file in sorted(SAMPLES.glob("*.pdf"))]
DEMO_WORKSPACE = "demo"
DEMO_DEFINITIONS = [
    {"term": "large invoice", "meaning": "An invoice with a total of EUR 10,000 or more."},
    {"term": "overcharge", "meaning": "The unit price above the contract rate, times the quantity. Nothing is taken off for tolerance."},
]
DOCUMENT_QUESTIONS = [
    "Which invoices were billed above the contract rate?",
    "How much notice do we have to give Brightwater Chemicals?",
]
TABLE_QUESTIONS = [
    "How does monthly spend change over the year?",
    "Which suppliers did we spend the most with?",
    "Which suppliers sent us a large invoice?",
    "Which invoices were paid more than 10 days late?",
    "What share of spend goes to each country?",
]
UNREAD = "The share prices cannot be read right now. Please try again in a moment."
GONE = "Some of the sources you chose are no longer there. Reload the page and choose again."
EXACT_QUESTIONS = ["Total of total_eur", "Average of unit_price_eur", "Highest quantity", "Missing paid_date"]


class Question(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]  # "1" can be the reply to a question of the app.
    thread: UUID = Field(default_factory=uuid4)
    # The sources this question may use, by the ids that came with the workspace. Left out means all of them.
    sources: list[Annotated[str, StringConstraints(max_length=120)]] | None = Field(None, min_length=1, max_length=100)


def _text(most):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=most, pattern=r"^[^\x00]*$")]


class Look(BaseModel):
    table: _text(200)
    view: explore.View


class Definition(BaseModel):
    term: _text(60)
    meaning: _text(400)


class Report(BaseModel):
    """The recipe that came with an answer, under a title. Its query is checked again on every run."""
    title: _text(120)
    question: _text(3000)
    sql: str = Field(max_length=10_000, pattern=r"^[^\x00]*$")
    searches: list[_text(300)] = Field(max_length=6)
    definitions: list[Definition] = Field(max_length=40)
    files: list[_text(120)] = Field(max_length=20)


class Address(BaseModel):
    address: _text(2000)
    trust: bool = False  # A person decided to connect to a server that cannot prove its name.


Name = Annotated[str, StringConstraints(min_length=1, max_length=63, pattern=r"^[^\x00]*$")]  # Spaces count in a Postgres name.


class Place(BaseModel):
    schema_name: Name = Field(alias="schema")
    name: Name


class Places(BaseModel):
    tables: list[Place] = Field(min_length=1, max_length=databases.MAX_TABLES)


class NewConnection(Address, Places):
    name: _text(60)


class NewKey(BaseModel):
    name: _text(60)


class Rerun(BaseModel):
    thread: UUID = Field(default_factory=uuid4)


@dataclass
class Asked:
    """One question with everything it may read."""
    question: str
    thread: str
    workspace: str
    tables: list
    documents: list
    definitions: list = field(default_factory=list)
    report: dict | None = None
    chosen: bool = False  # Whether the reader left some sources out.
    live: Callable | None = None  # Reads the tables of connected databases, once the answer has begun. Holds their memory until it ends.
    addresses: dict = field(default_factory=dict)  # Where these databases are, for tables that are too large to be read at once.
    key: str | None = None  # Under this key the answer may be shown to others who ask the same. None means never.
    found: dict | None = None  # The answer saved under that key.
    down: Exception | None = None  # The database error met so far, so that nobody waits for the same timeout twice.


class Services:
    """The graph and the document store. Created on first use, because both belong to the running event loop.

    Without a database the app answers table questions and forgets conversations on restart.
    """

    def __init__(self, url, counter):
        self.url, self.counter, self.graph, self.store, self.pool = url, counter, None, None, None

    async def ready(self):
        if self.graph is None:
            if self.url:
                self.pool = pool(self.url)
                self.store = Store(self.pool)
                self.counter = SharedCounter(self.pool, self.counter)
            self.graph = build(AsyncPostgresSaver(self.pool) if self.url else InMemorySaver())
        if self.pool:
            await self.pool.open()  # Does nothing when already open.
        return self


def _login():
    key = os.getenv("NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY")
    # Vercel sets these addresses itself. They cannot be changed by a request.
    vercel = [os.getenv(name) for name in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL")]
    sites = vercel if any(vercel) else ["localhost:5173", "127.0.0.1:5173"]
    if not key:
        return None
    login = Login(key, [*sites, *os.getenv("EXTRA_SITES", "").split(",")])
    log.info("accounts work on: %s", ", ".join(sorted(login.sites)))
    return login


def _described(name, label, count, headers, types, preview, **more):
    return {"name": name, "file": label, "rows": count, "preview": preview,
            "daily": has_share_prices({"headers": headers, "types": types, "preview": preview}),  # Best looked at one day at a time.
            "columns": [{"name": h, "type": k} for h, k in zip(headers, types)], **more}


def _conversation(thread, sources):
    """Every choice of sources has a conversation of its own, so that no earlier answer can bring in what was left out."""
    return thread if sources is None else str(uuid5(UUID(thread), "\n".join(sorted(set(sources)))))


def _source(id, name, kind, group="Files"):
    """One thing that a question can use or leave out: a file, or a table of a connected database."""
    return {"id": id, "name": name, "kind": kind, "group": group}


def _outline(documents):
    return [{"name": d["name"], "pages": len(d["pages"])} for d in documents]


def _terms(definitions):
    return [{"term": d["term"], "meaning": d["meaning"]} for d in definitions]


def _hunt(tables):
    """The measures that these tables allow, and a share to ask about."""
    with Engine(tables) as engine:
        signals = engine.signals
        if not signals:
            return None, None
        if signals.source.remote:
            symbols = market.shares_in(signals.source)
        else:
            symbols = [symbol for symbol, in engine.run(f"SELECT symbol FROM {signals.name}", limit=MAX_ROWS).rows]
    return signals, market.WELL_KNOWN if market.WELL_KNOWN in symbols else next(iter(symbols), None)


def _newest(table):
    """The last day in the table, or None if it has no dates or finding out took too long."""
    column = market.day_column(table.headers, table.types)
    if column is None:
        return None
    at = table.headers.index(column)
    days = [(table.remote["ranges"].get(column) or ("", ""))[1]] if table.remote else [row[at] for row in table.rows]
    return max((day[:10] for day in days if day and re.match(r"\d{4}-\d\d-\d\d(?!\d)", day)), default=None)  # Postgres also knows the day "infinity".


def _sse(event):
    return ServerSentEvent(event=event["type"], data=event)


async def _each(items):
    for item in items:
        yield item


def create_app(model=None, counter=None, database=None, login=None, stocks=None):
    @asynccontextmanager
    async def running(_):
        yield
        if services.pool:
            await services.pool.close()

    app = FastAPI(title="xl.ai", lifespan=running, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(VercelToken)
    model = model or Model.from_env()
    database = database or os.getenv("DATABASE_URL")
    login = login or _login()
    stocks = (stocks or os.getenv("STOCKS_WORKSPACE", "").strip()) if database else None  # Everybody may ask about the share prices that this workspace has connected.
    services = Services(database, counter or MemoryCounter())
    memory = databases.Memory()
    demo_version = saved.version(model, DEMO, DOCUMENTS, DEMO_DEFINITIONS)

    @app.get("/api/health")
    def health():
        return {"ok": True, "model": model is not None, "documents": bool(database), "accounts": bool(login and database)}

    # ---- Answering, shared by the demo and private workspaces ----

    async def model_events(asked):
        ready = await services.ready()
        if ready.store and not await ready.store.use_thread(asked.workspace, asked.thread):
            yield {"type": "error", "message": "This conversation is not available. Start a new one."}
            return

        async def search(queries):
            return await ready.store.search(asked.workspace, queries, names=[d["name"] for d in asked.documents] if asked.chosen else None)

        engine = await asyncio.to_thread(Engine, asked.tables)
        try:
            context = Context(engine, model, search if asked.documents else None, asked.documents, asked.definitions, partial(large.run, targets=asked.addresses, workspace=asked.workspace))
            async for event in ask(ready.graph, asked.thread, asked.question, context, asked.report):
                yield event
        finally:
            engine.db.close()
            if ready.store:
                await ready.store.forget_if_removed(asked.thread)

    async def events(asked):
        async with AsyncExitStack() as held:
            async for event in answering(asked, held):
                yield event

    async def answering(asked, held):
        started = rows = False
        try:
            if asked.down:
                raise asked.down
            if asked.live:
                yield {"type": "step", "id": "database", "label": "Reading your database"}
                try:
                    found, asked.addresses = await held.enter_async_context(asked.live())
                    asked.tables = [*asked.tables, *found]
                except ConnectionFailed as error:
                    yield {"type": "error", "message": str(error)}
                    return
            if model is None:
                raise ModelUnavailable("NotConfigured")
            async for event in model_events(asked):
                started = started or event["type"] == "token"
                rows = rows or event["type"] == "rows"
                yield event
            if services.store and random.random() < 0.05:
                try:
                    await services.store.clean_up()
                except psycopg.Error as error:
                    log.warning("cleanup failed: %s", type(error).__name__)
            return
        except ConnectionFailed as error:  # While reading what a query needs from a large table.
            yield {"type": "error", "message": str(error)}
            return
        except ModelUnavailable as error:
            log.warning("model unavailable: %s", error)
        except psycopg.Error as error:
            log.error("database unavailable: %s", type(error).__name__)
        if started:
            yield {"type": "error", "message": "The answer stopped before it was finished and checked. Ask again."}
        elif rows:
            yield {"type": "token", "text": "These are the rows for your question. The model did not respond, so there is no summary."}
            yield {"type": "done", "status": "answered", "mode": "rows"}
        elif simple := exact.answer(asked.tables, asked.question):
            yield {"type": "token", "text": simple["answer"]}
            yield {"type": "note", "text": simple["evidence"]}
            yield {"type": "done", "status": "answered", "mode": "exact"}
        else:
            example = next((f", such as “Total of {h}”" for t in asked.tables for h, k in zip(t.headers, t.types)
                            if k.startswith("DECIMAL")), "")
            yield {"type": "error", "message": "Full answers are not available right now. Exact column "
                                               f"questions still work{example}."}

    async def recall(asked, version):
        """Look for a saved answer, and note under which key a new one may be kept.

        Only the first question of a conversation counts, because later ones depend on what came before. That also
        means that asking the same question again reaches the model.
        """
        if not (database and model):
            return
        try:
            ready = await services.ready()
            if not await ready.store.use_thread(asked.workspace, asked.thread) or not await is_new(ready.graph, asked.thread):
                return
            asked.key = saved.key(version, asked.question)
            asked.found = await ready.store.saved_answer(asked.workspace, asked.key)
            if asked.found:
                text = next(e["text"] for e in asked.found["events"] if e["type"] == "token")
                sql = next((e["sql"] for e in reversed(asked.found["events"]) if e["type"] == "sql"), "")  # The last one gave the answer.
                await remember(ready.graph, asked.thread, asked.question, text, sql)
        except psycopg.Error as error:
            asked.down = error  # An answer that was found is still shown.

    async def keep(asked, trace, last, seen):
        """Record how the question went. This must never cost the visitor the answer."""
        if not services.store:
            return
        run = {**trace, "status": last.get("status", "error"), "mode": last.get("mode", "none"), "saved": bool(asked.found),
               "warned": any(e["type"] == "checked" and e["problems"] for e in seen),
               "refused": sum((call["error"] or "").endswith("RateLimitError") for call in trace["calls"])}
        try:
            await services.store.add_run(asked.workspace, run)
            if asked.key and not asked.found and (events := saved.keepable(seen)):
                await services.store.save_answer(asked.workspace, asked.key, events, trace, asked.thread)
        except psycopg.Error as error:
            log.warning("run not recorded: %s", type(error).__name__)

    async def told(asked):
        """The events of an answer, with a record of how it went."""
        async with watched() as mark:
            trace, seen, found = Trace(), [], asked.found
            if found:
                yield {"type": "saved", "at": found["made_at"].isoformat()}
            async for event in _each(found["events"]) if found else events(asked):
                trace.see(event)
                if event["type"] == "call":
                    continue
                seen.append(event)
                if event["type"] == "independent":
                    continue
                if event["type"] != "token":
                    mark(event.get("id", event["type"]))
                if event["type"] in ("done", "error") and trace.spans:  # Without a step there was no work to report.
                    summary = trace.end()
                    await keep(asked, summary, event, seen)
                    yield {"type": "trace", **(found["trace"] if found else summary)}
                yield event

    async def within(rules):
        ready = await services.ready()
        if message := await refusal(ready.counter, rules):
            raise HTTPException(429, message)

    # ---- The open demo ----

    @app.get("/api/demo")
    def demo():
        tables = [_described(t.name, t.source, len(t.rows), t.headers, t.types, t.rows[:50]) for t in DEMO]
        suggested = [*(DOCUMENT_QUESTIONS if database else []), *TABLE_QUESTIONS] if model else EXACT_QUESTIONS
        sources = [*(_source(t.source, t.source, "table") for t in DEMO), *(_source(d["name"], d["name"], "document") for d in DOCUMENTS if database)]
        return {"tables": tables, "documents": DOCUMENTS, "questions": suggested, "definitions": DEMO_DEFINITIONS, "sources": sources,
                "model": model is not None, "stocks": bool(stocks)}

    @app.get("/api/demo/files/{name}")
    def demo_file(name: str):
        if name not in {d["name"] for d in DOCUMENTS}:
            raise HTTPException(404, "There is no such document.")
        return FileResponse(SAMPLES / name, media_type="application/pdf", content_disposition_type="inline")

    async def shown(tables, name, view):
        """One view of a table that is loaded here."""
        def work():
            with Engine(tables) as engine:
                return explore.in_files(engine, name, view)
        try:
            return await asyncio.to_thread(work)
        except QueryFailed as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/demo/explore")
    async def explore_demo(request: Request, body: Look):
        await within(view_rules(visitor=visitor(request)))
        return await shown([t for t in DEMO if t.name == body.table], body.table, body.view)

    counted = {"until": 0, "stats": None}

    @app.get("/api/demo/stats")
    async def demo_stats(response: Response):
        """How the demo has been doing. Counts and times only, so it can be public."""
        ready = await services.ready()
        if not ready.store:
            raise HTTPException(503, "Run records need a database.")
        response.headers["Cache-Control"] = "public, max-age=30, s-maxage=60"
        if counted["until"] < time.monotonic():  # Not every request can be answered by the CDN.
            counted.update(until=time.monotonic() + 30, stats=await ready.store.run_stats(DEMO_WORKSPACE))
        return counted["stats"]

    # Limits and login run as dependencies: once a stream has started, its status code can no longer change.
    async def demo_question(request: Request, body: Question):
        return await demo_asked(visitor(request), body.question.strip(), str(body.thread), body.sources)

    def visitor(request):
        address = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
        return anonymous(address, database or "local")

    async def demo_asked(who, question, thread, sources=None):
        own, *shared = question_rules(visitor=who)
        await within([own])
        tables, documents = DEMO, _outline(DOCUMENTS) if database else []
        if sources is not None:
            tables, documents = [t for t in tables if t.source in sources], [d for d in documents if d["name"] in sources]
            if set(sources) - {t.source for t in tables} - {d["name"] for d in documents}:
                raise HTTPException(422, GONE)
        asked = Asked(question, _conversation(thread, sources), DEMO_WORKSPACE, tables, documents, DEMO_DEFINITIONS, chosen=sources is not None)
        if not asked.chosen:  # Saved answers are about all sources.
            await recall(asked, demo_version)
        if not asked.found:  # The shared limits protect the model provider, which a saved answer does not need.
            await within(shared)
        return asked

    @app.post("/api/ask", response_class=EventSourceResponse)
    async def ask_demo(asked: Annotated[Asked, Depends(demo_question)]):
        async for event in told(asked):
            yield _sse(event)

    # ---- Share prices that everybody may ask about. They come from the databases of one workspace, and nothing else of it is used or shown. ----

    async def shared_prices():
        if not stocks:
            raise HTTPException(404, "No share prices are shared here.")
        found = await (await store()).connections(stocks)
        return [t for c in found for t in c["tables"] if market.has_prices(t["headers"], t["types"])]

    async def prices_now(tables):
        """What shows whether anybody has to read these prices again: what the database says, and when its owner last pressed "Sync now"."""
        days = {t["id"]: market.day_column(t["headers"], t["types"]) for t in tables}
        wanted = [{**c, "tables": left} for c in await (await store()).to_read(stocks) if (left := [{**t, "day": days[t["id"]]} for t in c["tables"] if t["id"] in days])]
        try:
            said = await databases.marks([{"target": databases.unseal(c["secret"], stocks), "verified": c["verified"], "tables": c["tables"]} for c in wanted])
        except ConnectionFailed:  # Reading the prices then says what is wrong.
            return None
        return said and json.dumps([said, sorted([t["id"], t["name"], t["read_at"].isoformat()] for t in tables)])

    opened_hunt = {"now": None, "hunt": None}
    described = {}  # The large tables as they were described last, as long as no new prices arrive. Without it, every question would count all rows first.

    @app.get("/api/stocks")
    async def shared_stocks(request: Request):
        tables = await shared_prices()
        await within(view_rules(visitor=visitor(request)))
        now = tables and await prices_now(tables)
        if not now or opened_hunt["now"] != now:  # Finding out how far the prices go back takes the database a while.
            hunt = await hunting(stocks, shared=True, now=now)
            opened_hunt.update(now=None if "problem" in hunt else now, hunt=hunt)
        return {"tables": [_described(t["name"], t["label"], t["row_count"], t["headers"], t["types"], t["preview"], source=t["id"], database="the shared database", read_at=t["read_at"])
                           for t in ({**t, "label": databases.full_name(t["schema"], t["table"])} for t in tables)],
                "documents": [], "questions": [], "sources": [_source(t["id"], databases.full_name(t["schema"], t["table"]), "table", "Share prices") for t in tables],
                "hunt": opened_hunt["hunt"]}

    @app.post("/api/stocks/explore")
    async def explore_shared(request: Request, body: Look):
        tables = await shared_prices()
        await within(view_rules(visitor=visitor(request)))
        if body.table not in {t["name"] for t in tables}:
            raise HTTPException(404, "There is no such table.")
        return await look_through(stocks, body.table, body.view)

    async def stock_question(request: Request, body: Question):
        tables = await shared_prices()
        if not tables or body.sources and set(body.sources) - {t["id"] for t in tables}:
            raise HTTPException(422, GONE if tables else UNREAD)
        await within(question_rules(visitor=visitor(request), stocks=True))
        return [t for t in tables if not body.sources or t["id"] in body.sources]

    @app.post("/api/stocks/ask", response_class=EventSourceResponse)
    async def ask_shared(body: Question, tables: Annotated[list, Depends(stock_question)]):
        async for event in from_workspace(stocks, body.thread, body.question.strip(), chosen=[t["id"] for t in tables], shared=True, now=await prices_now(tables)):
            yield _sse(event)

    # ---- Private workspaces. Every route on this router requires a login. ----

    def signed_in(request: Request, response: Response) -> Member:
        if not (login and database):
            raise HTTPException(503, "Accounts are not set up on this server.")
        response.headers["Cache-Control"] = "private, no-store"
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        try:
            if scheme.lower() != "bearer" or not token:
                raise NotSignedIn("NoToken")
            return login.member(token.strip())
        except NotSignedIn as error:
            log.info("not signed in: %s", error)
            raise HTTPException(401, "Please sign in again.") from None
        except LoginUnavailable:
            raise HTTPException(503, "Sign-in could not be checked. Please try again in a moment.") from None

    SignedIn = Annotated[Member, Depends(signed_in)]
    private = APIRouter(prefix="/api/workspace", dependencies=[Depends(signed_in)])

    async def store():
        return (await services.ready()).store

    @private.get("")
    async def workspace(member: SignedIn):
        saved = await store()
        files, tables, documents, definitions, reports, keys, connections = await asyncio.gather(*(read(member.workspace) for read in (
            saved.files, saved.table_list, saved.documents, saved.definitions, saved.reports, saved.keys, saved.connections)))
        live = [{**t, "label": databases.full_name(t["schema"], t["table"]), "database": c["name"]} for c in connections for t in c["tables"]]
        return {"id": member.workspace, "stocks": bool(stocks), "files": files, "documents": documents, "definitions": definitions, "reports": reports, "keys": [{**k, "made_by": "you" if k["made_by"] == member.user else "another admin"} for k in keys], "admin": member.admin,
                "tables": [_described(t["name"], t["label"], t["row_count"], t["headers"], t["types"], t["preview"], source=t["source"]) for t in tables]
                    + [_described(t["name"], t["label"], t["row_count"], t["headers"], t["types"], t["preview"], source=t["id"],
                                  database=t["database"], read_at=t["read_at"]) for t in live],
                "connections": [{key: c[key] for key in ("id", "name", "host", "verified", "can_write")}
                                | {"tables": [{"schema": t["schema"], "name": t["table"]} for t in c["tables"]], "synced": max((t["read_at"] for t in c["tables"]), default=None)} for c in connections],
                "sources": [_source(f["id"], f["name"], "document" if f["pages"] else "table") for f in files]
                    + [_source(t["id"], t["label"], "table", t["database"]) for t in live],
                "limits": {"files": MAX_FILES, "bytes": MAX_WORKSPACE_BYTES, "file_bytes": MAX_BYTES,
                           "connections": MAX_CONNECTIONS if databases.available() else 0, "tables": databases.MAX_TABLES},
                "questions": questions([*tables, *live], documents)}

    @private.get("/stocks")
    async def stock_hunt(member: SignedIn):
        """The table with daily share prices, how far it goes back, and what to ask about it."""
        await within(view_rules(member=member))
        return await hunting(member.workspace)

    async def hunting(workspace, shared=False, now=None):
        """What the stock page needs to know. With `shared` only about connected databases, and without the reason when one cannot be read."""
        saved = await store()
        await saved.used(workspace)
        listed, connections, wanted = await asyncio.gather(*(read(workspace) for read in (saved.table_list, saved.connections, saved.to_read)))
        if shared:
            listed = []

        def fitting(tables):
            return [t for t in tables if market.has_prices(t["headers"], t["types"])]
        live = {t["id"]: t for c in connections for t in fitting(c["tables"])}
        wanted = [{**c, "tables": left} for c in wanted if (left := [t for t in c["tables"] if t["id"] in live])]
        sources = list({t["source"] for t in fitting(listed)})
        if not (wanted or sources):
            return {"table": None, "groups": []}
        try:
            async with live_tables(workspace, wanted, now) as (found, failed, _):
                tables = [*(await saved.tables(workspace, sources) if sources else []), *found]
                if failed and not tables:
                    raise ConnectionFailed(" ".join(failed))
                signals, example = await asyncio.to_thread(_hunt, tables)  # The engine chooses the table, so that the answers are about the same one.
            if not signals:
                return {"table": None, "groups": [], "unfit": True}
            source, ends = signals.source, market.ends_of(signals.source)
            if source.remote and example != market.WELL_KNOWN:  # Only some of the rows were read.
                try:
                    seen = await look_through(workspace, source.name, explore.View(days={"column": market.day_column(source.headers, source.types), "latest": True}, find=market.WELL_KNOWN))
                    example = market.WELL_KNOWN if any(market.WELL_KNOWN in row for row in seen["rows"]) else example
                except (ConnectionFailed, HTTPException):
                    pass  # Any other share is an example too.
            return {"table": source.name, "first": ends and ends[0], "last": ends and ends[1], "adjusted": market.adjusted_by(source),
                    "groups": market.hunts(signals, example, market.trading_days(ends)) if example else []}
        except ConnectionFailed as error:  # Some questions are still worth showing: those that need a month of prices at most.
            table = next(iter(live.values()), None) or fitting(listed)[0]
            unread = Table(table["name"], "", table["headers"], table["types"], [], remote={
                "rows": table["row_count"], "ranges": {market.day_column(table["headers"], table["types"]): [str(date.today() - timedelta(days=30)), str(date.today())]}})
            return {"table": table["name"], "groups": market.hunts(market.signals_of([unread], set())), "problem": UNREAD if shared else str(error)}

    @private.post("/explore")
    async def explore_table(body: Look, member: SignedIn):
        await within(view_rules(member=member))
        await (await store()).used(member.workspace)
        return await look_through(member.workspace, body.table, body.view)

    async def look_through(workspace, table, view):
        saved = await store()
        if connected := await saved.connected_table(workspace, table):
            target = databases.unseal(connected.pop("secret"), workspace)
            return await explore.in_database(target, connected.pop("verified"), connected, view, workspace)
        source = await saved.table_source(workspace, table)
        return await shown(await saved.tables(workspace, [source]) if source else [], table, view)

    @private.delete("", status_code=204)
    async def delete_workspace(member: SignedIn):
        if not member.admin:
            raise HTTPException(403, "Only an admin of the organization can delete everything.")
        await (await store()).remove_workspace(member.workspace)

    @private.post("/files", status_code=201)
    async def add_file(request: Request, member: SignedIn, name: Annotated[str, Query(max_length=300)]):
        await within(upload_rules(member))
        content = bytearray()
        async for chunk in request.stream():
            content += chunk
            if len(content) > MAX_BYTES:
                raise HTTPException(413, "Use a file of at most 4 MB.")
        content = bytes(content)
        try:
            upload = await asyncio.to_thread(read_file, name, content)
            await (await store()).add_file(member.workspace, upload, content)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return {"name": upload.name, "tables": len(upload.tables), "pages": len(upload.pages), "notes": upload.notes}

    @private.get("/files/{id}")
    async def file(id: UUID, member: SignedIn):
        found = await (await store()).file(member.workspace, id)
        if not found or not found["name"].casefold().endswith(".pdf"):
            raise HTTPException(404, "There is no such document.")
        return Response(found["content"], media_type="application/pdf",
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    @private.delete("/files/{id}", status_code=204)
    async def delete_file(id: UUID, member: SignedIn):
        if not await (await store()).remove_file(member.workspace, id):
            raise HTTPException(404, "This file was already removed.")

    # ---- Connected databases. The address goes in once and never comes out again. ----

    async def reaching_out(member: SignedIn):
        if not member.admin:
            raise HTTPException(403, "Only an admin of the organization can change database connections.")
        if not databases.available():
            raise HTTPException(503, "Databases cannot be connected on this server yet.")
        await within(connection_rules(member))
        async with memory.reading(member.workspace):
            yield

    Reaching = [Depends(reaching_out)]

    async def opened(member, id):
        found = await (await store()).connection(member.workspace, id)
        if not found:
            raise HTTPException(404, "This connection was already removed.")
        return found, databases.unseal(found["secret"], member.workspace)

    async def chosen_tables(target, seen, name, places):
        """Read the chosen tables once, so that whatever does not fit is said now and not with the first question."""
        listed = {(t["schema"], t["name"]) for t in seen["tables"]}
        wanted = list(dict.fromkeys(places))
        if gone := [databases.full_name(*place) for place in wanted if place not in listed]:
            raise ConnectionFailed(f"There is no readable table {', '.join(gone)}.")
        found, failed, _ = await databases.read([{"target": target, "verified": seen["verified"], "name": name, "tables": [
            {"schema": schema, "table": table, "name": databases.short_name(schema, table)} for schema, table in wanted]}])
        if failed:
            raise ConnectionFailed(failed[name])
        return list(zip(wanted, found))

    @private.post("/connections/look", dependencies=Reaching)
    async def look_at_database(body: Address):
        target = databases.parse(body.address)
        try:
            return {"database": target.database, **await databases.look(target, not body.trust)}
        except databases.Unproven:
            return {"unproven": target.host}

    @private.post("/connections", status_code=201, dependencies=Reaching)
    async def add_connection(body: NewConnection, member: SignedIn):
        target = databases.parse(body.address)
        seen = await databases.look(target, not body.trust)
        tables = await chosen_tables(target, seen, body.name, [(p.schema_name, p.name) for p in body.tables])
        id = await (await store()).add_connection(member.workspace, body.name, target.host, databases.seal(target, member.workspace),
                                                  seen["verified"], seen["can_write"], member.user, tables)
        return {"id": id}

    @private.get("/connections/{id}/tables", dependencies=Reaching)
    async def connection_tables(id: UUID, member: SignedIn):
        found, target = await opened(member, id)
        return await databases.look(target, found["verified"])

    @private.put("/connections/{id}/tables", status_code=204, dependencies=Reaching)
    async def change_connection(id: UUID, body: Places, member: SignedIn):
        found, target = await opened(member, id)
        tables = await chosen_tables(target, await databases.look(target, found["verified"]), found["name"], [(p.schema_name, p.name) for p in body.tables])
        if not await (await store()).change_tables(member.workspace, id, tables):
            raise HTTPException(404, "This connection was already removed.")

    @private.post("/connections/{id}/sync", dependencies=Reaching)
    async def sync_connection(id: UUID, member: SignedIn):
        """Look at the chosen tables again and say what is there now. Questions read them live anyway, this renews what the pages show."""
        found, target = await opened(member, id)
        known = {(t["schema"], t["table"]): t for c in await (await store()).connections(member.workspace) if c["id"] == str(id) for t in c["tables"]}
        seen = await databases.look(target, found["verified"])
        there = {(t["schema"], t["name"]) for t in seen["tables"]}
        if not (left := [place for place in known if place in there]):
            raise ConnectionFailed("None of the chosen tables can be read anymore. Choose other tables or check the rights of the login.")
        tables = await chosen_tables(target, seen, found["name"], left)
        if not await (await store()).refresh_tables(member.workspace, id, tables):
            raise HTTPException(404, "This connection was already removed.")
        return {"tables": [{"name": databases.full_name(*place), "newest": _newest(t),  # The database only estimates the rows of a large table.
                            **({"about": t.remote["rows"]} if t.remote else {"rows": len(t.rows), "added": len(t.rows) - known[place]["row_count"]})} for place, t in tables],
                "gone": [databases.full_name(*place) for place in known if place not in there]}

    @private.delete("/connections/{id}", status_code=204)
    async def delete_connection(id: UUID, member: SignedIn):
        if not member.admin:
            raise HTTPException(403, "Only an admin of the organization can change database connections.")
        if not await (await store()).remove_connection(member.workspace, id):
            raise HTTPException(404, "This connection was already removed.")

    @asynccontextmanager
    async def live_tables(workspace, wanted, now=None):
        """The rows of connected tables as they are now, what went wrong, and the addresses by name. `wanted` comes from the store.

        `now` stands for the state of shared prices. In the same state, large tables are not described again.
        """
        failed, ready_to_read = [], []
        for c in wanted:
            try:
                ready_to_read.append({"target": databases.unseal(c["secret"], workspace), "verified": c["verified"], "name": c["name"], "tables": c["tables"]})
            except ConnectionFailed as error:
                failed.append(f"{c['name']}: {error}")
        if not ready_to_read:
            yield [], failed, {}
            return
        addresses = {c["name"]: c for c in ready_to_read}
        if now and now in described:
            yield described[now], failed, addresses
            return
        async with memory.reading(workspace) as used:
            found, problems, size = await databases.read(ready_to_read)
            used(size)
            failed += [f"{name}: {problem}" for name, problem in problems.items()]
            if now and found and not failed and all(t.remote for t in found):
                described.clear()
                described[now] = found
            yield found, failed, addresses

    @private.post("/definitions", status_code=204)
    async def define(body: Definition, member: SignedIn):
        await (await store()).define(member.workspace, body.term, body.meaning)

    @private.delete("/definitions/{id}", status_code=204)
    async def delete_definition(id: UUID, member: SignedIn):
        if not await (await store()).remove_definition(member.workspace, id):
            raise HTTPException(404, "This definition was already removed.")

    @private.post("/reports", status_code=204)
    async def save_report(body: Report, member: SignedIn):
        await (await store()).save_report(member.workspace, body.title, body.model_dump())

    @private.delete("/reports/{id}", status_code=204)
    async def delete_report(id: UUID, member: SignedIn):
        if not await (await store()).remove_report(member.workspace, id):
            raise HTTPException(404, "This report was already removed.")

    @private.post("/keys", status_code=201)
    async def add_key(body: NewKey, member: SignedIn):
        if not member.admin:
            raise HTTPException(403, "Only an admin of the organization can create keys.")
        key = new_key()
        id = await (await store()).add_key(member.workspace, body.name, key_hash(key), member.user)
        return {"id": id, "key": key}  # The only time it is shown.

    @private.delete("/keys/{id}", status_code=204)
    async def delete_key(id: UUID, member: SignedIn):
        if not member.admin:
            raise HTTPException(403, "Only an admin of the organization can remove keys.")
        if not await (await store()).remove_key(member.workspace, id):
            raise HTTPException(404, "This key was already removed.")

    # ---- AI assistants. Without a key they reach the demo, with a key the workspace it was made in. ----

    async def open_desk(request):
        ready = await services.ready()
        given = request.headers.get("authorization")
        if given is None:
            who = visitor(request)

            @asynccontextmanager
            async def sources(sql=None):
                yield DEMO, _outline(DOCUMENTS) if database else [], DEMO_DEFINITIONS, [], [], {}

            async def ask_demo_events(question, thread):
                async for event in told(await demo_asked(who, question, thread)):
                    yield event
            return _desk(ready, DEMO_WORKSPACE, sources, ask_demo_events, lookup_rules(visitor=who))

        scheme, _, key = given.partition(" ")
        try:
            owner = await ready.store.use_key(key_hash(key.strip())) if ready.store and scheme.lower() == "bearer" else None
        except psycopg.Error as error:
            log.error("database unavailable: %s", type(error).__name__)
            raise HTTPException(503, "The key could not be checked. Please try again in a moment.") from None
        if not owner:
            raise HTTPException(401, "This key is not valid. It may have expired or been removed.", {"WWW-Authenticate": "Bearer"})
        member = Member(f"key {owner['id']}", owner["workspace"], False)

        @asynccontextmanager
        async def sources(sql=None):
            tables, documents, definitions, wanted = await asyncio.gather(*(read(member.workspace) for read in (
                ready.store.tables, ready.store.documents, ready.store.definitions, ready.store.to_read)))
            unread = []
            if sql is not None and market.NAME not in sql.casefold():  # Only the tables that the query can mean are worth a trip to the database.
                unread = [t["name"] for c in wanted for t in c["tables"] if t["name"] not in sql.casefold()]
                wanted = [{**c, "tables": left} for c in wanted if (left := [t for t in c["tables"] if t["name"] in sql.casefold()])]
            async with AsyncExitStack() as held:
                try:
                    live, failed, addresses = await held.enter_async_context(live_tables(member.workspace, wanted))
                except ConnectionFailed as error:
                    live, failed, addresses = [], [f"{', '.join(c['name'] for c in wanted)}: {error}"], {}
                yield [*tables, *live], _outline(documents), _terms(definitions), failed, unread, addresses

        async def ask_events(question, thread):
            await within(question_rules(member=member))
            async for event in from_workspace(member.workspace, thread, question, otherwise="Use run_sql and search_documents for the other sources."):
                yield event
        return _desk(ready, member.workspace, sources, ask_events, lookup_rules(member=member))

    def _desk(ready, workspace, sources, ask_events, rules):
        async def allow():
            if message := await refusal(ready.counter, rules):
                raise Refused(message)

        async def search(queries):
            return await ready.store.search(workspace, queries) if ready.store else []

        async def asking(question, thread):
            try:
                async for event in ask_events(question, thread):
                    yield event
            except HTTPException as error:
                raise Refused(error.detail) from None
        return Desk(workspace, sources, search, asking, allow)

    app.router.routes.append(Route("/api/mcp", Endpoint(open_desk)))

    async def member_allowed(member: SignedIn):
        await within(question_rules(member=member))

    @private.post("/ask", response_class=EventSourceResponse, dependencies=[Depends(member_allowed)])
    async def ask_workspace(body: Question, member: SignedIn):
        async for event in from_workspace(member.workspace, body.thread, body.question.strip(), chosen=body.sources):
            yield _sse(event)

    @private.post("/reports/{id}/ask", response_class=EventSourceResponse, dependencies=[Depends(member_allowed)])
    async def run_report(id: UUID, body: Rerun, member: SignedIn):
        async for event in from_workspace(member.workspace, body.thread, report=id):
            yield _sse(event)

    async def from_workspace(workspace, thread, question="", report=None, chosen=None, otherwise="You can leave it out under “Answer from”.", shared=False, now=None):
        try:
            saved = await store()
            files, tables, documents, definitions, wanted = await asyncio.gather(
                saved.files(workspace), saved.tables(workspace, chosen), saved.documents(workspace), saved.definitions(workspace), saved.to_read(workspace))
            if report and not (report := await saved.use_report(workspace, report)):
                yield {"type": "error", "message": "This report was removed."}
                return
        except psycopg.Error as error:
            log.error("database unavailable: %s", type(error).__name__)
            tables, documents, wanted = None, None, None
        if report and wanted:  # A report needs only its own databases. Another one that is down must not stop it.
            wanted = [c for c in wanted if c["name"] in report["files"]]
        if chosen is not None and tables is not None:
            documents = [d for d in documents if d["id"] in chosen]
            wanted = [{**c, "tables": left} for c in wanted if (left := [t for t in c["tables"] if t["id"] in chosen])]
            if set(chosen) - {f["id"] for f in files} - {t["id"] for c in wanted for t in c["tables"]}:
                yield {"type": "error", "message": GONE}
                return
        if tables is None or not (tables or documents or wanted):
            message = "Your files could not be loaded. Please try again." if tables is None else "Add a file first."
            yield {"type": "error", "message": message}
            return
        documents, definitions = _outline(documents), [] if shared else _terms(definitions)  # The words of a company are its own.
        if report:
            question = report["question"]
            # The saved query follows the definitions of its day. If one has changed, the question is planned again.
            same = all(d in definitions for d in report["definitions"])
            report = {"searches": report["searches"], "sql": report["sql"] if same else "", "used": report["definitions"] if same else []}
        @asynccontextmanager
        async def live():
            async with live_tables(workspace, wanted, now) as (found, failed, addresses):
                if failed and shared:
                    raise ConnectionFailed(UNREAD)
                if failed:
                    others = tables or documents or len(failed) < len(wanted)
                    raise ConnectionFailed(" ".join([*failed, *([otherwise] if others and not report else [])]))
                yield found, addresses

        asked = Asked(question, _conversation(str(thread), chosen), workspace, tables, documents, definitions, report, chosen is not None, live if wanted else None)
        if not report and (version := await as_it_is(asked, files, wanted, shared, now)):
            await recall(asked, version)
        async for event in told(asked):
            yield event

    async def as_it_is(asked, files, wanted, shared=False, now=None):
        """What an answer depends on, or None if nobody can tell whether a database has changed. Taken before anything is read, so a change in between is never missed."""
        marks = None
        if not await is_new((await services.ready()).graph, asked.thread):  # Saved answers are only for the first question.
            return None
        if shared:
            if not now:
                return None
            marks = [now] * len(wanted)
        elif wanted:
            try:
                marks = await databases.marks([{"target": databases.unseal(c["secret"], asked.workspace), "verified": c["verified"]} for c in wanted])
            except ConnectionFailed:  # The question itself then says what is wrong.
                return None
            if not marks:
                return None
        live = [[c["name"], mark, [[t["schema"], t["table"], t["name"]] for t in c["tables"]]] for c, mark in zip(wanted, marks or [])]
        return await asyncio.to_thread(saved.version, model, asked.tables, [asked.documents, [f["id"] for f in files]], asked.definitions, live)

    @app.exception_handler(RequestValidationError)
    async def not_valid(_, error):
        # The standard reply repeats what was sent, which can be an address with its password.
        return JSONResponse({"detail": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in error.errors()]}, 422)

    @app.exception_handler(ConnectionFailed)
    async def not_connected(_, error):
        return JSONResponse({"detail": str(error)}, 422)

    @app.exception_handler(WorkspaceFull)
    async def full(_, error):
        return JSONResponse({"detail": str(error)}, 409)

    @app.exception_handler(psycopg.Error)
    async def database_failed(_, error):
        log.error("database unavailable: %s", type(error).__name__)
        return JSONResponse({"detail": "Your workspace could not be reached. Please try again in a moment."}, 503)

    app.include_router(private)
    return app
