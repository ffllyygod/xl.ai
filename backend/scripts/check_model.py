"""Check that the configured provider supports what xl.ai needs. Uses invented data only.

Run from backend/: uv run --env-file ../.env.local python scripts/check_model.py
"""
import asyncio
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402

from xlai.api import DEMO, DOCUMENTS, WORKSPACE  # noqa: E402
from xlai.graph import Context, ask, build  # noqa: E402
from xlai.llm import Model, ModelUnavailable  # noqa: E402
from xlai.store import Store, pool  # noqa: E402
from xlai.tables import Engine  # noqa: E402

# Each entry is one conversation.
TALKS = [
    ["Which invoices were billed above the contract rate?"],
    ["How much notice do we have to give Brightwater Chemicals?", "And Kestrel?"],
    ["Which supplier is the best?", "lowest total spend"],
    ["Who has to approve an invoice of EUR 26,001.50?"],
    ["How much did we overpay in total compared with the contracts?"],
    ["Which suppliers did we spend the most with?"],
    ["How many employees do we have?"],
]


async def question(graph, store, model, thread, text):
    started, answer, sql, status, steps, rows, pages, problems = time.monotonic(), "", "", "?", [], [], [], []
    try:
        with Engine(DEMO) as engine:
            context = Context(engine, model, lambda queries: store.search(WORKSPACE, queries),
                              [{"name": d["name"], "pages": len(d["pages"])} for d in DOCUMENTS])
            async for event in ask(graph, thread, text, context):
                if event["type"] == "token":
                    answer += event["text"]
                elif event["type"] == "restart":
                    answer = ""
                elif event["type"] == "step":
                    steps.append(event["id"])
                rows = event.get("rows", rows)
                problems = event.get("problems", problems)
                pages = [f"[{p['number']}] {p['document']} p{p['page']}" for p in event.get("passages", [])] or pages
                sql = event.get("sql", sql)
                status = event.get("status", status)
    except ModelUnavailable as error:
        status = f"unavailable: {error} ({str(error.__cause__)[:300]})"
    cited = [p for p in pages if p.split("]")[0].strip("[") in re.findall(r"\d+", " ".join(re.findall(r"\[([\d, ]+)\]", answer)))]
    print(f"\n{text}\n  {status} in {time.monotonic() - started:.1f}s, {' > '.join(steps)}\n  SQL: {sql[:700]}\n  rows: {len(rows)} "
          f"{rows[:8]}\n  answer: {answer}\n  cited: {cited}\n  problems: {problems}", flush=True)


async def talk(graph, store, model, texts):
    for text in texts:
        await question(graph, store, model, texts[0], text)


async def main():
    model = Model.from_env()
    if not model or not os.getenv("DATABASE_URL"):
        sys.exit("Set DATABASE_URL and a model first. See .env.example.")
    print("models:", ", ".join(chat.model_name for chat in model.chats))
    async with pool(os.environ["DATABASE_URL"]) as connections:
        await asyncio.gather(*(talk(build(InMemorySaver()), Store(connections), model, texts) for texts in TALKS))


asyncio.run(main())
