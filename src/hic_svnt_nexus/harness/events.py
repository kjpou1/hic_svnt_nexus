"""Events a run reports to its consumer.

These carry the result of a run, so they are delivered directly and in order.
They are unrelated to the runtime's ``EventBus``, which may drop events.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from hic_svnt_nexus.harness.context import ConversationId, Outcome, RunId
from hic_svnt_nexus.harness.policies import LanguageMode

FailureCode = Literal[
    "routing_failed",
    "skill_failed",
    "timeout",
    "internal_error",
    "model_busy",
    "model_unavailable",
    "model_failed",
    "answer_truncated",
]


class RunFailure(Exception):
    """An expected way for a run to fail; the cause, if any, is attached."""

    def __init__(self, code: FailureCode) -> None:
        super().__init__(code)
        self.code: FailureCode = code


@dataclass(frozen=True, slots=True)
class AssistantResponse:
    """The reply to a user message."""

    text: str
    outcome: Outcome
    skill: str | None = None
    # As reported by the skill. Unknown for a model, which may not do as it was told.
    language: str | None = None
    # The same reply worded for listening, if the skill has one.
    spoken_text: str | None = None


@dataclass(frozen=True, slots=True)
class RunStarted:
    run_id: RunId
    conversation_id: ConversationId
    type: Literal["run_started"] = field(default="run_started", init=False)


@dataclass(frozen=True, slots=True)
class SkillStarted:
    run_id: RunId
    skill: str
    language_policy: LanguageMode = "automatic"
    # The language to answer in, if it is known.
    language: str | None = None
    type: Literal["skill_started"] = field(default="skill_started", init=False)


@dataclass(frozen=True, slots=True)
class SkillFinished:
    """The skill succeeded; a failing skill leads to ``RunFailed`` instead."""

    run_id: RunId
    skill: str
    seconds: float
    type: Literal["skill_finished"] = field(default="skill_finished", init=False)


@dataclass(frozen=True, slots=True)
class ModelStarted:
    """No skill was chosen, so a model was asked. Names what is configured."""

    run_id: RunId
    provider: str
    model: str
    type: Literal["model_started"] = field(default="model_started", init=False)


@dataclass(frozen=True, slots=True)
class AnswerDelta:
    """An exact piece of an answer in progress; not necessarily one token.

    Provisional: only ``RunCompleted`` holds an answer that counts.
    """

    run_id: RunId
    text: str
    type: Literal["answer_delta"] = field(default="answer_delta", init=False)


@dataclass(frozen=True, slots=True)
class ToolStarted:
    """The model asked for a tool, and it is called now. Text so far was not the answer."""

    run_id: RunId
    call_id: str
    tool: str
    # For whoever asked: what leaves Nexus now. In no record and no log.
    arguments: Mapping[str, object] = field(repr=False)
    type: Literal["tool_started"] = field(default="tool_started", init=False)


@dataclass(frozen=True, slots=True)
class ToolFinished:
    """Also without ``ToolStarted``, if the call was not executed."""

    run_id: RunId
    call_id: str
    # None if there is no such tool.
    tool: str | None
    # A ``ToolOutcome``.
    outcome: str
    seconds: float
    type: Literal["tool_finished"] = field(default="tool_finished", init=False)


@dataclass(frozen=True, slots=True)
class RunCompleted:
    """Terminal: the turn is part of the conversation, whether or not this arrives."""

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


RunEvent = (
    RunStarted
    | SkillStarted
    | SkillFinished
    | ModelStarted
    | AnswerDelta
    | ToolStarted
    | ToolFinished
    | RunCompleted
    | RunFailed
)
