"""What was said in a voice turn, for the few places that may have it.

A ``VoiceTurnRecord`` has no field for text, so whoever gets only records can neither store
nor send any. Text goes to a ``ContentSink`` and nowhere else. ``core/runtime.py`` decides
which ones there are.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from hic_svnt_nexus.voice.models import StageName, VoiceTurnRecord

MAX_TEXT_CHARACTERS = 4000

TextName = Literal["detected_language", "transcript", "submitted", "reply"]


@dataclass(frozen=True, slots=True)
class TurnProgress:
    """What is known about a turn that has not ended."""

    # Its outcome and its failure mean nothing yet, unless ``decided``.
    record: VoiceTurnRecord
    stage: StageName | None
    decided: bool


class TurnContent(Protocol):
    """One turn in one sink. Neither method waits for anything."""

    def note(self, name: TextName, text: str) -> None: ...

    def finish(self, record: VoiceTurnRecord) -> None:
        """Take the complete record. Called once, whatever happened."""
        ...


class ContentSink(Protocol):
    def begin(self, progress: Callable[[], TurnProgress]) -> TurnContent | None:
        """Take part in a new turn, or return ``None`` if this sink is off.

        Whoever keeps ``progress`` keeps the recording of the turn too, so forget it when
        the turn has ended.
        """
        ...
