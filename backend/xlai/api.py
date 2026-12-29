"""HTTP API. Everything lives under /api."""
import logging
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field

from . import exact
from .graph import ask
from .limits import Limiter
from .llm import Model, ModelUnavailable
from .tables import Engine, read_table

log = logging.getLogger("xlai")
SAMPLES = Path(__file__).resolve().parents[1] / "samples"
DEMO = [read_table(name, (SAMPLES / name).read_text("utf-8")) for name in ("invoices.csv", "suppliers.csv")]
QUESTIONS = [
    "Which suppliers did we spend the most with?",
    "Which invoices were paid more than 10 days late?",
    "How does monthly spend change over the year?",
    "What share of spend goes to each country?",
]
EXACT_QUESTIONS = ["Total of total_eur", "Average of unit_price_eur", "Highest quantity", "Missing paid_date"]


class Question(BaseModel):
    question: str = Field(min_length=2, max_length=500)


def create_app(model=None, limiter=None):
    app = FastAPI(title="xl.ai", docs_url=None, redoc_url=None, openapi_url=None)
    model = model or Model.from_env()
    limiter = limiter or Limiter()

    @app.get("/api/health")
    def health():
        return {"ok": True, "model": model is not None}

    @app.get("/api/demo")
    def demo():
        tables = [{"name": t.name, "file": t.source, "rows": len(t.rows),
                   "columns": [{"name": h, "type": k} for h, k in zip(t.headers, t.types)],
                   "preview": t.rows[:50]} for t in DEMO]
        return {"tables": tables, "questions": QUESTIONS if model else EXACT_QUESTIONS, "model": model is not None}

    def allowed(request: Request):
        visitor = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
        if not limiter.allow(visitor):
            raise HTTPException(429, "The demo is busy. Please try again in a minute.")

    async def events(question):
        started = False
        try:
            if model is None:
                raise ModelUnavailable("NotConfigured")
            with Engine(DEMO) as engine:
                async for event in ask(question, engine, model):
                    started = started or event["type"] == "token"
                    yield event
            return
        except ModelUnavailable as error:
            log.warning("model unavailable: %s", error)
        if started:
            yield {"type": "error", "message": "The model stopped before finishing. The table is complete; "
                                               "ask again for the written answer."}
        elif simple := exact.answer(DEMO, question):
            yield {"type": "token", "text": simple["answer"]}
            yield {"type": "note", "text": simple["evidence"]}
            yield {"type": "done", "status": "answered", "mode": "exact"}
        else:
            yield {"type": "error", "message": "The language model is not available right now. Exact column "
                                               "questions still work, such as “Total of total_eur”."}

    # The limit runs as a dependency: once a stream has started, its status code can no longer change.
    @app.post("/api/ask", response_class=EventSourceResponse, dependencies=[Depends(allowed)])
    async def ask_question(body: Question):
        async for event in events(body.question.strip()):
            yield ServerSentEvent(event=event["type"], data=event)

    return app
