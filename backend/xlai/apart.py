"""Runs work that a stranger has influence on in a process of its own, such as a query that an assistant wrote.

DuckDB's memory limit does not cover every function, and the guard cannot tell a cheap query from an expensive one. So
the process gets hard limits from the operating system. It also gets none of the server's settings, so it knows no secrets.
"""
import asyncio
import json
import logging
import os
import resource
import subprocess
import sys
import tempfile
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from .guard import SqlRejected, check
from .tables import Engine, QueryFailed, Table, plain_rows

MEMORY = 768 * 1024 * 1024  # On top of what the libraries and the loaded tables take.
SECONDS = 10
AT_ONCE = 2
TOO_LARGE = "The query needs too much memory or time. Aggregate or filter more."
log = logging.getLogger("xlai")
turns = asyncio.Semaphore(AT_ONCE)


class Turns:
    """Limits how much runs at once: `most` for everybody and `each` for one workspace, so that none of them can keep all others waiting."""

    def __init__(self, most, each=1):
        self.all, self.each, self.own = asyncio.Semaphore(most), each, {}

    @asynccontextmanager
    async def one(self, workspace, seconds, busy):
        """Waits for a turn and raises `busy` if none is free in time."""
        own, users = self.own.get(workspace) or (asyncio.Semaphore(self.each), 0)
        self.own[workspace] = own, users + 1
        held = []
        try:
            try:
                async with asyncio.timeout(seconds):
                    for semaphore in (own, self.all):
                        await semaphore.acquire()
                        held.append(semaphore)
            except TimeoutError:
                raise busy from None
            yield
        finally:
            for semaphore in held:
                semaphore.release()
            own, users = self.own.pop(workspace)
            if users > 1:
                self.own[workspace] = own, users - 1


async def process(module, order, seconds):
    """Run a module of this package with an order on its input. Returns what it printed, or None if it failed. Raises TimeoutError."""
    # A folder of its own, so that nothing stays behind when the process is stopped while it loads a table.
    with tempfile.TemporaryDirectory() as folder:
        started = await asyncio.create_subprocess_exec(
            sys.executable, "-m", module, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=folder,
            env={"PYTHONPATH": os.pathsep.join([str(Path(__file__).parents[1]), *filter(None, sys.path)]), "TMPDIR": folder, "HOME": folder,
                 **{name: os.environ[name] for name in ("PATH", "LD_LIBRARY_PATH", "PYTHONHOME") if name in os.environ}})
        try:
            async with asyncio.timeout(seconds):
                said, problem = await started.communicate(order)
        finally:
            if started.returncode is None:
                started.kill()
                await started.wait()
    if started.returncode or not said:
        # The last line of a Python error may quote the query, so only its type is logged.
        log.warning("%s ended with %s: %s", module, started.returncode, problem.decode(errors="replace").strip().split("\n")[-1].split(":")[0][:80])
        return None
    return said


async def run(tables, sql, rows, characters):
    """Check and run one query. Returns the checked SQL, its columns and its rows."""
    order = json.dumps({"tables": [asdict(t) for t in tables], "sql": sql, "rows": rows, "characters": characters}).encode()
    try:
        async with turns:
            said = await process(__name__, order, SECONDS + 5)
    except TimeoutError:
        said = None
    if not said:
        raise QueryFailed(TOO_LARGE)
    found = json.loads(said)
    if "refused" in found:
        raise QueryFailed(found["refused"])
    return found


def limit(memory, seconds):
    """Limit this process from now on: memory on top of what it has, and processor time."""
    most = int(Path("/proc/self/statm").read_text().split()[0]) * os.sysconf("SC_PAGE_SIZE") + memory
    resource.setrlimit(resource.RLIMIT_AS, (most, most))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _found(order):
    check("SELECT 1", set())  # Loads the rest of the parser before memory is limited.
    with Engine([Table(**t) for t in order["tables"]]) as engine:
        limit(MEMORY, SECONDS + 3)
        sql = check(order["sql"], engine.names)
        result = engine.run(sql, limit=order["rows"], seconds=SECONDS)
    found = {"sql": sql, "columns": result.columns, "rows": plain_rows(result.rows), "truncated": result.truncated}
    if len(json.dumps(found, ensure_ascii=False)) > order["characters"]:
        raise QueryFailed("The result is too long. Ask for fewer rows or columns.")
    return found


def main():
    try:
        found = _found(json.loads(sys.stdin.buffer.read()))
    except (SqlRejected, QueryFailed) as error:
        found = {"refused": str(error)}
    except (MemoryError, RecursionError):
        found = {"refused": TOO_LARGE}
    print(json.dumps(found))


if __name__ == "__main__":
    main()
