"""Scripted inference provider, and a check for the events of any provider."""

import asyncio
from collections.abc import AsyncGenerator, Sequence

from hic_svnt_nexus.harness.inference import (
    InferenceError,
    InferenceEvent,
    InferenceFinished,
    InferenceRequest,
    InferenceStarted,
)


class Pause:
    """A point in a script that signals when it is reached and waits to be released."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.open = asyncio.Event()


class ScriptedProvider:
    """Replays its script for every request, even one that breaks the contract."""

    def __init__(self, *script: InferenceEvent | InferenceError | Pause) -> None:
        self._script = script
        self.requests: list[InferenceRequest] = []
        self.active = 0

    async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
        self.requests.append(request)
        self.active += 1
        try:
            for step in self._script:
                if isinstance(step, Pause):
                    step.entered.set()
                    await step.open.wait()
                elif isinstance(step, InferenceError):
                    # A new error each time, because raising one changes it.
                    raise InferenceError(step.code)
                else:
                    yield step
        finally:
            self.active -= 1


def check_finished_stream(events: Sequence[InferenceEvent]) -> None:
    """Fail unless ``events`` is the complete output of a stream that ended normally."""
    kinds = [type(event) for event in events]
    assert kinds, "the stream must not be empty"
    assert kinds[0] is InferenceStarted, "the stream must begin with InferenceStarted"
    assert kinds.count(InferenceStarted) == 1, "InferenceStarted must occur once"
    assert kinds[-1] is InferenceFinished, "the stream must end with InferenceFinished"
    assert kinds.count(InferenceFinished) == 1, "InferenceFinished must occur once"
