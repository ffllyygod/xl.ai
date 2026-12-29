"""Postgres access. Every method that touches customer data requires a workspace."""
import csv
import io
import time

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from .documents import passages, read_pages
from .files import Upload, to_csv, unique_names
from .tables import Table

KEEP_THREADS = "7 days"
KEEP_WORKSPACES = "30 days"
MAX_FILES = 20
MAX_WORKSPACE_BYTES = 12 * 1024 * 1024
PREVIEW = 50


class WorkspaceFull(Exception):
    """The upload does not fit. The message is for the user."""


def pool(url, timeout=10):
    # prepare_threshold=None: Neon's pooled address runs PgBouncer in transaction mode.
    return AsyncConnectionPool(url, min_size=0, max_size=6, max_idle=30, timeout=timeout, open=False,
                               check=AsyncConnectionPool.check_connection,
                               kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row})


async def _forget(db, threads):
    """Delete conversations with everything the graph saved for them, including quoted rows and pages."""
    for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
        await db.execute(f"DELETE FROM {table} WHERE thread_id = ANY(%s)", ([str(t) for t in threads],))


class Store:
    def __init__(self, connections):
        self.pool = connections

    async def add_document(self, workspace, name, content):
        """For the demo, which is loaded again on every build. Its conversations stay."""
        await self.add_file(workspace, Upload(name, len(content), pages=read_pages(name, content)), content, forget=False)

    async def add_file(self, workspace, upload, content, forget=True):
        """Add a file, or replace the one with the same name. Everything about it changes together."""
        found = passages(upload.pages)
        async with self.pool.connection() as db, db.transaction():
            # Updating the workspace row makes parallel uploads wait for each other, so the limits below hold.
            await db.execute("INSERT INTO workspaces (id) VALUES (%s) ON CONFLICT (id) DO UPDATE SET used_at = now()", (workspace,))
            replaced = await (await db.execute("DELETE FROM sources WHERE workspace_id = %s AND name = %s RETURNING id",
                                               (workspace, upload.name))).fetchall()
            if replaced and forget:
                await self._forget_all(db, workspace)
            used = await (await db.execute("SELECT count(*) AS files, coalesce(sum(size), 0) AS size FROM sources "
                                           "WHERE workspace_id = %s", (workspace,))).fetchone()
            if used["files"] >= MAX_FILES:
                raise WorkspaceFull(f"A workspace holds {MAX_FILES} files. Remove one first.")
            if used["size"] + upload.size > MAX_WORKSPACE_BYTES:
                raise WorkspaceFull("A workspace holds 12 MB. Remove a file first.")
            # The rows of a table are kept as CSV below, so its original file is not stored.
            row = await (await db.execute(
                "INSERT INTO sources (workspace_id, name, content, pages, size) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (workspace, upload.name, content if upload.pages else b"", upload.pages, upload.size))).fetchone()
            taken = await (await db.execute("SELECT name FROM tables WHERE workspace_id = %s", (workspace,))).fetchall()
            async with db.cursor() as cursor:
                await cursor.executemany(
                    "INSERT INTO passages (source_id, source_name, page, text) VALUES (%s, %s, %s, %s)",
                    [(row["id"], upload.name, p.page, p.text) for p in found])
                await cursor.executemany(
                    "INSERT INTO tables (source_id, workspace_id, name, label, headers, types, row_count, preview, csv) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    [(row["id"], workspace, t.name, t.source, t.headers, t.types, len(t.rows), Jsonb(t.rows[:PREVIEW]), to_csv(t.rows))
                     for t in unique_names(upload.tables, {t["name"] for t in taken})])

    async def files(self, workspace):
        async with self.pool.connection() as db:
            return await (await db.execute(
                "SELECT id::text, name, size, cardinality(pages) AS pages FROM sources WHERE workspace_id = %s ORDER BY name",
                (workspace,))).fetchall()

    async def file(self, workspace, id):
        async with self.pool.connection() as db:
            return await (await db.execute("SELECT name, content FROM sources WHERE workspace_id = %s AND id = %s",
                                           (workspace, id))).fetchone()

    async def remove_file(self, workspace, id):
        """Delete a file, what was read from it, and the conversations that may quote it."""
        async with self.pool.connection() as db, db.transaction():
            gone = await (await db.execute("DELETE FROM sources WHERE workspace_id = %s AND id = %s RETURNING id",
                                           (workspace, id))).fetchone()
            if gone:
                await self._forget_all(db, workspace)
        return gone is not None

    async def remove_workspace(self, workspace):
        async with self.pool.connection() as db, db.transaction():
            await self._forget_all(db, workspace)
            await db.execute("DELETE FROM workspaces WHERE id = %s", (workspace,))

    async def _forget_all(self, db, workspace):
        rows = await (await db.execute("DELETE FROM threads WHERE workspace_id = %s RETURNING id", (workspace,))).fetchall()
        await _forget(db, [row["id"] for row in rows])

    async def documents(self, workspace):
        async with self.pool.connection() as db:
            return await (await db.execute(
                "SELECT id::text, name, pages FROM sources WHERE workspace_id = %s AND cardinality(pages) > 0 ORDER BY name",
                (workspace,))).fetchall()

    async def table_list(self, workspace):
        async with self.pool.connection() as db:
            return await (await db.execute(
                "SELECT name, label, headers, types, row_count, preview FROM tables WHERE workspace_id = %s ORDER BY label, id",
                (workspace,))).fetchall()

    async def tables(self, workspace):
        """All rows of all tables, ready for the engine."""
        async with self.pool.connection() as db:
            found = await (await db.execute("SELECT name, label, headers, types, csv FROM tables WHERE workspace_id = %s ORDER BY id",
                                            (workspace,))).fetchall()
        return [Table(t["name"], t["label"], t["headers"], t["types"], list(csv.reader(io.StringIO(t["csv"], newline=""))))
                for t in found]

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
            await db.execute("INSERT INTO workspaces (id) VALUES (%s) ON CONFLICT (id) DO UPDATE SET used_at = now()", (workspace,))
            row = await (await db.execute(
                """
                INSERT INTO threads (id, workspace_id) VALUES (%s, %s)
                ON CONFLICT (id) DO UPDATE SET used_at = now() WHERE threads.workspace_id = excluded.workspace_id
                RETURNING id
                """, (thread, workspace))).fetchone()
        return row is not None

    async def forget_if_removed(self, thread):
        """A file may be deleted while a question runs. What that question saved must go too."""
        async with self.pool.connection() as db:
            if not await (await db.execute("SELECT 1 FROM threads WHERE id = %s", (thread,))).fetchone():
                await _forget(db, [thread])

    async def clean_up(self, limit=20):
        """Delete old conversations, workspaces nobody has used for a month, and finished counters."""
        async with self.pool.connection() as db, db.transaction():
            old = await (await db.execute(
                f"DELETE FROM threads WHERE id IN (SELECT id FROM threads WHERE used_at < now() - interval "
                f"'{KEEP_THREADS}' ORDER BY used_at LIMIT %s) RETURNING id", (limit,))).fetchall()
            await _forget(db, [row["id"] for row in old])
            unused = await (await db.execute(
                f"SELECT id FROM workspaces WHERE id <> 'demo' AND used_at < now() - interval '{KEEP_WORKSPACES}' "
                "LIMIT %s FOR UPDATE SKIP LOCKED", (limit,))).fetchall()
            for row in unused:
                await self._forget_all(db, row["id"])
                await db.execute("DELETE FROM workspaces WHERE id = %s", (row["id"],))
            await db.execute("DELETE FROM usage WHERE ends_at < now()")


class SharedCounter:
    """Counts across all server instances. Falls back to `spare` when the database is unreachable."""

    def __init__(self, connections, spare):
        self.pool, self.spare, self.retry_at = connections, spare, 0

    async def count(self, key, seconds):
        if time.monotonic() < self.retry_at:
            return await self.spare.count(key, seconds)
        try:
            async with self.pool.connection(timeout=5) as db:
                row = await (await db.execute(
                    """
                    INSERT INTO usage (key, count, ends_at) VALUES (%s, 1, now() + make_interval(secs => %s))
                    ON CONFLICT (key) DO UPDATE SET
                        count = CASE WHEN usage.ends_at < now() THEN 1 ELSE usage.count + 1 END,
                        ends_at = CASE WHEN usage.ends_at < now() THEN excluded.ends_at ELSE usage.ends_at END
                    RETURNING count
                    """, (key, seconds))).fetchone()
            return row["count"]
        except psycopg.Error:
            self.retry_at = time.monotonic() + 30
            return await self.spare.count(key, seconds)
