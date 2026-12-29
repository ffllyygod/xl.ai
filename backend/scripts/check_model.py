"""Check that the configured provider supports what xl.ai needs. Uses invented data only.

Run from backend/: uv run --env-file ../.env.local python scripts/check_model.py
"""
import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import openai  # noqa: E402

from xlai.api import DEMO, QUESTIONS  # noqa: E402
from xlai.graph import ask  # noqa: E402
from xlai.llm import Model, ModelUnavailable  # noqa: E402
from xlai.tables import Engine  # noqa: E402


async def question(model, text):
    started, first, answer, sql, status = time.monotonic(), None, "", "", "?"
    try:
        with Engine(DEMO) as engine:
            async for event in ask(text, engine, model):
                if event["type"] == "token":
                    first = first or time.monotonic() - started
                    answer += event["text"]
                sql = event.get("sql", sql)
                status = event.get("status", status)
    except ModelUnavailable as error:
        status = f"unavailable: {error} ({str(error.__cause__)[:300]})"
    print(f"\n{text}\n  {status}, first words {first or 0:.1f}s, total {time.monotonic() - started:.1f}s\n  {sql}\n  {answer}", flush=True)


async def main():
    model = Model.from_env()
    if not model:
        sys.exit("Set LLM_API_KEY in .env.local first.")
    print("model:", model.chat.model_name)
    texts = [*QUESTIONS, "Which supplier is the best?", "How many employees do we have?"]
    await asyncio.gather(*(question(model, text) for text in texts))
    client = openai.AsyncOpenAI(api_key=os.environ["LLM_API_KEY"], base_url=str(model.chat.openai_api_base))
    name = os.getenv("EMBED_MODEL", "nvidia/nemotron-3.5-embed-1b")
    try:
        reply = await client.embeddings.create(model=name, input=["payment terms"], encoding_format="float",
                                               extra_body={"input_type": "query"})
        print(f"\nembeddings: {name} returns {len(reply.data[0].embedding)} dimensions")
    except openai.OpenAIError as error:
        print(f"\nembeddings: {name} failed: {str(error)[:300]}")


asyncio.run(main())
