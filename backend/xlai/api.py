"""HTTP API. Everything lives under /api."""
import asyncio
import logging
import os
import random
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import BaseModel, Field

from . import exact
from .auth import Login, LoginUnavailable, Member, NotSignedIn
from .documents import read_pages
from .graph import Context, ask, build
from .files import read_file
from .limits import MemoryCounter, anonymous, question_rules, refusal, upload_rules
from .llm import Model, ModelUnavailable
from .store import MAX_FILES, MAX_WORKSPACE_BYTES, SharedCounter, Store, WorkspaceFull, pool
from .tables import MAX_BYTES, Engine, read_table
from .suggest import questions
from .watch import watched

log = logging.getLogger("xlai")
SAMPLES = Path(__file__).resolve().parents[1] / "samples"
DEMO = [read_table(name, (SAMPLES / name).read_text("utf-8")) for name in ("invoices.csv", "suppliers.csv")]
DOCUMENTS = [{"name": file.name, "pages": read_pages(file.name, file.read_bytes())}
             for file in sorted(SAMPLES.glob("*.pdf"))]
DEMO_WORKSPACE = "demo"
DOCUMENT_QUESTIONS = [
    "Which invoices were billed above the contract rate?",
    "How much notice do we have to give Brightwater Chemicals?",
]
TABLE_QUESTIONS = [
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


def _described(name, label, count, headers, types, preview):
    return {"name": name, "file": label, "rows": count, "preview": preview,
            "columns": [{"name": h, "type": k} for h, k in zip(headers, types)]}


def create_app(model=None, counter=None, database=None, login=None):
    app = FastAPI(title="xl.ai", docs_url=None, redoc_url=None, openapi_url=None)
    model = model or Model.from_env()
    database = database or os.getenv("DATABASE_URL")
    login = login or _login()
    services = Services(database, counter or MemoryCounter())

    @app.get("/api/health")
    def health():
        return {"ok": True, "model": model is not None, "documents": bool(database), "accounts": bool(login and database)}

    # ---- Answering, shared by the demo and private workspaces ----

    async def model_events(question, thread, workspace, tables, documents):
        ready = await services.ready()
        if ready.store and not await ready.store.use_thread(workspace, thread):
            yield {"type": "error", "message": "This conversation is not available. Start a new one."}
            return

        async def search(queries):
            return await ready.store.search(workspace, queries)

        engine = await asyncio.to_thread(Engine, tables)
        try:
            context = Context(engine, model, search if documents else None, documents)
            async for event in ask(ready.graph, thread, question, context):
                yield event
        finally:
            engine.db.close()
            if ready.store:
                await ready.store.forget_if_removed(thread)

    async def events(question, thread, workspace, tables, documents):
        started = False
        try:
            if model is None:
                raise ModelUnavailable("NotConfigured")
            async for event in model_events(question, thread, workspace, tables, documents):
                started = started or event["type"] == "token"
                yield event
            if services.store and random.random() < 0.05:
                try:
                    await services.store.clean_up()
                except psycopg.Error as error:
                    log.warning("cleanup failed: %s", type(error).__name__)
            return
        except ModelUnavailable as error:
            log.warning("model unavailable: %s", error)
        except psycopg.Error as error:
            log.error("database unavailable: %s", type(error).__name__)
        if started:
            yield {"type": "error", "message": "The answer stopped before it was finished and checked. Ask again."}
        elif simple := exact.answer(tables, question):
            yield {"type": "token", "text": simple["answer"]}
            yield {"type": "note", "text": simple["evidence"]}
            yield {"type": "done", "status": "answered", "mode": "exact"}
        else:
            example = next((f", such as “Total of {h}”" for t in tables for h, k in zip(t.headers, t.types)
                            if k.startswith("DECIMAL")), "")
            yield {"type": "error", "message": "Full answers are not available right now. Exact column "
                                               f"questions still work{example}."}

    async def stream(*args):
        async with watched() as mark:
            async for event in events(*args):
                if event["type"] != "token":
                    mark(event.get("id", event["type"]))
                yield ServerSentEvent(event=event["type"], data=event)

    async def within(rules):
        ready = await services.ready()
        if message := await refusal(ready.counter, rules):
            raise HTTPException(429, message)

    # ---- The open demo ----

    @app.get("/api/demo")
    def demo():
        tables = [_described(t.name, t.source, len(t.rows), t.headers, t.types, t.rows[:50]) for t in DEMO]
        suggested = [*(DOCUMENT_QUESTIONS if database else []), *TABLE_QUESTIONS] if model else EXACT_QUESTIONS
        return {"tables": tables, "documents": DOCUMENTS, "questions": suggested, "model": model is not None}

    @app.get("/api/demo/files/{name}")
    def demo_file(name: str):
        if name not in {d["name"] for d in DOCUMENTS}:
            raise HTTPException(404, "There is no such document.")
        return FileResponse(SAMPLES / name, media_type="application/pdf", content_disposition_type="inline")

    async def visitor_allowed(request: Request):
        address = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
        await within(question_rules(visitor=anonymous(address, database or "local")))

    # Limits and login run as dependencies: once a stream has started, its status code can no longer change.
    @app.post("/api/ask", response_class=EventSourceResponse, dependencies=[Depends(visitor_allowed)])
    async def ask_demo(body: Question):
        documents = [{"name": d["name"], "pages": len(d["pages"])} for d in DOCUMENTS] if database else []
        async for event in stream(body.question.strip(), str(body.thread), DEMO_WORKSPACE, DEMO, documents):
            yield event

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
        files, tables, documents = await asyncio.gather(
            saved.files(member.workspace), saved.table_list(member.workspace), saved.documents(member.workspace))
        return {"files": files, "documents": documents, "admin": member.admin,
                "tables": [_described(t["name"], t["label"], t["row_count"], t["headers"], t["types"], t["preview"]) for t in tables],
                "limits": {"files": MAX_FILES, "bytes": MAX_WORKSPACE_BYTES, "file_bytes": MAX_BYTES},
                "questions": questions(tables, documents)}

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
        except WorkspaceFull as error:
            raise HTTPException(409, str(error)) from None
        return {"name": upload.name, "tables": len(upload.tables), "pages": len(upload.pages)}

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

    async def member_allowed(member: SignedIn):
        await within(question_rules(member=member))

    @private.post("/ask", response_class=EventSourceResponse, dependencies=[Depends(member_allowed)])
    async def ask_workspace(body: Question, member: SignedIn):
        try:
            saved = await store()
            tables, documents = await asyncio.gather(saved.tables(member.workspace), saved.documents(member.workspace))
        except psycopg.Error as error:
            log.error("database unavailable: %s", type(error).__name__)
            tables, documents = None, None
        if tables is None or not (tables or documents):
            message = "Add a file first." if tables is not None else "Your files could not be loaded. Please try again."
            yield ServerSentEvent(event="error", data={"type": "error", "message": message})
            return
        documents = [{"name": d["name"], "pages": len(d["pages"])} for d in documents]
        async for event in stream(body.question.strip(), str(body.thread), member.workspace, tables, documents):
            yield event

    @app.exception_handler(psycopg.Error)
    async def database_failed(_, error):
        log.error("database unavailable: %s", type(error).__name__)
        return JSONResponse({"detail": "Your workspace could not be reached. Please try again in a moment."}, 503)

    app.include_router(private)
    return app
