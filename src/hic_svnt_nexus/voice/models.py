"""What is recorded about a voice turn. Never its audio, transcript or reply."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from hic_svnt_nexus.voice.endpointing import EndReason

StageName = Literal["listening", "stt", "run", "tts", "playback"]

TurnOutcome = Literal[
    "answered",
    # The reply said that the run has failed.
    "failure_spoken",
    "no_speech",
    # No words, a language that is not configured, or probably no speech at all.
    "not_understood",
    "failed",
    # Refused, because it is uncertain whether earlier work has ended.
    "blocked",
    "superseded",
    # The session closed the request: the connection was lost, or the microphone went silent.
    "disconnected",
    "stopped",
]

Playback = Literal["none", "played", "cut", "unconfirmed"]
"""What is known about the reply. None of these says that anybody heard it."""


@dataclass(frozen=True, slots=True)
class StageRecord:
    name: StageName
    # Since the turn began.
    offset_seconds: float
    seconds: float


@dataclass(frozen=True, slots=True)
class VoiceTurnRecord:
    """One request of a device, however it ended."""

    turn_id: str
    device_id: str
    started_at: datetime
    seconds: float
    outcome: TurnOutcome
    # Where and why it failed; a fixed code.
    failed_stage: StageName | None = None
    failure: str | None = None
    # Its own record says more.
    run_id: str | None = None
    # Which settings it used; see ``VoiceTuning``. None if it never began.
    settings_revision: int | None = None
    # A configured one, or "other".
    language: str | None = None
    language_probability: float | None = None
    stages: tuple[StageRecord, ...] = ()
    listening_ended: EndReason | None = None
    speech_seconds: float | None = None
    reply_seconds: float | None = None
    reply_characters: int | None = None
    playback: Playback = "none"
    # Far more text than anybody says in this time. A hint only.
    suspiciously_short: bool = False
    # From the last audio with speech until the reply was handed to the connection.
    response_seconds: float | None = None
    # The turn ignored its cancellation, so nothing is known about its end.
    cleanup_unknown: bool = False
    type: Literal["voice_turn"] = field(default="voice_turn", init=False)


type VoiceTurnObserver = Callable[[VoiceTurnRecord], None]
