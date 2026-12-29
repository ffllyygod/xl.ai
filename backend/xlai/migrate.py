"""Apply migrations and load the demo documents. Runs during every Vercel build; safe to repeat."""
import asyncio
import os
import sys
from pathlib import Path

import psycopg
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from .store import Store, pool

ROOT = Path(__file__).resolve().parents[1]
DEMO = "demo"
LOCK = 726_190_441


async def migrate(url):
    async with await psycopg.AsyncConnection.connect(url, autocommit=True) as db:
        # One build at a time. The lock is released when this connection closes.
        await db.execute("SELECT pg_advisory_lock(%s)", (LOCK,))
        await db.execute("CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY)")
        done = {row[0] for row in await (await db.execute("SELECT name FROM migrations")).fetchall()}
        for file in sorted((ROOT / "migrations").glob("*.sql")):
            if file.name not in done:
                async with db.transaction():
                    await db.execute(file.read_text("utf-8"))
                    await db.execute("INSERT INTO migrations VALUES (%s)", (file.name,))
                print("applied", file.name)
        async with pool(url) as connections:
            await AsyncPostgresSaver(connections).setup()
            store = Store(connections)
            files = sorted((ROOT / "samples").glob("*.pdf"))
            for file in files:
                await store.add_document(DEMO, file.name, file.read_bytes())
            print("demo documents:", len(files))


if __name__ == "__main__":
    address = os.getenv("DATABASE_URL_UNPOOLED") or os.getenv("DATABASE_URL")
    if not address:
        sys.exit(0 if not os.getenv("VERCEL") else "DATABASE_URL is missing.")
    asyncio.run(migrate(address))
