"""Live Voice Trace: what was said and answered, for a short time and in memory only.

It is off until somebody starts it. Only here is text of a conversation shown outside of
it. It must reach no log, no record and no other service, so nothing here is written
anywhere, and no ``repr`` contains it.

A turn never waits for the trace. It leaves a few words here, and everything else is
described only when somebody asks.
"""

import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from hic_svnt_nexus.voice.models import StageName, VoiceTurnRecord

TRACE_SECONDS = 30 * 60.0
MAX_TURNS = 20
_MAX_CHARACTERS = 4000

TextName = Literal["detected_language", "transcript", "submitted", "reply"]


@dataclass(frozen=True, slots=True)
class TurnProgress:
    """What is known about a turn that has not ended."""

    # Its outcome and its failure mean nothing yet, unless ``decided``.
    record: VoiceTurnRecord
    stage: StageName | None
    decided: bool


@dataclass(frozen=True, slots=True)
class TracedTurn:
    record: VoiceTurnRecord
    running: bool
    stage: StageName | None
    decided: bool
    texts: dict[TextName, str] = field(repr=False)


@dataclass(frozen=True, slots=True)
class TraceState:
    active: bool
    expires_at: datetime | None
    # The latest one first.
    turns: tuple[TracedTurn, ...]

    def describe(self) -> dict[str, object]:
        return asdict(self)


class TurnTrace:
    """The part of one turn. After the trace was stopped, it takes nothing any more."""

    def __init__(self, progress: Callable[[], TurnProgress]) -> None:
        # Refers to the turn, and so to its recording. Forgotten as soon as it has ended.
        self._progress: Callable[[], TurnProgress] | None = progress
        self._record: VoiceTurnRecord | None = None
        self._texts: dict[TextName, str] = {}

    def note(self, name: TextName, text: str) -> None:
        if self._progress is not None:
            self._texts[name] = text[:_MAX_CHARACTERS]

    def finish(self, record: VoiceTurnRecord) -> None:
        if self._progress is not None:
            self._progress, self._record = None, record

    def clear(self) -> None:
        self._progress = self._record = None
        self._texts.clear()

    def show(self) -> TracedTurn | None:
        if self._record is not None:
            return TracedTurn(self._record, False, None, True, dict(self._texts))
        if self._progress is None:
            return None
        now = self._progress()
        return TracedTurn(now.record, True, now.stage, now.decided, dict(self._texts))


class VoiceTrace:
    """The one trace of a runtime. Use it in the event loop only."""

    def __init__(self, seconds: float = TRACE_SECONDS) -> None:
        self._seconds = seconds
        self._turns: deque[TurnTrace] = deque()
        self._expires_at: datetime | None = None
        self._end: asyncio.TimerHandle | None = None

    def start(self) -> None:
        """Begin with nothing. A trace that is active goes on as it is."""
        if self._end is None:
            self._expires_at = datetime.now(UTC) + timedelta(seconds=self._seconds)
            # Also if nobody looks at it any more.
            self._end = asyncio.get_running_loop().call_later(self._seconds, self.stop)

    def stop(self) -> None:
        """End the trace, and forget everything, also of a turn that is not over."""
        if self._end is not None:
            self._end.cancel()
        self._end = self._expires_at = None
        for turn in self._turns:
            turn.clear()
        self._turns.clear()

    def begin(self, progress: Callable[[], TurnProgress]) -> TurnTrace | None:
        """Add a turn, or return ``None`` while there is no trace."""
        if self._end is None:
            return None
        if len(self._turns) == MAX_TURNS:
            self._turns.popleft().clear()
        turn = TurnTrace(progress)
        self._turns.append(turn)
        return turn

    def state(self) -> TraceState:
        shown = (turn.show() for turn in reversed(self._turns))
        return TraceState(
            self._end is not None,
            self._expires_at,
            tuple(turn for turn in shown if turn is not None),
        )
