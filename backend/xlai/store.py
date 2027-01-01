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
KEEP_ANSWERS = "7 days"  # From when it was made, so that a poor answer cannot stay for good by being popular.
KEEP_WORKSPACES = "30 days"
KEEP_CONNECTED = "180 days"  # With a connected database, because its address cannot be shown again and would have to be found once more.
MAX_FILES = 20
MAX_WORKSPACE_BYTES = 12 * 1024 * 1024
PREVIEW = 50
MAX_DEFINITIONS = 40
MAX_REPORTS = 50
MAX_KEYS = 10
MAX_CONNECTIONS = 3
KEEP_KEYS = "90 days"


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


def _rows_of(table):
    return min(table.remote["rows"], 2_000_000_000) if table.remote else len(table.rows)


class Store:
    def __init__(self, connections):
        self.pool = connections

    async def add_document(self, workspace, name, content):
        """For the demo, which is loaded again on every build. Its conversations stay."""
        await self.add_file(workspace, Upload(name, len(content), pages=read_pages(name, content)), content, forget=False)

    async def add_file(self, workspace, upload, content, forget=True):
        """Add a file, or replace the one with the same name. Everything about it changes together.

        Reports stay, because running them on next month's file is what they are for.
        """
        found = passages(upload.pages)
        async with self.pool.connection() as db, db.transaction():
            # Updating the workspace row makes parallel uploads wait for each other, so the limits below hold.
            await db.execute("INSERT INTO workspaces (id) VALUES (%s) ON CONFLICT (id) DO UPDATE SET used_at = now()", (workspace,))
            replaced = await (await db.execute("DELETE FROM sources WHERE workspace_id = %s AND name = %s RETURNING id",
                                               (workspace, upload.name))).fetchall()
            if replaced and forget:
                await self._forget_all(db, workspace)
            if await (await db.execute("SELECT 1 FROM connections WHERE workspace_id = %s AND lower(name) = lower(%s)", (workspace, upload.name))).fetchone():
                raise WorkspaceFull(f"A database is already called {upload.name}. Rename the file.")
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
            taken = await (await db.execute("SELECT name FROM tables WHERE workspace_id = %s UNION SELECT name FROM connected_tables WHERE workspace_id = %s",
                                             (workspace, workspace))).fetchall()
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
        """Delete a file, what was read from it, and the conversations and reports that may quote it."""
        async with self.pool.connection() as db, db.transaction():
            gone = await (await db.execute("DELETE FROM sources WHERE workspace_id = %s AND id = %s RETURNING name",
                                           (workspace, id))).fetchone()
            if gone:
                await db.execute("DELETE FROM reports WHERE workspace_id = %s AND %s = ANY(files)", (workspace, gone["name"]))
                await self._forget_all(db, workspace)
        return gone is not None

    async def remove_workspace(self, workspace):
        async with self.pool.connection() as db, db.transaction():
            await self._forget_all(db, workspace)
            await db.execute("DELETE FROM workspaces WHERE id = %s", (workspace,))

    async def _forget_all(self, db, workspace):
        rows = await (await db.execute("DELETE FROM threads WHERE workspace_id = %s RETURNING id", (workspace,))).fetchall()
        await _forget(db, [row["id"] for row in rows])
        await db.execute("DELETE FROM answers WHERE workspace_id = %s", (workspace,))

    async def documents(self, workspace):
        async with self.pool.connection() as db:
            return await (await db.execute(
                "SELECT id::text, name, pages FROM sources WHERE workspace_id = %s AND cardinality(pages) > 0 ORDER BY name",
                (workspace,))).fetchall()

    async def table_list(self, workspace):
        async with self.pool.connection() as db:
            return await (await db.execute(
                "SELECT t.name, label, headers, types, row_count, preview, s.id::text AS source FROM tables t JOIN sources s ON s.id = t.source_id "
                "WHERE t.workspace_id = %s ORDER BY s.name, t.id",
                (workspace,))).fetchall()

    async def tables(self, workspace, sources=None):
        """All rows of all tables, or of those that come from the given files, ready for the engine."""
        async with self.pool.connection() as db:
            found = await (await db.execute(
                "SELECT t.name, label, headers, types, csv, s.name AS file FROM tables t JOIN sources s ON s.id = t.source_id "
                "WHERE t.workspace_id = %s AND (%s::text[] IS NULL OR s.id::text = ANY(%s)) ORDER BY t.id", (workspace, sources, sources))).fetchall()
        # The label of a sheet is "file, sheet". A workbook with one sheet is labelled like any other file.
        return [Table(t["name"], t["label"], t["headers"], t["types"], list(csv.reader(io.StringIO(t["csv"], newline=""))),
                      t["file"], t["label"][len(t["file"]) + 2:]) for t in found]

    async def definitions(self, workspace):
        async with self.pool.connection() as db:
            return await (await db.execute("SELECT id::text, term, meaning FROM definitions WHERE workspace_id = %s ORDER BY lower(term)",
                                           (workspace,))).fetchall()

    async def define(self, workspace, term, meaning):
        """Add a definition, or change the one for the same term."""
        await self._insert(workspace, "definitions", MAX_DEFINITIONS, "lower(term) <> lower(%s)", (term,),
                           "INSERT INTO definitions (workspace_id, term, meaning) VALUES (%s, %s, %s) "
                           "ON CONFLICT (workspace_id, lower(term)) DO UPDATE SET term = excluded.term, meaning = excluded.meaning",
                           (workspace, term, meaning))

    async def remove_definition(self, workspace, id):
        return await self._remove(workspace, "definitions", id)

    async def reports(self, workspace):
        async with self.pool.connection() as db:
            return await (await db.execute("SELECT id::text, title, question, files, ran_at FROM reports WHERE workspace_id = %s "
                                           "ORDER BY created_at DESC", (workspace,))).fetchall()

    async def save_report(self, workspace, title, recipe):
        await self._insert(workspace, "reports", MAX_REPORTS, "true", (),
                           "INSERT INTO reports (workspace_id, title, question, sql, searches, definitions, files, ran_at) "
                           "VALUES (%s, %s, %s, %s, %s, %s, %s, now())",
                           (workspace, title, recipe["question"], recipe["sql"], recipe["searches"], Jsonb(recipe["definitions"]),
                            recipe["files"]))

    async def use_report(self, workspace, id):
        async with self.pool.connection() as db:
            return await (await db.execute("UPDATE reports SET ran_at = now() WHERE workspace_id = %s AND id = %s "
                                           "RETURNING question, sql, searches, definitions, files", (workspace, id))).fetchone()

    async def remove_report(self, workspace, id):
        return await self._remove(workspace, "reports", id)

    async def _insert(self, workspace, table, most, counted, values, sql, row):
        async with self.pool.connection() as db, db.transaction():
            # Updating the workspace row makes parallel requests wait, so the limit holds.
            await db.execute("INSERT INTO workspaces (id) VALUES (%s) ON CONFLICT (id) DO UPDATE SET used_at = now()", (workspace,))
            held = await (await db.execute(f"SELECT count(*) AS n FROM {table} WHERE workspace_id = %s AND {counted}",
                                           (workspace, *values))).fetchone()
            if held["n"] >= most:
                raise WorkspaceFull(f"A workspace holds {most} {table.removeprefix('api_')}. Remove one first.")
            return await (await db.execute(sql, row)).fetchone() if "RETURNING" in sql else await db.execute(sql, row)

    async def _remove(self, workspace, table, id):
        async with self.pool.connection() as db:
            return (await db.execute(f"DELETE FROM {table} WHERE workspace_id = %s AND id = %s", (workspace, id))).rowcount > 0

    async def search(self, workspace, queries, limit=10, names=None):
        """Full-text search, in all documents or in those with the given names. Any word may match; results from several queries are merged by rank."""
        scores, rows = {}, {}
        async with self.pool.connection() as db:
            for query in queries:
                found = await (await db.execute(
                    """
                    WITH q AS (SELECT replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery AS words)
                    SELECT p.id, p.source_name AS name, p.page, p.text
                    FROM passages p JOIN sources s ON s.id = p.source_id, q
                    WHERE s.workspace_id = %s AND p.search @@ q.words AND (%s::text[] IS NULL OR s.name = ANY(%s))
                    ORDER BY ts_rank_cd(p.search, q.words) DESC, p.id LIMIT %s
                    """, (query[:300], workspace, names, names, limit))).fetchall()
                for rank, row in enumerate(found):
                    rows[row["id"]] = row
                    scores[row["id"]] = scores.get(row["id"], 0) + 1 / (60 + rank)
        best = sorted(scores, key=lambda key: (-scores[key], key))[:limit]
        return [{k: rows[key][k] for k in ("name", "page", "text")} for key in best]

    async def connections(self, workspace):
        """Connected databases with their tables, for showing. Never with the address."""
        async with self.pool.connection() as db:
            found = await (await db.execute("SELECT id::text, name, host, verified, can_write, created_at FROM connections WHERE workspace_id = %s ORDER BY lower(name)",
                                            (workspace,))).fetchall()
            tables = await (await db.execute("SELECT id::text, connection_id::text AS connection, name, schema_name AS schema, table_name AS table, headers, types, "
                                             "row_count, preview, read_at FROM connected_tables WHERE workspace_id = %s ORDER BY schema_name <> 'public', schema_name, table_name",
                                             (workspace,))).fetchall()
        return [{**c, "tables": [t for t in tables if t["connection"] == c["id"]]} for c in found]

    async def connection(self, workspace, id):
        async with self.pool.connection() as db:
            return await (await db.execute("SELECT id::text, name, secret, verified FROM connections WHERE workspace_id = %s AND id = %s",
                                           (workspace, id))).fetchone()

    async def table_source(self, workspace, name):
        """The file that a table came from, or None."""
        async with self.pool.connection() as db:
            found = await (await db.execute("SELECT source_id::text AS id FROM tables WHERE workspace_id = %s AND name = %s", (workspace, name))).fetchone()
        return found and found["id"]

    async def connected_table(self, workspace, name):
        """Where a connected table is, with the encrypted address of its database."""
        async with self.pool.connection() as db:
            return await (await db.execute(
                "SELECT c.secret, c.verified, t.schema_name AS schema, t.table_name AS table, t.headers, t.types FROM connected_tables t "
                "JOIN connections c ON c.id = t.connection_id WHERE t.workspace_id = %s AND t.name = %s", (workspace, name))).fetchone()

    async def used(self, workspace):
        """Looking at tables counts as using the workspace, so that it is not deleted."""
        async with self.pool.connection() as db:
            await db.execute("UPDATE workspaces SET used_at = now() WHERE id = %s AND used_at < now() - interval '1 hour'", (workspace,))

    async def to_read(self, workspace):
        """What is needed to read every connected table: per database its encrypted address and its tables."""
        async with self.pool.connection() as db:
            return await (await db.execute(
                "SELECT c.name, c.secret, c.verified, jsonb_agg(jsonb_build_object('id', t.id, 'schema', t.schema_name, 'table', t.table_name, 'name', t.name, 'rows', t.row_count) "
                "ORDER BY t.name) AS tables FROM connections c JOIN connected_tables t ON t.connection_id = c.id WHERE c.workspace_id = %s "
                "GROUP BY c.id ORDER BY lower(c.name)", (workspace,))).fetchall()

    async def add_connection(self, workspace, name, host, secret, verified, can_write, user, tables):
        """`tables` holds pairs of (schema, table name) and the Table that was read."""
        async with self.pool.connection() as db, db.transaction():
            await db.execute("INSERT INTO workspaces (id) VALUES (%s) ON CONFLICT (id) DO UPDATE SET used_at = now()", (workspace,))
            held = await (await db.execute("SELECT count(*) AS n, bool_or(lower(name) = lower(%s)) AS taken FROM connections WHERE workspace_id = %s",
                                           (name, workspace))).fetchone()
            if held["taken"] or await (await db.execute("SELECT 1 FROM sources WHERE workspace_id = %s AND lower(name) = lower(%s)", (workspace, name))).fetchone():
                raise WorkspaceFull(f"{name} is already used in this workspace. Choose another name.")
            if held["n"] >= MAX_CONNECTIONS:
                raise WorkspaceFull(f"A workspace holds {MAX_CONNECTIONS} databases. Remove one first.")
            row = await (await db.execute("INSERT INTO connections (workspace_id, name, host, secret, verified, can_write, made_by) "
                                          "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id::text",
                                          (workspace, name, host, secret, verified, can_write, user))).fetchone()
            await self._put_tables(db, workspace, row["id"], tables)
        return row["id"]

    async def change_tables(self, workspace, id, tables):
        """Replace the chosen tables. Conversations may quote those that left, so they go. Reports stay, as for a replaced file."""
        async with self.pool.connection() as db, db.transaction():
            await db.execute("UPDATE workspaces SET used_at = now() WHERE id = %s", (workspace,))
            if not await (await db.execute("SELECT 1 FROM connections WHERE workspace_id = %s AND id = %s", (workspace, id))).fetchone():
                return False
            await db.execute("DELETE FROM connected_tables WHERE workspace_id = %s AND connection_id = %s", (workspace, id))
            await self._put_tables(db, workspace, id, tables)
            await self._forget_all(db, workspace)
        return True

    async def refresh_tables(self, workspace, id, tables):
        """Note what the chosen tables hold now. Nothing was left out, so conversations and the choice of sources stay. False if the connection is gone."""
        async with self.pool.connection() as db, db.transaction():
            await db.execute("UPDATE workspaces SET used_at = now() WHERE id = %s", (workspace,))
            if not await (await db.execute("SELECT 1 FROM connections WHERE workspace_id = %s AND id = %s", (workspace, id))).fetchone():
                return False
            for place, t in tables:
                await db.execute("UPDATE connected_tables SET headers = %s, types = %s, row_count = %s, preview = %s, read_at = now() "
                                 "WHERE workspace_id = %s AND connection_id = %s AND schema_name = %s AND table_name = %s",
                                 (t.headers, t.types, _rows_of(t), Jsonb(t.rows[:PREVIEW]), workspace, id, *place))
        return True

    async def _put_tables(self, db, workspace, id, tables):
        taken = await (await db.execute("SELECT name FROM tables WHERE workspace_id = %s UNION SELECT name FROM connected_tables WHERE workspace_id = %s",
                                        (workspace, workspace))).fetchall()
        named = unique_names([table for _, table in tables], {t["name"] for t in taken})
        async with db.cursor() as cursor:
            await cursor.executemany(
                "INSERT INTO connected_tables (connection_id, workspace_id, name, schema_name, table_name, headers, types, row_count, preview) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [(id, workspace, t.name, *place, t.headers, t.types, _rows_of(t), Jsonb(t.rows[:PREVIEW])) for (place, _), t in zip(tables, named)])

    async def remove_connection(self, workspace, id):
        """Forget a database: its address, the previews, and the conversations and reports that may quote it."""
        async with self.pool.connection() as db, db.transaction():
            await db.execute("UPDATE workspaces SET used_at = now() WHERE id = %s", (workspace,))
            gone = await (await db.execute("DELETE FROM connections WHERE workspace_id = %s AND id = %s RETURNING name", (workspace, id))).fetchone()
            if gone:
                await db.execute("DELETE FROM reports WHERE workspace_id = %s AND %s = ANY(files)", (workspace, gone["name"]))
                await self._forget_all(db, workspace)
        return gone is not None

    async def keys(self, workspace):
        async with self.pool.connection() as db:
            return await (await db.execute("SELECT id::text, name, made_by, created_at, expires_at, used_at FROM api_keys "
                                           "WHERE workspace_id = %s AND expires_at > now() ORDER BY created_at DESC", (workspace,))).fetchall()

    async def add_key(self, workspace, name, hash, user):
        made = await self._insert(workspace, "api_keys", MAX_KEYS, "expires_at > now()", (),
                           f"INSERT INTO api_keys (workspace_id, name, hash, made_by, expires_at) VALUES (%s, %s, %s, %s, now() + interval '{KEEP_KEYS}') RETURNING id::text",
                           (workspace, name, hash, user))
        return made["id"]

    async def remove_key(self, workspace, id):
        return await self._remove(workspace, "api_keys", id)

    async def use_key(self, hash):
        """The key and its workspace, or None. This is the only place where a key chooses a workspace."""
        async with self.pool.connection() as db, db.transaction():
            # The workspace is locked before the key, as when a workspace is deleted. The other way round, both could wait forever.
            await db.execute("UPDATE workspaces SET used_at = now() WHERE id = "
                             "(SELECT workspace_id FROM api_keys WHERE hash = %s AND expires_at > now())", (hash,))
            return await (await db.execute("UPDATE api_keys SET used_at = now() WHERE hash = %s AND expires_at > now() "
                                           "RETURNING id::text, workspace_id AS workspace", (hash,))).fetchone()

    async def add_run(self, workspace, run):
        async with self.pool.connection() as db:
            await db.execute(
                "INSERT INTO runs (id, workspace_id, status, mode, saved, warned, seconds, first_word, input_tokens, output_tokens, refused, spans, calls) "
                "VALUES (%(id)s, %(workspace)s, %(status)s, %(mode)s, %(saved)s, %(warned)s, %(seconds)s, %(first_word)s, %(input)s, %(output)s, "
                "%(refused)s, %(spans)s, %(calls)s)",
                {**run, "workspace": workspace, "spans": Jsonb(run["spans"]), "calls": Jsonb(run["calls"])})

    async def run_stats(self, workspace, days=7):
        """How recent questions went. Times cover answers made by the model, not saved ones."""
        async with self.pool.connection() as db:
            total = await (await db.execute(
                """
                SELECT count(*) AS questions, count(*) FILTER (WHERE saved) AS saved, count(*) FILTER (WHERE warned) AS warned,
                    count(*) FILTER (WHERE status = 'answered' AND mode = 'model') AS answered,
                    count(*) FILTER (WHERE status IN ('error', 'failed') OR mode IN ('rows', 'exact')) AS without_model,
                    coalesce(sum(refused), 0) AS refused, coalesce(sum(jsonb_array_length(calls)), 0) AS calls,
                    percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) FILTER (WHERE made) AS half,
                    percentile_cont(0.95) WITHIN GROUP (ORDER BY seconds) FILTER (WHERE made) AS most,
                    percentile_cont(0.5) WITHIN GROUP (ORDER BY first_word) FILTER (WHERE made) AS first_word,
                    avg((SELECT sum((call->>'cost')::float8) FROM jsonb_array_elements(calls) call)) FILTER (WHERE made) AS cost,
                    avg(input_tokens) FILTER (WHERE made) AS input, avg(output_tokens) FILTER (WHERE made) AS output,
                    count(*) FILTER (WHERE made) AS made
                FROM (SELECT *, status = 'answered' AND mode = 'model' AND NOT saved AS made FROM runs
                      WHERE workspace_id = %s AND at > now() - make_interval(days => %s)) r
                """, (workspace, days))).fetchone()
            steps = await (await db.execute(
                """
                SELECT span->>'id' AS id, percentile_cont(0.5) WITHIN GROUP (ORDER BY (span->>'seconds')::real) AS seconds, count(*) AS times
                FROM runs, jsonb_array_elements(spans) span
                WHERE workspace_id = %s AND at > now() - make_interval(days => %s) AND NOT saved AND status = 'answered' AND mode = 'model'
                GROUP BY 1
                """, (workspace, days))).fetchall()
        numbers = {k: round(float(v), 6 if k == "cost" else 2) if k in ("half", "most", "first_word", "input", "output", "cost") and v is not None else v for k, v in total.items()}
        return {"days": days, **numbers, "steps": {s["id"]: {"seconds": round(s["seconds"], 3), "times": s["times"]} for s in steps}}

    async def saved_answer(self, workspace, key):
        async with self.pool.connection() as db:
            return await (await db.execute("SELECT events, trace, made_at FROM answers WHERE workspace_id = %s AND key = %s "
                                           f"AND made_at > now() - interval '{KEEP_ANSWERS}'", (workspace, key))).fetchone()

    async def save_answer(self, workspace, key, events, trace, thread):
        """Only while its conversation is there. Deleting a file removes that, and an answer that was just being written must not stay behind."""
        async with self.pool.connection() as db:
            await db.execute("INSERT INTO answers (workspace_id, key, events, trace) SELECT %s, %s, %s, %s WHERE EXISTS (SELECT 1 FROM threads WHERE id = %s FOR SHARE) "
                             "ON CONFLICT (workspace_id, key) DO UPDATE SET events = excluded.events, trace = excluded.trace, made_at = now()",
                             (workspace, key, Jsonb(events), Jsonb(trace), thread))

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
        """Delete old conversations, saved answers and run records, workspaces nobody has used for a month, and finished counters."""
        async with self.pool.connection() as db, db.transaction():
            old = await (await db.execute(
                f"DELETE FROM threads WHERE id IN (SELECT id FROM threads WHERE used_at < now() - interval "
                f"'{KEEP_THREADS}' ORDER BY used_at LIMIT %s) RETURNING id", (limit,))).fetchall()
            await _forget(db, [row["id"] for row in old])
            unused = await (await db.execute(
                f"SELECT id FROM workspaces w WHERE id <> 'demo' AND used_at < now() - interval '{KEEP_WORKSPACES}' "
                f"AND (used_at < now() - interval '{KEEP_CONNECTED}' OR NOT EXISTS (SELECT 1 FROM connections WHERE workspace_id = w.id)) "
                "LIMIT %s FOR UPDATE SKIP LOCKED", (limit,))).fetchall()
            for row in unused:
                await self._forget_all(db, row["id"])
                await db.execute("DELETE FROM workspaces WHERE id = %s", (row["id"],))
            await db.execute("DELETE FROM usage WHERE ends_at < now()")
            await db.execute(f"DELETE FROM answers WHERE made_at < now() - interval '{KEEP_ANSWERS}'")
            await db.execute("DELETE FROM api_keys WHERE expires_at < now()")
            await db.execute(f"DELETE FROM runs WHERE at < now() - interval '{KEEP_WORKSPACES}'")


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
