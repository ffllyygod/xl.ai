"""Postgres access. Every method that touches customer data requires a workspace."""
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .documents import passages, read_pages

KEEP_THREADS = "7 days"


def pool(url, timeout=10):
    # prepare_threshold=None: Neon's pooled address runs PgBouncer in transaction mode.
    return AsyncConnectionPool(url, min_size=0, max_size=6, max_idle=30, timeout=timeout, open=False,
                               check=AsyncConnectionPool.check_connection,
                               kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row})


class Store:
    def __init__(self, connections):
        self.pool = connections

    async def add_document(self, workspace, name, content):
        """Add or replace a document. All of its passages change together."""
        pages = read_pages(name, content)
        found = passages(pages)
        async with self.pool.connection() as db, db.transaction():
            await db.execute("INSERT INTO workspaces (id) VALUES (%s) ON CONFLICT DO NOTHING", (workspace,))
            await db.execute("DELETE FROM sources WHERE workspace_id = %s AND name = %s", (workspace, name))
            row = await (await db.execute(
                "INSERT INTO sources (workspace_id, name, content, pages) VALUES (%s, %s, %s, %s) RETURNING id",
                (workspace, name, content, pages))).fetchone()
            async with db.cursor() as cursor:
                await cursor.executemany(
                    "INSERT INTO passages (source_id, source_name, page, text) VALUES (%s, %s, %s, %s)",
                    [(row["id"], name, p.page, p.text) for p in found])

    async def documents(self, workspace):
        async with self.pool.connection() as db:
            return await (await db.execute(
                "SELECT name, pages FROM sources WHERE workspace_id = %s ORDER BY name", (workspace,))).fetchall()

    async def search(self, workspace, queries, limit=10):
        """Full-text search. Any word may match; results from several queries are merged by rank."""
        scores, rows = {}, {}
        async with self.pool.connection() as db:
            for query in queries:
                found = await (await db.execute(
                    """
                    WITH q AS (SELECT replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery AS words)
                    SELECT p.id, p.source_name AS name, p.page, p.text
                    FROM passages p JOIN sources s ON s.id = p.source_id, q
                    WHERE s.workspace_id = %s AND p.search @@ q.words
                    ORDER BY ts_rank_cd(p.search, q.words) DESC, p.id LIMIT %s
                    """, (query[:300], workspace, limit))).fetchall()
                for rank, row in enumerate(found):
                    rows[row["id"]] = row
                    scores[row["id"]] = scores.get(row["id"], 0) + 1 / (60 + rank)
        best = sorted(scores, key=lambda key: (-scores[key], key))[:limit]
        return [{k: rows[key][k] for k in ("name", "page", "text")} for key in best]

    async def use_thread(self, workspace, thread):
        """Claim a thread for this workspace. False means it belongs to another one."""
        async with self.pool.connection() as db:
            await db.execute("INSERT INTO workspaces (id) VALUES (%s) ON CONFLICT DO NOTHING", (workspace,))
            row = await (await db.execute(
                """
                INSERT INTO threads (id, workspace_id) VALUES (%s, %s)
                ON CONFLICT (id) DO UPDATE SET used_at = now() WHERE threads.workspace_id = excluded.workspace_id
                RETURNING id
                """, (thread, workspace))).fetchone()
        return row is not None

    async def expired_threads(self, limit=20):
        async with self.pool.connection() as db:
            rows = await (await db.execute(
                f"DELETE FROM threads WHERE id IN (SELECT id FROM threads WHERE used_at < now() - interval "
                f"'{KEEP_THREADS}' ORDER BY used_at LIMIT %s) RETURNING id", (limit,))).fetchall()
        return [str(row["id"]) for row in rows]
