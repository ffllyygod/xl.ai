"""HTTP API. Everything lives under /api."""
import logging
import os
import random
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import BaseModel, Field

from . import exact
from .documents import read_pages
from .graph import Context, ask, build
from .limits import Limiter
from .llm import Model, ModelUnavailable
from .store import Store, pool
from .tables import Engine, read_table
from .watch import watched

log = logging.getLogger("xlai")
SAMPLES = Path(__file__).resolve().parents[1] / "samples"
DEMO = [read_table(name, (SAMPLES / name).read_text("utf-8")) for name in ("invoices.csv", "suppliers.csv")]
DOCUMENTS = [{"name": file.name, "pages": read_pages(file.name, file.read_bytes())}
             for file in sorted(SAMPLES.glob("*.pdf"))]
WORKSPACE = "demo"
DOCUMENT_QUESTIONS = [
    "Which invoices were billed above the contract rate?",
    "How much notice do we have to give Brightwater Chemicals?",
]
QUESTIONS = [
    "Which suppliers did we spend the most with?",
    "Which invoices were paid more than 10 days late?",
    "How does monthly spend change over the year?",
    "What share of spend goes to each country?",
]
EXACT_QUESTIONS = ["Total of total_eur", "Average of unit_price_eur", "Highest quantity", "Missing paid_date"]


class Question(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    thread: UUID = Field(default_factory=uuid4)


class Services:
    """The graph and the document store. Created on first use, because both belong to the running event loop.

    Without a database the app answers table questions and forgets conversations on restart.
    """

    def __init__(self, url):
        self.url, self.graph, self.store, self.pool, self.saver = url, None, None, None, None

    async def ready(self):
        if self.graph is None:
            if self.url:
                self.pool = pool(self.url)
                self.store = Store(self.pool)
            self.saver = AsyncPostgresSaver(self.pool) if self.url else InMemorySaver()
            self.graph = build(self.saver)
        if self.pool:
            await self.pool.open()  # Does nothing when already open.
        return self

    async def forget_old_threads(self):
        if self.store:
            for thread in await self.store.expired_threads():
                await self.saver.adelete_thread(thread)


def create_app(model=None, limiter=None, database=None):
    app = FastAPI(title="xl.ai", docs_url=None, redoc_url=None, openapi_url=None)
    model = model or Model.from_env()
    limiter = limiter or Limiter()
    database = database or os.getenv("DATABASE_URL")
    services = Services(database)

    @app.get("/api/health")
    def health():
        return {"ok": True, "model": model is not None, "documents": bool(database)}

    @app.get("/api/demo")
    def demo():
        tables = [{"name": t.name, "file": t.source, "rows": len(t.rows),
                   "columns": [{"name": h, "type": k} for h, k in zip(t.headers, t.types)],
                   "preview": t.rows[:50]} for t in DEMO]
        questions = [*(DOCUMENT_QUESTIONS if database else []), *QUESTIONS] if model else EXACT_QUESTIONS
        return {"tables": tables, "documents": DOCUMENTS, "questions": questions, "model": model is not None}

    @app.get("/api/demo/files/{name}")
    def demo_file(name: str):
        if name not in {d["name"] for d in DOCUMENTS}:
            raise HTTPException(404, "There is no such document.")
        return FileResponse(SAMPLES / name, media_type="application/pdf", content_disposition_type="inline")

    def allowed(request: Request):
        visitor = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
        if not limiter.allow(visitor):
            raise HTTPException(429, "The demo is busy. Please try again in a minute.")

    async def model_events(question, thread):
        ready = await services.ready()
        if ready.store and not await ready.store.use_thread(WORKSPACE, thread):
            yield {"type": "error", "message": "This conversation is not available. Start a new one."}
            return

        async def search(queries):
            return await ready.store.search(WORKSPACE, queries)

        with Engine(DEMO) as engine:
            context = Context(engine, model, search if ready.store else None,
                              [{"name": d["name"], "pages": len(d["pages"])} for d in DOCUMENTS] if ready.store else [])
            async for event in ask(ready.graph, thread, question, context):
                yield event

    async def events(question, thread):
        started = False
        try:
            if model is None:
                raise ModelUnavailable("NotConfigured")
            async for event in model_events(question, thread):
                started = started or event["type"] == "token"
                yield event
            if random.random() < 0.05:
                try:
                    await services.forget_old_threads()
                except psycopg.Error as error:
                    log.warning("cleanup failed: %s", type(error).__name__)
            return
        except ModelUnavailable as error:
            log.warning("model unavailable: %s", error)
        except psycopg.Error as error:
            log.error("database unavailable: %s", type(error).__name__)
        if started:
            yield {"type": "error", "message": "The answer stopped before it was finished and checked. Ask again."}
        elif simple := exact.answer(DEMO, question):
            yield {"type": "token", "text": simple["answer"]}
            yield {"type": "note", "text": simple["evidence"]}
            yield {"type": "done", "status": "answered", "mode": "exact"}
        else:
            yield {"type": "error", "message": "Full answers are not available right now. Exact column "
                                               "questions still work, such as “Total of total_eur”."}

    # The limit runs as a dependency: once a stream has started, its status code can no longer change.
    @app.post("/api/ask", response_class=EventSourceResponse, dependencies=[Depends(allowed)])
    async def ask_question(body: Question):
        async with watched() as mark:
            async for event in events(body.question.strip(), str(body.thread)):
                if event["type"] != "token":
                    mark(event.get("id", event["type"]))
                yield ServerSentEvent(event=event["type"], data=event)

    return app
