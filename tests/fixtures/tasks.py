"""Tasks that never outlive the test that starts them."""

import asyncio
from collections.abc import AsyncGenerator, Coroutine
from contextlib import asynccontextmanager


@asynccontextmanager
async def running[T](
    work: Coroutine[object, object, T], reached: asyncio.Event
) -> AsyncGenerator[asyncio.Task[T]]:
    """Run ``work`` in a task, and provide it once it has ``reached`` a point.

    Leaving cancels the task if necessary and waits for its end, also when the point
    is not reached in time or the test fails. Unlike a ``TaskGroup``, it leaves the
    errors of ``work`` in the task, for the test to examine.
    """
    task = asyncio.create_task(work)
    try:
        async with asyncio.timeout(5):
            await reached.wait()
        yield task
    finally:
        await _end(task)


async def _end(task: asyncio.Task[object]) -> None:
    # Repeated, because one cancellation interrupts only one wait of a cleanup.
    for _ in range(10):
        if task.done():
            break
        task.cancel()
        await asyncio.wait([task], timeout=0.5)
    assert task.done(), "the task ignores its cancellation"
    if not task.cancelled():
        task.exception()  # Marks the error as seen; the test has examined it or failed.
