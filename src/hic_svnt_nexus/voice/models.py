"""What is recorded about a voice turn. Never its audio, transcript or reply."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from hic_svnt_nexus.harness.policies import LanguageMode
from hic_svnt_nexus.voice.endpointing import EndReason
from hic_svnt_nexus.voice.policies import VoiceMode
from hic_svnt_nexus.voice.speech import LanguageProbabilities

# The last one is the sound for a failure, instead of a reply.
StageName = Literal["listening", "stt", "run", "tts", "playback", "tone"]

StageOutcome = Literal[
    "completed",
    "failed",
    # It worked, but its result was not accepted, such as an uncertain transcript, or it
    # was no answer, because the request is unsupported.
    "rejected",
    # By a newer request, a lost connection or the end of Nexus.
    "interrupted",
]

TurnOutcome = Literal[
    # An answer was sent completely. Only ``playback`` says whether it was played.
    "answered",
    # The reply only said that the run has failed, or that nothing can answer the request.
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
    outcome: StageOutcome = "completed"


@dataclass(frozen=True, slots=True)
class VoiceTurnRecord:
    """One request of a device, however it ended."""

    turn_id: str
    device_id: str
    started_at: datetime
    seconds: float
    outcome: TurnOutcome
    wake_word: str | None = None
    # Where and why it ended without a complete answer; a fixed code.
    failed_stage: StageName | None = None
    failure: str | None = None
    # Its own record says more.
    run_id: str | None = None
    # Which settings it used; see ``VoiceTuning``. None if it never began.
    settings_revision: int | None = None
    # Their values, because revisions are counted from 1 after every start of Nexus.
    settings: Mapping[str, object] | None = None
    # A configured one, or "other".
    language: str | None = None
    language_probability: float | None = None
    # For comparing rules later. No rule uses it, and the log does not show it.
    language_probabilities: LanguageProbabilities | None = None
    # What was needed to be accepted.
    min_language_probability: float | None = None
    # What answered, or was asked. None of both if nothing could.
    skill: str | None = None
    # How the language of the skill's answer was decided; see ``reply_language``.
    language_policy: LanguageMode | None = None
    provider: str | None = None
    model: str | None = None
    stages: tuple[StageRecord, ...] = ()
    listening_ended: EndReason | None = None
    listened_seconds: float | None = None
    # Since the beginning of the audio.
    speech_began_seconds: float | None = None
    speech_seconds: float | None = None
    # Nothing followed what may have been only the wake sound.
    only_lead_in: bool = False
    # What was sent to be recognized, with a little from before the speech.
    recording_seconds: float | None = None
    # Of all frames, those that the detector took for speech; from 0 to 1.
    speech_share: float | None = None
    # What the synthesis was asked for, whatever the language of the request.
    reply_language: str | None = None
    # The name of the reference, if the reply was sent to be synthesized, and its gain.
    reply_voice: str | None = None
    reply_gain_db: float | None = None
    # How the voice was decided. None for a reply that is no answer of a skill.
    voice_policy: VoiceMode | None = None
    reply_seconds: float | None = None
    reply_characters: int | None = None
    playback: Playback = "none"
    # The same about the words that bridge the time while a tool is used.
    notice: Playback = "none"
    # The same about the sound for a failure.
    failure_tone: Playback = "none"
    # Far more text than anybody says in this time. A hint only.
    suspiciously_short: bool = False
    # From the last audio with speech until the reply was handed to the connection.
    response_seconds: float | None = None
    # The turn ignored its cancellation, so nothing is known about its end.
    cleanup_unknown: bool = False
    type: Literal["voice_turn"] = field(default="voice_turn", init=False)


type VoiceTurnObserver = Callable[[VoiceTurnRecord], None]
