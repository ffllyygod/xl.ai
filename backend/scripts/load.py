"""How many questions can one server process answer at the same time?

    TEST_DATABASE_URL=postgresql://... uv run python -m scripts.load [--rows 132] [--at 1 10 25 50 100]

Runs the real app over HTTP with the real database, engine and checks. Only the model is a stand-in that waits as long
as a real one, so the test costs nothing and shows what the server itself adds. Rate limits are switched off.
"""
import argparse
import asyncio
import json
import logging
import multiprocessing
import os
import resource
import statistics
import time
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import uvicorn

from xlai import api
from xlai.llm import Model, Plan
from xlai.migrate import migrate
from xlai.tables import read_table

PLAN, FIRST_WORD, WORDS, BETWEEN = 2.0, 1.0, 40, .025
WAITING = PLAN + FIRST_WORD + WORDS * BETWEEN  # What a question takes when the server needs no time at all.
PORT = 8123


class Chat:
    model_name = "stand-in"

    def with_structured_output(self, *_, **__):
        return self

    async def ainvoke(self, _):
        await asyncio.sleep(PLAN)
        return Plan(action="query", sql="SELECT supplier, SUM(total_eur) AS spend FROM invoices GROUP BY supplier ORDER BY spend DESC LIMIT 5")

    async def astream(self, _):
        await asyncio.sleep(FIRST_WORD)
        for _ in range(WORDS):
            await asyncio.sleep(BETWEEN)
            yield SimpleNamespace(text="spend ")


def serve(url, rows, pipe):
    logging.disable(logging.CRITICAL)
    invoices, suppliers = api.DEMO
    many = (invoices.rows * (rows // len(invoices.rows) + 1))[:rows]
    api.DEMO[:] = [read_table("invoices.csv", "\n".join([",".join(invoices.headers), *(",".join(row) for row in many)])), suppliers]
    with patch.object(api, "question_rules", lambda **_: [SimpleNamespace(key=f"load:{uuid.uuid4()}", most=1, seconds=60, message="")]):
        server = uvicorn.Server(uvicorn.Config(api.create_app(Model(Chat()), database=url), port=PORT, log_level="critical"))

        async def run():
            task = asyncio.create_task(server.serve())
            while not task.done():
                if pipe.poll():
                    pipe.recv()
                    used = resource.getrusage(resource.RUSAGE_SELF)
                    pipe.send((used.ru_utime + used.ru_stime, used.ru_maxrss / 1024))
                await asyncio.sleep(.05)
        asyncio.run(run())


async def question(client, number):
    started, first, last = time.monotonic(), None, {}
    try:
        async with client.stream("POST", f"http://127.0.0.1:{PORT}/api/ask", json={"question": f"Spend by supplier, {number}"}) as response:
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    last = json.loads(line[6:])
                    if last["type"] == "token" and first is None:
                        first = time.monotonic() - started
    except httpx.HTTPError as error:
        last = {"status": type(error).__name__}
    return time.monotonic() - started, first, last.get("mode") == "model" and last.get("status") == "answered"


async def measure(sizes, pipe):
    print(f"A question waits {WAITING:.1f} s for the stand-in model. Everything above that is the server.\n")
    print("| At the same time | Finished | Half within | 95% within | Added by the server (half) | Processor per question | Memory at most |\n|" + "---:|" * 7)
    async with httpx.AsyncClient(timeout=60, limits=httpx.Limits(max_connections=None)) as client:
        await question(client, uuid.uuid4())  # The first question also opens the database and builds the graph.
        for size in sizes:
            pipe.send(1)
            before, _ = await asyncio.to_thread(pipe.recv)
            found = await asyncio.gather(*(question(client, uuid.uuid4()) for _ in range(size)))
            pipe.send(1)
            after, memory = await asyncio.to_thread(pipe.recv)
            times = sorted(seconds for seconds, _, good in found if good) or [0]
            half, most = statistics.median(times), times[max(0, round(len(times) * .95) - 1)]
            print(f"| {size} | {sum(good for *_, good in found)} | {half:.1f} s | {most:.1f} s | {half - WAITING:.2f} s | "
                  f"{(after - before) / size * 1000:.0f} ms | {memory:.0f} MB |", flush=True)


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    options.add_argument("--rows", type=int, default=132)
    options.add_argument("--at", type=int, nargs="+", default=[1, 10, 25, 50, 100])
    given = options.parse_args()
    url = os.environ["TEST_DATABASE_URL"]  # Never DATABASE_URL: this writes a conversation for every question.
    asyncio.run(migrate(url))
    ours, theirs = multiprocessing.Pipe()
    server = multiprocessing.Process(target=serve, args=(url, given.rows, theirs), daemon=True)
    server.start()
    for _ in range(100):
        try:
            httpx.get(f"http://127.0.0.1:{PORT}/api/health")
            break
        except httpx.HTTPError:
            time.sleep(.1)
    asyncio.run(measure(given.at, ours))
    server.terminate()
