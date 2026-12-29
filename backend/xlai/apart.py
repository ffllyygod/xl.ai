"""Runs a query that a stranger wrote in a process of its own.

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


async def run(tables, sql, rows, characters):
    """Check and run one query. Returns the checked SQL, its columns and its rows."""
    order = json.dumps({"tables": [asdict(t) for t in tables], "sql": sql, "rows": rows, "characters": characters}).encode()
    async with turns:
        # A folder of its own, so that nothing stays behind when the process is stopped while it loads a table.
        with tempfile.TemporaryDirectory() as folder:
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", __name__, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=folder,
                env={"PYTHONPATH": os.pathsep.join([str(Path(__file__).parents[1]), *filter(None, sys.path)]), "TMPDIR": folder,
                     **{name: os.environ[name] for name in ("PATH", "LD_LIBRARY_PATH", "PYTHONHOME") if name in os.environ}})
            try:
                async with asyncio.timeout(SECONDS + 5):
                    said, problem = await process.communicate(order)
            except TimeoutError:
                raise QueryFailed(TOO_LARGE) from None
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
    if process.returncode or not said:
        # The last line of a Python error may quote the query, so only its type is logged.
        log.warning("query process ended with %s: %s", process.returncode, problem.decode(errors="replace").strip().split("\n")[-1].split(":")[0][:80])
        raise QueryFailed(TOO_LARGE)
    found = json.loads(said)
    if "refused" in found:
        raise QueryFailed(found["refused"])
    return found


def _limit():
    page = os.sysconf("SC_PAGE_SIZE")
    most = int(Path("/proc/self/statm").read_text().split()[0]) * page + MEMORY
    resource.setrlimit(resource.RLIMIT_AS, (most, most))
    resource.setrlimit(resource.RLIMIT_CPU, (SECONDS + 3, SECONDS + 3))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _found(order):
    check("SELECT 1", set())  # Loads the rest of the parser before memory is limited.
    with Engine([Table(**t) for t in order["tables"]]) as engine:
        _limit()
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
