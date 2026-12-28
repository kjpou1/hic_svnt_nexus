"""Moving the event loop's clock, and bodies that are slow to close.

The tests of the Ollama adapter have their own copies, and were left as they were when
its exchange became shared code.
"""

import asyncio

import pytest
from fixtures.ollama import Body, Step


class Clock:
    """Moves the time of the running event loop forward."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        loop = asyncio.get_running_loop()
        real, self._offset = loop.time, 0.0
        monkeypatch.setattr(loop, "time", lambda: real() + self._offset)

    def advance(self, seconds: float) -> None:
        self._offset += seconds


class SlowClose(Body):
    """A body that takes until ``may_close`` to close."""

    def __init__(self, *steps: Step) -> None:
        super().__init__(*steps)
        self.closing = asyncio.Event()
        self.may_close = asyncio.Event()

    async def aclose(self) -> None:
        self.closing.set()
        try:
            await self.may_close.wait()
        finally:
            await super().aclose()


async def rounds(count: int = 30) -> None:
    """Let the event loop run everything that is due."""
    for _ in range(count):
        await asyncio.sleep(0)
