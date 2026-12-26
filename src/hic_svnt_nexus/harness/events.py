"""Events a run reports to its consumer.

These carry the result of a run, so they are delivered directly and in order.
They are unrelated to the runtime's ``EventBus``, which may drop events.
"""

from dataclasses import dataclass, field
from typing import Literal

from hic_svnt_nexus.harness.context import ConversationId, RunId

Outcome = Literal["answered", "unsupported"]
FailureCode = Literal["skill_failed", "timeout", "internal_error"]


@dataclass(frozen=True, slots=True)
class AssistantResponse:
    """The reply to a user message."""

    text: str
    outcome: Outcome
    skill: str | None = None


@dataclass(frozen=True, slots=True)
class RunStarted:
    run_id: RunId
    conversation_id: ConversationId
    type: Literal["run_started"] = field(default="run_started", init=False)


@dataclass(frozen=True, slots=True)
class SkillStarted:
    run_id: RunId
    skill: str
    type: Literal["skill_started"] = field(default="skill_started", init=False)


@dataclass(frozen=True, slots=True)
class SkillFinished:
    """The skill succeeded; a failing skill leads to ``RunFailed`` instead."""

    run_id: RunId
    skill: str
    seconds: float
    type: Literal["skill_finished"] = field(default="skill_finished", init=False)


@dataclass(frozen=True, slots=True)
class RunCompleted:
    """Terminal: the turn is part of the conversation."""

    run_id: RunId
    response: AssistantResponse
    type: Literal["run_completed"] = field(default="run_completed", init=False)


@dataclass(frozen=True, slots=True)
class RunFailed:
    """Terminal: the conversation is unchanged. The message is safe to display."""

    run_id: RunId
    code: FailureCode
    message: str
    type: Literal["run_failed"] = field(default="run_failed", init=False)


RunEvent = RunStarted | SkillStarted | SkillFinished | RunCompleted | RunFailed
