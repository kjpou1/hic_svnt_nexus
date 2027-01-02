"""What is recorded about each request, for whoever wants to observe it.

No record holds text of the conversation. Durations are in seconds and measured by
Nexus, except for what is under ``ModelCallRecord.reported``.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Self
from uuid import uuid4

from hic_svnt_nexus.harness.context import (
    ClientId,
    ConversationId,
    LanguageSource,
    Origin,
    Outcome,
    RunId,
)
from hic_svnt_nexus.harness.events import FailureCode
from hic_svnt_nexus.harness.inference import InferenceErrorCode, InferenceFinished, TokenUsage
from hic_svnt_nexus.harness.policies import LanguageMode
from hic_svnt_nexus.harness.prompts import PromptIdentity
from hic_svnt_nexus.harness.router import RouteAttempt, RouteOutcome
from hic_svnt_nexus.harness.tools.contract import ToolErrorCode

RunOutcome = Literal["completed", "failed", "cancelled"]
ModelOutcome = (
    InferenceErrorCode | Literal["completed", "cancelled", "internal_cancellation", "defect"]
)
BEFORE_ASKING = frozenset({"busy", "invalid_request", "cancelled", "timeout"})
"""How a model call can have ended although the service was never asked."""
CallPurpose = Literal["routing", "conversation", "skill"]
ToolOutcome = Literal[
    "completed",
    # The tool answered with an error.
    "reported_error",
    # It has not run, and ``reason`` says why.
    "not_executed",
    # It was contacted, and gave no usable answer.
    "failed",
    # It may have run, such as after a cancellation.
    "unknown",
]
ToolReason = (
    ToolErrorCode | Literal["unknown_tool", "limit_reached", "repeated", "cancelled", "defect"]
)
_BEFORE_CONTACT: frozenset[ToolErrorCode] = frozenset(
    {
        "invalid_arguments",
        "disabled",
        "not_authorized",
        "definition_changed",
        "unavailable",
        "unauthenticated",
        "timeout",
    }
)


def describe_tool_error(code: ToolErrorCode) -> ToolOutcome:
    """What a ``ToolError`` says about whether the tool was executed."""
    if code in _BEFORE_CONTACT:
        return "not_executed"
    return "unknown" if code == "outcome_unknown" else "failed"


PreparationOutcome = Literal["completed", "timeout", "failed", "cancelled"]
RefusalReason = Literal["invalid_request", "conversation_not_found", "conversation_busy"]


@dataclass(frozen=True, slots=True)
class StepRecord:
    """Routing, or the execution of one skill."""

    name: str
    # Since the run began.
    offset_seconds: float
    seconds: float


@dataclass(frozen=True, slots=True)
class ToolPreparationRecord:
    """Finding out which tools a run may use, before the model is asked.

    A run whose preparation timed out or failed goes on without tools.
    """

    # Since the run began.
    offset_seconds: float
    seconds: float
    # "completed" says that there was an answer. It does not say that every source of tools was
    # reached: one that was not may only have led to fewer tools.
    outcome: PreparationOutcome
    # None unless completed.
    tools_offered: int | None = None


@dataclass(frozen=True, slots=True)
class RunClock:
    """The time base of one run: a single wall-clock time, and monotonic offsets from it."""

    started_at: datetime
    began: float

    @classmethod
    def start(cls) -> Self:
        return cls(datetime.now(UTC), time.monotonic())

    def elapsed(self) -> float:
        return time.monotonic() - self.began

    def step(self, name: str, offset: float) -> StepRecord:
        """Record a step that began at ``offset`` and ends now."""
        return StepRecord(name, offset, self.elapsed() - offset)


@dataclass(frozen=True, slots=True)
class ModelCallRecord:
    """One invocation of a provider, however it ended."""

    offset_seconds: float
    seconds: float
    # About the stream only: a completed one may still hold a truncated or empty answer.
    outcome: ModelOutcome
    # As configured; None if the provider refused before it began.
    provider: str | None
    model: str | None
    # Until text arrived in Nexus, not in a browser. Includes delivery before that text.
    first_text_seconds: float | None
    # Time in which the consumer held an event, such as for a slow client.
    delivery_seconds: float
    delivery_before_first_text_seconds: float | None
    # Pieces of text, which are not tokens.
    text_deltas: int
    history_turns: int
    history_turns_sent: int
    history_characters_sent: int
    # Claimed by the service; None if its terminal record never arrived.
    reported: InferenceFinished | None
    # Whether the stream that carried the report also ended as the protocol requires.
    # It says nothing about whether the service counted correctly.
    report_verified: bool
    # Unknown in calls from before prompts had names.
    prompt: PromptIdentity | None = None
    # Names this call everywhere. It and the next two are unknown in earlier records.
    call_id: str | None = None
    purpose: CallPurpose | None = None
    # Fingerprint of the JSON schema that the answer had to follow; None without one.
    answer_schema: str | None = None

    @property
    def is_never_sent(self) -> bool:
        """Whether this proves that the service was not asked, so that nothing was used.

        The provider is named just before that. Other outcomes may also come from a defective
        provider, and prove nothing. Readers of stored records decide by the same rule.
        """
        is_unnamed = self.provider is None and self.model is None and self.reported is None
        return is_unnamed and self.outcome in BEFORE_ASKING

    @property
    def verified_usage(self) -> TokenUsage | None:
        """The usage to count: never the one reported by a stream that proved invalid."""
        if self.reported is None or not self.report_verified:
            return None
        return self.reported.usage


@dataclass(frozen=True, slots=True)
class ToolCallRecord:
    """A model asked for a tool, or a person in the Lab. Neither arguments nor results are here."""

    # Made by Nexus. The one of the service could be any text.
    call_id: str
    # The model call that asked for it. None for a person. ``result_sent_to`` is the one that was first given its
    # result, and None if no later call got as far as asking the service.
    requested_by: str | None
    # None if the model invented it.
    name: str | None
    outcome: ToolOutcome
    reason: ToolReason | None = None
    # None if it did not begin.
    offset_seconds: float | None = None
    seconds: float | None = None
    # Whether the model got only the beginning of the result.
    truncated: bool = False
    result_sent_to: str | None = None
    # As configured when the call began, and never reported by the service. None if nobody has
    # configured it, and if the tool was not executed.
    configured_credits: float | None = None


PolicySource = Literal["settings", "default"]
ResponseLanguageSource = Literal["policy", "router", "request", "skill"]
"""What decided: the policy of the skill, the language of the message according to the router
or to the client, or the skill itself."""


@dataclass(frozen=True, slots=True)
class RunRecord:
    """One run, from the claim of its conversation until all of its resources are released.

    Also one tool call of the Lab, which has no conversation and no answer.
    """

    run_id: RunId
    conversation_id: ConversationId | None
    client_id: ClientId
    started_at: datetime
    seconds: float
    conversation_held_seconds: float | None
    # "completed" means that the turn is part of the conversation.
    outcome: RunOutcome
    failure: FailureCode | None
    response: Outcome | None
    # The consumer asked for more after the terminal event. It proves neither that the
    # event was sent nor that a client received it: a server may discard it silently.
    terminal_event_consumed: bool
    route: StepRecord | None
    skill: StepRecord | None
    # Of the answer, or of the skill if there is one. It then lies within ``skill``. The last
    # one if the model used tools.
    model_call: ModelCallRecord | None
    # Of the message, if the client knows it.
    request_language: str | None = None
    # How the language of the answer was decided, and which it is. Only for skills. A skill
    # may have a reason of its own for another one, and then the record names that.
    language_policy: LanguageMode | None = None
    response_language: str | None = None
    # What led to them, as it was at that moment.
    request_language_source: LanguageSource | None = None
    # Of the message, as the router decided. One that asks a model names none if the client
    # knows the language, whatever the model has said.
    routed_language: str | None = None
    language_policy_source: PolicySource | None = None
    # None if nobody named a language, and the skill has not run.
    response_language_source: ResponseLanguageSource | None = None
    # As the router decided, whatever was done then: a request may be answered by the model
    # although its outcome is "uncertain". Unknown if routing did not end normally.
    route_outcome: RouteOutcome | None = None
    route_attempts: tuple[RouteAttempt, ...] = ()
    # What routers asked models if routing never returned, such as after a cancellation.
    # Otherwise empty, because the attempts have their calls.
    interrupted_route_calls: tuple[ModelCallRecord, ...] = ()
    # Those before ``model_call``, and what they asked for. Both in their order.
    earlier_model_calls: tuple[ModelCallRecord, ...] = ()
    tool_calls: tuple[ToolCallRecord, ...] = ()
    # None if nobody had to find out, such as for a skill.
    tool_preparation: ToolPreparationRecord | None = None
    origin: Origin = "production"


def describe_experiment(
    name: str,
    started_at: datetime,
    seconds: float,
    outcome: ToolOutcome,
    reason: ToolReason | None,
    configured_credits: float | None,
) -> RunRecord:
    """A run of nothing but one tool call. Nobody asked a model, and nobody was answered."""
    ended: RunOutcome = "failed"
    if outcome in ("completed", "reported_error"):
        ended = "completed"
    elif reason == "cancelled":
        ended = "cancelled"
    call = ToolCallRecord(
        uuid4().hex,
        None,
        name,
        outcome,
        reason,
        0.0,
        seconds,
        configured_credits=None if outcome == "not_executed" else configured_credits,
    )
    return RunRecord(
        run_id=RunId(uuid4().hex),
        conversation_id=None,
        client_id=ClientId("lab"),
        started_at=started_at,
        seconds=seconds,
        conversation_held_seconds=None,
        outcome=ended,
        failure=None,
        response=None,
        terminal_event_consumed=False,
        route=None,
        skill=None,
        model_call=None,
        tool_calls=(call,),
        origin="experiment",
    )


@dataclass(frozen=True, slots=True)
class RefusedRequest:
    """A request that did not become a run.

    The conversation is not named, because an unknown name may be any text.
    """

    client_id: ClientId
    refused_at: datetime
    reason: RefusalReason
    origin: Origin = "production"


RequestRecord = RunRecord | RefusedRequest
RunObserver = Callable[[RequestRecord], None]
"""Called once for each request, when it has ended. It runs in the event loop, so it
must not block. Its errors are logged and do not affect the request."""
