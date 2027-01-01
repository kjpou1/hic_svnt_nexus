"""What an experiment reports. All times are in seconds since its start."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from hic_svnt_nexus.devices.base import LoanEnd
from hic_svnt_nexus.harness.tools.contract import ToolErrorCode
from hic_svnt_nexus.voice.speech import LanguageProbabilities, SpeechErrorCode

type Action = Literal["say_wake_word", "listen"]

type Outcome = Literal["passed", "failed", "error"]
"""``failed`` is a result: a check did not pass. After an ``error``, there is none."""

type ErrorCode = (
    LoanEnd
    | SpeechErrorCode
    | ToolErrorCode
    | Literal["no_wake_word", "no_audio", "unexpected_request", "sample_missing", "internal_error"]
)


@dataclass(frozen=True, slots=True)
class ExperimentStarted:
    experiment: str
    # None if the experiment needs no device.
    device_id: str | None
    device_version: str | None
    nexus_version: str
    settings: Mapping[str, object]
    started_at: str
    type: Literal["experiment_started"] = "experiment_started"


@dataclass(frozen=True, slots=True)
class ActionNeeded:
    """Something that only a person near the device can do."""

    action: Action
    offset_seconds: float
    type: Literal["action_needed"] = "action_needed"


@dataclass(frozen=True, slots=True)
class MessageSeen:
    """A message between Nexus and the device, or consecutive pieces of audio."""

    direction: Literal["sent", "received"]
    message: str
    offset_seconds: float
    count: int
    audio_bytes: int
    type: Literal["device_message"] = "device_message"


@dataclass(frozen=True, slots=True)
class TranscriptSeen:
    """What a service understood.

    The words of a fixed sample are no secret. With ``live``, they are those of a person:
    only the open page of the Lab may show them, and nothing may store them.
    """

    text: str = field(repr=False)
    # The words that were spoken. None if there were none, or if nobody knows them.
    expected: str | None = field(repr=False)
    language: str
    live: bool = False
    # How sure the service was; ``None`` if it does not say.
    language_probability: float | None = None
    language_probabilities: LanguageProbabilities | None = None
    type: Literal["transcript"] = "transcript"


@dataclass(frozen=True, slots=True)
class ToolAnswered:
    """What a tool has answered, written by a stranger.

    Only the open page of the Lab may show it. Nexus stores it only as a fixture, and a person may
    save the result of the page.
    """

    text: str = field(repr=False)
    structured: Mapping[str, object] | None = field(repr=False)
    # Kinds of content that are only in ``raw``.
    omitted: tuple[str, ...]
    truncated: bool
    raw: Mapping[str, object] | None = field(repr=False)
    type: Literal["tool_answered"] = "tool_answered"


@dataclass(frozen=True, slots=True)
class ArgumentsRefused:
    """Each argument that breaks a rule, with the name of the rule. Nothing was sent."""

    problems: tuple[tuple[str, str], ...] = field(repr=False)
    type: Literal["arguments_refused"] = "arguments_refused"


@dataclass(frozen=True, slots=True)
class CallKept:
    """Nexus still has this call in memory, and a person may save it as a file."""

    call: str
    type: Literal["call_kept"] = "call_kept"


@dataclass(frozen=True, slots=True)
class Measurement:
    name: str
    value: float
    unit: str
    type: Literal["measurement"] = "measurement"


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    passed: bool
    observed: str
    type: Literal["check"] = "check"


@dataclass(frozen=True, slots=True)
class ExperimentFinished:
    """Always the last event. Without it, the result is unknown."""

    outcome: Outcome
    error: ErrorCode | None
    offset_seconds: float
    type: Literal["experiment_finished"] = "experiment_finished"


type StepEvent = (
    ActionNeeded
    | MessageSeen
    | TranscriptSeen
    | ToolAnswered
    | ArgumentsRefused
    | CallKept
    | Measurement
    | Check
)
type ExperimentEvent = ExperimentStarted | StepEvent | ExperimentFinished
