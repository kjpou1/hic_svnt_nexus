"""Answering a request with a model: its input, its checks and its measurements."""

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import timedelta
from typing import get_args
from uuid import uuid4

from hic_svnt_nexus.harness.context import RunContext, RunId, Turn
from hic_svnt_nexus.harness.events import AnswerDelta, FailureCode, ModelStarted, RunFailure
from hic_svnt_nexus.harness.inference import (
    CompletionReason,
    GenerationOptions,
    InferenceError,
    InferenceErrorCode,
    InferenceEvent,
    InferenceFinished,
    InferenceProvider,
    InferenceRequest,
    InferenceStarted,
    Message,
    TextDelta,
    ToolCall,
)
from hic_svnt_nexus.harness.inspection import InspectedCall, RunInspector, inspect
from hic_svnt_nexus.harness.prompts import PromptIdentity, SkillPrompt, fingerprint
from hic_svnt_nexus.harness.records import (
    CallPurpose,
    ModelCallRecord,
    ModelOutcome,
    RunClock,
)

_FAILURES: dict[InferenceErrorCode, FailureCode] = {
    "busy": "model_busy",
    "rate_limited": "model_busy",
    "timeout": "timeout",
    "unavailable": "model_unavailable",
    "authentication_failed": "model_unavailable",
    "model_not_found": "model_unavailable",
    "invalid_request": "model_failed",
    "invalid_response": "model_failed",
    "unsupported_response": "model_failed",
    "provider_error": "model_failed",
}


@dataclass(frozen=True, slots=True)
class GenerationPolicy:
    """What every answer to a conversation has in common, and its limits."""

    system_prompt: str
    # Tokens are counted by the service. A text delta may hold several, or none may show.
    max_output_tokens: int = 1024
    # Characters, because the harness cannot count tokens.
    max_history_characters: int = 4000
    # Added to the system prompt if the client knows the language of the message.
    language_instructions: Mapping[str, str] = field(default_factory=dict[str, str])
    prompt_name: str = "conversation"
    # A fact for this run, such as the date, and its fixed wording before anything is filled in.
    fact: str = ""
    fact_wording: str = ""
    # ``None`` leaves the choice to the service.
    temperature: float | None = None
    presence_penalty: float | None = None

    @property
    def identity(self) -> PromptIdentity:
        return PromptIdentity.of(
            self.prompt_name,
            self.system_prompt,
            *self.language_instructions.values(),
            *([self.fact_wording] if self.fact_wording else []),
        )


def build_request(context: RunContext, policy: GenerationPolicy) -> InferenceRequest:
    """Combine the system prompt, earlier turns and the current message."""
    instruction = policy.language_instructions.get(context.language or "")
    prompt = f"{policy.system_prompt} {instruction}" if instruction else policy.system_prompt
    if policy.fact:
        # After everything that is the same for all runs.
        prompt = f"{prompt}\n\n{policy.fact}"
    messages = [Message("system", prompt)]
    for turn in select_history(context.history, policy.max_history_characters):
        messages += Message("user", turn.user), Message("assistant", turn.assistant)
    messages.append(Message("user", context.text))
    options = GenerationOptions(
        policy.max_output_tokens,
        temperature=policy.temperature,
        presence_penalty=policy.presence_penalty,
    )
    return InferenceRequest(tuple(messages), options)


def select_history(history: Sequence[Turn], max_characters: int) -> list[Turn]:
    """Return the latest turns that fit together, whole and oldest first.

    Unsupported turns are left out: their fixed reply says nothing about the
    conversation, and a model might imitate it. The first turn that does not fit
    ends the selection, so that no turn in the middle is missing.
    """
    selected: list[Turn] = []
    remaining = max_characters
    for turn in reversed(history):
        if turn.outcome == "unsupported":
            continue
        remaining -= len(turn.user) + len(turn.assistant)
        if remaining < 0:
            break
        selected.append(turn)
    return selected[::-1]


class ModelCall:
    """One invocation of a provider for one run. Do not reuse it."""

    def __init__(
        self,
        provider: InferenceProvider,
        request: InferenceRequest,
        run_id: RunId,
        clock: RunClock,
        purpose: CallPurpose,
        *,
        history_turns: int = 0,
        prompt: PromptIdentity | None = None,
        on_end: Callable[[ModelCallRecord], None] | None = None,
        inspector: RunInspector | None = None,
    ) -> None:
        """``history_turns`` are those of the conversation, sent or not. For the record.

        ``on_end`` gets the record of a call that has begun, however it ends, and
        ``inspector`` what was sent and answered.
        """
        self.call_id = uuid4().hex
        self._purpose: CallPurpose = purpose
        self._on_end = on_end
        self._inspector = inspector
        self._provider = provider
        self._request = request
        self._run_id = run_id
        self._clock = clock
        self._history_turns = history_turns
        self._prompt = prompt
        self._pieces: list[str] = []
        self._tool_calls: list[ToolCall] = []
        self._started: InferenceStarted | None = None
        self._finished: InferenceFinished | None = None
        self._first_text_at: float | None = None
        # Time in which the consumer held an event, such as for a slow client.
        self._delivery_seconds = 0.0
        self._delivery_before_first_text: float | None = None
        self._record: ModelCallRecord | None = None

    @property
    def record(self) -> ModelCallRecord | None:
        """The measurements; ``None`` until ``events`` has begun and ended."""
        return self._record

    @property
    def answer(self) -> str:
        """The complete text; only valid once ``events`` has ended normally.

        May be empty, or not the final answer, if there are ``tool_calls``.
        """
        return "".join(self._pieces)

    @property
    def tool_calls(self) -> tuple[ToolCall, ...]:
        """All tools that the model asked for, in order; valid like ``answer``.

        Always empty if the request offers none. Nothing is executed here, and a name or
        arguments may be wrong.
        """
        return tuple(self._tool_calls)

    async def events(self) -> AsyncGenerator[ModelStarted | AnswerDelta]:
        """Report the invocation as it proceeds.

        Ends normally only if the answer is complete and usable, and the provider has
        released its resources. Otherwise raises ``RunFailure``. Time limits are the
        provider's: a second one here could not tell a slow model from a slow client.
        """
        began = self._clock.elapsed()
        outcome: ModelOutcome = "cancelled"
        try:
            async with aclosing(self._provider.stream(self._request)) as stream:
                async for event in stream:
                    report = self._accept(event, began)
                    if report is not None:
                        held = time.monotonic()
                        try:
                            yield report
                        finally:
                            self._delivery_seconds += time.monotonic() - held
            # Types are not enforced at runtime, so the reason could be anything.
            if self._finished is None or self._finished.reason not in get_args(CompletionReason):
                raise InferenceError("invalid_response")
            outcome = "completed"
            self._check_answer()
        except RunFailure:
            raise  # Complete according to the protocol, but not usable.
        except InferenceError as err:
            outcome = err.code
            raise RunFailure(_FAILURES[err.code]) from err
        except asyncio.CancelledError as err:
            # As for skills: without a request to this task, something else was cancelled.
            task = asyncio.current_task()
            if task is None or task.cancelling():
                raise
            outcome = "internal_cancellation"
            raise RunFailure("model_failed") from err
        except Exception:
            outcome = "defect"
            raise
        finally:
            self._record = self._measure(outcome, began)
            if self._on_end is not None:
                self._on_end(self._record)
            if self._inspector is not None:
                inspect(self._inspector.add_call, self._show(self._record))

    def _accept(self, event: InferenceEvent, began: float) -> ModelStarted | AnswerDelta | None:
        """Check the position of ``event``; a provider may be defective."""
        if self._finished is None:
            match event:
                case InferenceStarted() if self._started is None:
                    self._started = event
                    return ModelStarted(self._run_id, event.provider, event.model)
                case TextDelta() if self._started is not None:
                    if self._first_text_at is None:
                        self._first_text_at = self._clock.elapsed() - began
                        self._delivery_before_first_text = self._delivery_seconds
                    self._pieces.append(event.text)
                    return AnswerDelta(self._run_id, event.text)
                case ToolCall() if self._started is not None and self._request.tools:
                    if any(call.id == event.id for call in self._tool_calls):
                        raise InferenceError("invalid_response")
                    self._tool_calls.append(event)
                    return None
                case InferenceFinished() if self._started is not None:
                    self._finished = event
                    return None
                case _:
                    pass
        raise InferenceError("invalid_response")

    def _check_answer(self) -> None:
        assert self._finished is not None
        if self._finished.reason == "length":
            # Also with complete calls: whether the model wanted more is not known.
            raise RunFailure("answer_truncated")
        if not self.answer.strip() and not self._tool_calls:
            raise RunFailure("model_failed")

    def _show(self, record: ModelCallRecord) -> InspectedCall:
        return InspectedCall(
            self._run_id,
            self._clock.started_at + timedelta(seconds=record.offset_seconds),
            record,
            self._started and self._started.submitted,
            self.answer,
        )

    def _measure(self, outcome: ModelOutcome, began: float) -> ModelCallRecord:
        # Between the system prompt and the current message, which calls and results may follow.
        messages = self._request.messages
        current = max(i for i, message in enumerate(messages) if message.role == "user")
        history = messages[1:current]
        schema = self._request.answer_schema
        return ModelCallRecord(
            offset_seconds=began,
            seconds=self._clock.elapsed() - began,
            outcome=outcome,
            provider=self._started and self._started.provider,
            model=self._started and self._started.model,
            first_text_seconds=self._first_text_at,
            delivery_seconds=self._delivery_seconds,
            delivery_before_first_text_seconds=self._delivery_before_first_text,
            text_deltas=len(self._pieces),
            history_turns=self._history_turns,
            history_turns_sent=len(history) // 2,
            history_characters_sent=sum(len(message.content) for message in history),
            reported=self._finished,
            # A report may be followed by an error, or the call cancelled before its end.
            report_verified=outcome == "completed",
            prompt=self._prompt,
            call_id=self.call_id,
            purpose=self._purpose,
            answer_schema=None if schema is None else fingerprint(json.dumps(schema)),
        )


class SkillModelAccess:
    """Lets one skill ask the model once; a ``SkillModel``. Do not reuse it.

    The skill sees neither the provider nor its configuration. The limits are enforced here,
    because a call that outlives its skill would outlive the lease of the conversation too.
    """

    def __init__(
        self,
        provider: InferenceProvider,
        run_id: RunId,
        clock: RunClock,
        inspector: RunInspector | None = None,
    ) -> None:
        """Belongs to the current task, which has to execute the skill."""
        self._provider = provider
        self._run_id = run_id
        self._clock = clock
        self._inspector = inspector
        self._task = asyncio.current_task()
        self._usable = True
        self._record: ModelCallRecord | None = None

    @property
    def record(self) -> ModelCallRecord | None:
        """The measurements; ``None`` if the model was not asked."""
        return self._record

    async def generate(self, prompt: SkillPrompt) -> str:
        if not self._usable or asyncio.current_task() is not self._task:
            raise RuntimeError("a skill may ask the model once, in its own task, until it returns")
        self._usable = False
        request = InferenceRequest(
            (Message("system", prompt.system), Message("user", prompt.user)), prompt.options
        )
        call = ModelCall(
            self._provider,
            request,
            self._run_id,
            self._clock,
            "skill",
            prompt=prompt.identity,
            inspector=self._inspector,
        )
        try:
            async with aclosing(call.events()) as events:
                async for _ in events:
                    pass
        finally:
            self._record = call.record
        return call.answer

    def close(self) -> None:
        """Refuse every later call."""
        self._usable = False
