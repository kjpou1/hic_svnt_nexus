"""What an experiment reports. All times are in seconds since its start."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from hic_svnt_nexus.devices.base import LoanEnd

type Action = Literal["say_wake_word", "listen"]

type Outcome = Literal["passed", "failed", "error"]
"""``failed`` is a result: a check did not pass. After an ``error``, there is none."""

type ErrorCode = (
    LoanEnd | Literal["no_wake_word", "no_audio", "unexpected_request", "internal_error"]
)


@dataclass(frozen=True, slots=True)
class ExperimentStarted:
    experiment: str
    device_id: str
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


type StepEvent = ActionNeeded | MessageSeen | Measurement | Check
type ExperimentEvent = ExperimentStarted | StepEvent | ExperimentFinished
