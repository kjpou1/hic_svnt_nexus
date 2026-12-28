"""EXP-010, part E: who notices a deadline while an async generator is suspended?

Needs neither Nexus nor a device. The limit is 0.2 s; the reader of the events is busy
for 0.6 s, like a client that does not accept data.

    uv run --frozen python docs/learning/experiments/EXP-010/suspended_deadline.py
"""

import asyncio
import time
from collections.abc import AsyncGenerator, Callable

LIMIT = 0.2
BUSY = 0.6


class Resource:
    def __init__(self) -> None:
        self.began = time.monotonic()
        self.released: float | None = None

    def release(self) -> None:
        if self.released is None:
            self.released = time.monotonic() - self.began


async def checks_the_clock(resource: Resource) -> AsyncGenerator[str]:
    """The generator compares the time whenever it runs."""
    try:
        while time.monotonic() - resource.began < LIMIT:
            yield "event"
    finally:
        resource.release()


async def timeout_around_yield(resource: Resource) -> AsyncGenerator[str]:
    """The generator yields inside asyncio.timeout."""
    try:
        async with asyncio.timeout(LIMIT):
            while True:
                yield "event"  # The mistake that is examined.
    finally:
        resource.release()


async def owner_holds_the_clock(resource: Resource) -> AsyncGenerator[str]:
    """The owner of the resource ends the lease; the generator finds out later."""
    asyncio.get_running_loop().call_later(LIMIT, resource.release)
    while resource.released is None:
        yield "event"


async def examine(experiment: Callable[[Resource], AsyncGenerator[str]]) -> None:
    resource = Resource()
    events = experiment(resource)
    reader = "undisturbed"

    async def read() -> None:
        await anext(events)
        await asyncio.sleep(BUSY)  # The generator is suspended meanwhile.
        await anext(events, None)

    try:
        await asyncio.create_task(read())
    except asyncio.CancelledError as err:  # Nobody cancelled it on purpose.
        reader = (
            f"{type(err).__name__} in its own code after {time.monotonic() - resource.began:.1f} s"
        )
    released = f"{resource.released:.1f} s" if resource.released else "not yet"
    print(f"{experiment.__name__:22} released after {released:8} reader: {reader}")
    await events.aclose()


async def main() -> None:
    for experiment in (checks_the_clock, timeout_around_yield, owner_holds_the_clock):
        await examine(experiment)


if __name__ == "__main__":
    asyncio.run(main())
