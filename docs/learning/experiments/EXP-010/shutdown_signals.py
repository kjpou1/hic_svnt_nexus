"""EXP-010, part B: what the end of a server process says about its cleanup.

A small Uvicorn server, not Nexus, with a background task that either ends when it is
cancelled or ignores that. Each is sent SIGTERM and SIGINT:

    uv run --frozen python docs/learning/experiments/EXP-010/shutdown_signals.py
"""

import asyncio
import signal
import subprocess
import sys
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

PORT = 8977


async def background(ignores_cancellation: bool) -> None:
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            if not ignores_cancellation:
                raise


def serve(ignores_cancellation: bool) -> None:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        task = asyncio.create_task(background(ignores_cancellation))
        yield
        task.cancel()
        await asyncio.wait([task], timeout=1)
        print(f"lifespan finished, task ended: {task.done()}", flush=True)

    uvicorn.run(FastAPI(lifespan=lifespan), port=PORT, log_level="warning")


def examine(task: str, number: signal.Signals) -> None:
    process = subprocess.Popen(
        [sys.executable, "-B", __file__, task], stdout=subprocess.PIPE, text=True
    )
    time.sleep(2.5)
    began = time.monotonic()
    process.send_signal(number)
    try:
        process.wait(6)
        end = f"ended after {time.monotonic() - began:.1f} s, status {process.returncode}"
    except subprocess.TimeoutExpired:
        end = "still alive after 6 s"
        process.kill()
    output, _ = process.communicate()
    print(f"task {task:8} {number.name:8} {end:32} {output.strip()}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        serve(sys.argv[1] == "ignores")
    else:
        for behaviour in ("ends", "ignores"):
            for number in (signal.SIGTERM, signal.SIGINT):
                examine(behaviour, number)
