"""Timing for the server log. Records steps and durations, never questions, answers or file contents."""
import asyncio
import contextlib
import faulthandler
import logging
import sys
import time

log = logging.getLogger("xlai")
log.setLevel(logging.INFO)
log.propagate = False
if not log.handlers:
    log.addHandler(logging.StreamHandler())
STUCK = 5
active = 0


async def _heartbeat():
    try:
        while True:
            faulthandler.dump_traceback_later(STUCK, file=sys.__stderr__)
            await asyncio.sleep(1)
    finally:
        faulthandler.cancel_dump_traceback_later()


@contextlib.asynccontextmanager
async def watched():
    """Time one question. If the event loop stops for STUCK seconds meanwhile, print where every thread is."""
    global active
    started, marks = time.monotonic(), []

    def mark(name):
        marks.append(f"{name} {time.monotonic() - started:.1f}")

    # Only the outermost question runs the heartbeat, because the watchdog is one per process.
    beat = asyncio.create_task(_heartbeat()) if active == 0 else None
    active += 1
    try:
        yield mark
    finally:
        active -= 1
        if beat:
            beat.cancel()
        log.info("question %.1fs: %s", time.monotonic() - started, ", ".join(marks))
