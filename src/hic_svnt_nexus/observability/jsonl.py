"""Keeps records of requests in a file, one JSON object per line.

Everything that reaches the file is checked here, because types are not enforced at
runtime: a defective provider could put any text where a name or a reason belongs.
"""

import errno
import json
import os
import re
from collections.abc import Callable, Collection
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, get_args

from hic_svnt_nexus.harness.context import LanguageSource, Origin, Outcome
from hic_svnt_nexus.harness.events import FailureCode
from hic_svnt_nexus.harness.inference import (
    CompletionReason,
    InferenceErrorCode,
    InferenceFinished,
    InferenceTimings,
    TokenUsage,
)
from hic_svnt_nexus.harness.policies import LanguageMode
from hic_svnt_nexus.harness.records import (
    CallPurpose,
    ModelCallRecord,
    PolicySource,
    PreparationOutcome,
    RefusalReason,
    RefusedRequest,
    RequestRecord,
    ResponseLanguageSource,
    RunOutcome,
    RunRecord,
    StepRecord,
    ToolCallRecord,
    ToolOutcome,
    ToolPreparationRecord,
)
from hic_svnt_nexus.harness.router import ChainStep, RouteOutcome, RouteReason
from hic_svnt_nexus.harness.tools.contract import ToolErrorCode
from hic_svnt_nexus.observability.background import (
    QUEUE_SIZE,
    STOP_TIMEOUT,
    BackgroundWriter,
)
from hic_svnt_nexus.observability.costs import Costs, describe_cost

SCHEMA_VERSION = 1
UNRECOGNIZED = "unrecognized"
"""Stands for a value that was present but is not one that Nexus knows."""

_MODEL_OUTCOMES = (
    *get_args(InferenceErrorCode),
    "completed",
    "cancelled",
    "internal_cancellation",
    "defect",
)
_TOOL_REASONS = (
    *get_args(ToolErrorCode.__value__),
    "unknown_tool",
    "limit_reached",
    "repeated",
    "cancelled",
    "defect",
)
_GENERATED_ID = re.compile(r"[0-9a-f]{32}")
_PROMPT_NAME = re.compile(r"[a-z][a-z0-9_.]{0,63}")
_FINGERPRINT = re.compile(r"[0-9a-f]{12}")
_LANGUAGE = re.compile(r"[a-z]{2,3}")
_TOOL = re.compile(r"[A-Za-z0-9_.-]{1,200}")
_CLIENT_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
# Larger integers are no counts, and not every reader of JSON can represent them.
MAX_NUMBER = 2**53


def to_json(
    record: RequestRecord, names: Collection[str], now: datetime, costs: Costs | None = None
) -> dict[str, object]:
    """Describe ``record`` with known words, numbers and generated identifiers only.

    ``names`` are those of the configured providers and models, and of routers, skills and
    their arguments. Without ``costs``, nothing is said about them.
    """
    common: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "recorded_at": now.isoformat(),
        "origin": _known(record.origin, get_args(Origin)),
    }
    if isinstance(record, RefusedRequest):
        return common | {
            "kind": "refused_request",
            "refused_at": record.refused_at.isoformat(),
            "client_id": _matching(record.client_id, _CLIENT_ID),
            "reason": _known(record.reason, get_args(RefusalReason)),
        }
    return common | {
        "kind": "run",
        "started_at": record.started_at.isoformat(),
        "run_id": _matching(record.run_id, _GENERATED_ID),
        "conversation_id": record.conversation_id
        and _matching(record.conversation_id, _GENERATED_ID),
        "client_id": _matching(record.client_id, _CLIENT_ID),
        "outcome": _known(record.outcome, get_args(RunOutcome)),
        "failure": _known(record.failure, get_args(FailureCode)),
        "response": _known(record.response, get_args(Outcome)),
        "language": _language(record),
        "measured_by_nexus": _run_measurements(record, names, costs),
        # The last one, if there are several.
        "model_call": record.model_call and _model_call(record.model_call, names, costs),
        "earlier_model_calls": [
            _model_call(call, names, costs) for call in record.earlier_model_calls
        ],
        "tool_calls": [_tool_call(call) for call in record.tool_calls],
    }


def _tool_call(call: ToolCallRecord) -> dict[str, object]:
    return {
        "call_id": _matching(call.call_id, _GENERATED_ID),
        "requested_by": call.requested_by and _matching(call.requested_by, _GENERATED_ID),
        "result_sent_to": call.result_sent_to and _matching(call.result_sent_to, _GENERATED_ID),
        # Of a tool that a person has permitted. Unrecognized if the model invented it.
        "name": _matching(call.name, _TOOL),
        "outcome": _known(call.outcome, get_args(ToolOutcome)),
        "reason": _known(call.reason, _TOOL_REASONS),
        "offset_seconds": _number(call.offset_seconds),
        "seconds": _number(call.seconds),
        "truncated": call.truncated is True,
        "configured_credits": _number(call.configured_credits),
    }


def _language(run: RunRecord) -> dict[str, object]:
    """How the language of the answer was decided. Without a skill, nothing decides it."""

    def code(value: str | None) -> str | None:
        return None if value is None else _matching(value, _LANGUAGE)

    # The client is not overruled about the message, so the router is named only without it.
    known = run.request_language is not None
    routed = "router" if run.routed_language is not None else None
    return {
        "request": code(run.request_language if known else run.routed_language),
        "request_source": _known(
            run.request_language_source if known else routed, (*get_args(LanguageSource), "router")
        ),
        "policy": _known(run.language_policy, get_args(LanguageMode)),
        "policy_source": _known(run.language_policy_source, get_args(PolicySource)),
        "response": code(run.response_language),
        "response_source": _known(run.response_language_source, get_args(ResponseLanguageSource)),
    }


def _run_measurements(
    run: RunRecord, names: Collection[str], costs: Costs | None
) -> dict[str, object]:
    return {
        "seconds": _number(run.seconds),
        "conversation_held_seconds": _number(run.conversation_held_seconds),
        "terminal_event_consumed": run.terminal_event_consumed is True,
        "route": run.route and _step(run.route) | _routing(run, names, costs),
        "skill": run.skill and {"name": _known(run.skill.name, names)} | _step(run.skill),
        "tool_preparation": run.tool_preparation and _tool_preparation(run.tool_preparation),
    }


def _tool_preparation(step: ToolPreparationRecord) -> dict[str, object]:
    return {
        "offset_seconds": _number(step.offset_seconds),
        "seconds": _number(step.seconds),
        "outcome": _known(step.outcome, get_args(PreparationOutcome)),
        "tools_offered": _number(step.tools_offered),
    }


def _routing(run: RunRecord, names: Collection[str], costs: Costs | None) -> dict[str, object]:
    return {
        "outcome": _known(run.route_outcome, get_args(RouteOutcome)),
        "attempts": [
            {
                "router": _known(attempt.router, names),
                "outcome": _known(attempt.outcome, get_args(RouteOutcome)),
                "seconds": _number(attempt.seconds),
                "then": _known(attempt.then, get_args(ChainStep)),
                # Of the router. The one of the answer is ``model_call`` of the run.
                "model_call": attempt.model_call and _model_call(attempt.model_call, names, costs),
                "offered": [
                    {
                        "name": _known(skill.name, names),
                        "arguments": [_known(name, names) for name in skill.arguments],
                    }
                    for skill in attempt.offered
                ],
                "reason": _known(attempt.reason, get_args(RouteReason)),
            }
            for attempt in run.route_attempts
        ],
        "interrupted_model_calls": [
            _model_call(call, names, costs) for call in run.interrupted_route_calls
        ],
    }


def _step(step: StepRecord) -> dict[str, object]:
    return {"offset_seconds": _number(step.offset_seconds), "seconds": _number(step.seconds)}


def _model_call(
    call: ModelCallRecord, names: Collection[str], costs: Costs | None
) -> dict[str, object]:
    cost: dict[str, object] = {} if costs is None else {"cost": describe_cost(call, costs)}
    return {
        "call_id": call.call_id and _matching(call.call_id, _GENERATED_ID),
        "purpose": _known(call.purpose, get_args(CallPurpose)),
        "outcome": _known(call.outcome, _MODEL_OUTCOMES),
        "provider": _known(call.provider, names),
        "model": _known(call.model, names),
        "prompt": call.prompt
        and {
            "name": _matching(call.prompt.name, _PROMPT_NAME),
            "fingerprint": _matching(call.prompt.fingerprint, _FINGERPRINT),
        },
        "answer_schema": call.answer_schema and _matching(call.answer_schema, _FINGERPRINT),
        "measured_by_nexus": {
            "offset_seconds": _number(call.offset_seconds),
            "seconds": _number(call.seconds),
            "first_text_seconds": _number(call.first_text_seconds),
            "delivery_seconds": _number(call.delivery_seconds),
            "delivery_before_first_text_seconds": _number(call.delivery_before_first_text_seconds),
            "text_deltas": _number(call.text_deltas),
            "history_turns": _number(call.history_turns),
            "history_turns_sent": _number(call.history_turns_sent),
            "history_characters_sent": _number(call.history_characters_sent),
        },
        "reported_by_service": call.reported and _report(call.reported, call.report_verified),
    } | cost


def _report(reported: InferenceFinished, verified: bool) -> dict[str, object]:
    usage: object = reported.usage
    timings: object = reported.timings
    counts = isinstance(usage, TokenUsage) and {
        "input_tokens": _number(usage.input_tokens),
        "cached_input_tokens": _number(usage.cached_input_tokens),
        "output_tokens": _number(usage.output_tokens),
    }
    durations = isinstance(timings, InferenceTimings) and {
        "total_seconds": _number(timings.total_seconds),
        "load_seconds": _number(timings.load_seconds),
        "prompt_seconds": _number(timings.prompt_seconds),
        "generation_seconds": _number(timings.generation_seconds),
    }
    verified = verified is True
    return {
        "verified": verified,
        "reason": _known(reported.reason, get_args(CompletionReason)),
        # Two names, so that nobody adds up unverified usage without noticing.
        "verified_usage": (counts or None) if verified else None,
        "unverified_usage": None if verified else (counts or None),
        "timings": durations or None,
    }


def _known(value: object, words: Collection[str]) -> str | None:
    if value is None:
        return None
    return value if isinstance(value, str) and value in words else UNRECOGNIZED


def _matching(value: object, pattern: re.Pattern[str]) -> str:
    return value if isinstance(value, str) and pattern.fullmatch(value) else UNRECOGNIZED


def _number(value: object) -> int | float | None:
    """Return a plausible measurement; anything else is unknown."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    # Also false for NaN.
    return value if 0 <= value <= MAX_NUMBER else None


def append_line(path: Path, line: bytes) -> None:
    """Write ``line`` completely or raise ``OSError``. Only its owner may read a new file."""
    file = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        size = os.fstat(file).st_size
        # Ends a line that a crash left incomplete.
        if size and os.pread(file, 1, size - 1) != b"\n":
            line = b"\n" + line
        written = 0
        try:
            written = os.write(file, line)
        finally:
            if 0 < written < len(line):
                os.ftruncate(file, size)
        if written < len(line):
            raise OSError("the line was not written completely")
    finally:
        os.close(file)


class LineSink(Protocol):
    """Where the lines go. It is used by one thread, and may block."""

    def append(self, line: bytes) -> None:
        """Deliver ``line`` completely or raise an exception."""
        ...


@dataclass(frozen=True, slots=True)
class BoundedFile:
    """Appends lines to a file, and replaces the oldest of several when it is full.

    Every line opens the file anew. Nothing is buffered here, so a line that could not
    be written does not appear later, and a removed file is created again. Only one
    process may write to it.
    """

    path: Path
    max_bytes: int
    # Including the one being written.
    max_files: int

    def append(self, line: bytes) -> None:
        """Write ``line`` completely or raise ``OSError``."""
        # Checked first: no rotation could make room for it.
        if len(line) > self.max_bytes:
            raise OSError(errno.EFBIG, "the line is too large for a file")
        try:
            size = self.path.stat().st_size
        except FileNotFoundError:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            size = 0
        # One more byte for ending a line that a crash left incomplete.
        if size and size + len(line) + 1 > self.max_bytes:
            self._rotate()
        append_line(self.path, line)

    def _rotate(self) -> None:
        for number in range(self.max_files - 1, 0, -1):
            source = self._numbered(number - 1)
            if source.exists():
                source.replace(self._numbered(number))

    def _numbered(self, number: int) -> Path:
        return self.path.with_name(f"{self.path.name}.{number}") if number else self.path


class JsonlWriter(BackgroundWriter[bytes]):
    """A ``RunObserver`` that stores records without making anyone wait for the disk.

    The same holds for a remote ``sink``. See ``BackgroundWriter`` about losses.
    """

    def __init__(
        self,
        sink: LineSink,
        names: Collection[str],
        *,
        costs: Costs | None = None,
        subject: str = "request records",
        queue_size: int = QUEUE_SIZE,
        stop_timeout: float = STOP_TIMEOUT,
        hold: Callable[[], AbstractContextManager[object]] = nullcontext,
    ) -> None:
        super().__init__(
            sink.append, subject, queue_size=queue_size, stop_timeout=stop_timeout, hold=hold
        )
        self._names = frozenset(names)
        self._costs = costs

    def __call__(self, record: RequestRecord) -> None:
        """Hand over ``record`` without waiting."""
        line = json.dumps(
            to_json(record, self._names, datetime.now(UTC), self._costs), allow_nan=False
        )
        self.put(line.encode() + b"\n")
