"""Scripted inference provider, and a check for the events of any provider."""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from typing import get_args

from hic_svnt_nexus.harness.inference import (
    CompletionReason,
    InferenceError,
    InferenceEvent,
    InferenceFinished,
    InferenceRequest,
    InferenceStarted,
    TextDelta,
    ToolCall,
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
        # Generators that have started and not ended, including one suspended at its
        # last event. This does not model when an adapter releases its admission slot.
        self.active = 0

    def _next_script(self) -> Sequence[InferenceEvent | InferenceError | Pause]:
        return self._script

    async def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
        self.requests.append(request)
        self.active += 1
        try:
            for step in self._next_script():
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


class RoundsProvider(ScriptedProvider):
    """Replays another script for each request. One request too many fails."""

    def __init__(self, *rounds: Sequence[InferenceEvent | InferenceError | Pause]) -> None:
        super().__init__()
        self.rounds = list(rounds)

    def _next_script(self) -> Sequence[InferenceEvent | InferenceError | Pause]:
        return self.rounds.pop(0)


def check_finished_stream(events: Sequence[object]) -> None:
    """Fail unless ``events`` is the complete output of a stream that ended normally.

    Accepts any objects, because a defective provider may yield them. A stream
    that passes is well-formed, which does not make its answer usable.
    """
    assert events, "the stream must not be empty"
    first, *between, last = events[0], *events[1:-1], events[-1]
    assert isinstance(first, InferenceStarted), "the stream must begin with InferenceStarted"
    assert isinstance(last, InferenceFinished), "the stream must end with InferenceFinished"
    assert all(isinstance(event, TextDelta | ToolCall) for event in between), (
        "only TextDelta and ToolCall may occur between the start and the finish"
    )
    assert last.reason in get_args(CompletionReason), "the completion reason must be supported"
