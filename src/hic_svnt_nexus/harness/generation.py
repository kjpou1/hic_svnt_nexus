"""Answering a request with a model: its input, its checks and its measurements."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass

from hic_svnt_nexus.harness.context import RunContext, Turn
from hic_svnt_nexus.harness.events import AnswerDelta, FailureCode, ModelStarted, RunFailure
from hic_svnt_nexus.harness.inference import (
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
)

_LOGGER = logging.getLogger(__name__)

DEFAULT_SYSTEM_PROMPT = (
    "You are Nexus, a personal assistant. Answer concisely, in the language of the user. "
    "Say so when you do not know something. You have no tools and no access to the "
    "internet, to devices or to live information such as the current time."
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
    """What every model call has in common, and its limits."""

    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    # Tokens are counted by the service. A text delta may hold several, or none may show.
    max_output_tokens: int = 1024
    # Characters, because the harness cannot count tokens.
    max_history_characters: int = 4000


def build_request(context: RunContext, policy: GenerationPolicy) -> InferenceRequest:
    """Combine the system prompt, earlier turns and the current message."""
    messages = [Message("system", policy.system_prompt)]
    for turn in select_history(context.history, policy.max_history_characters):
        messages += Message("user", turn.user), Message("assistant", turn.assistant)
    messages.append(Message("user", context.text))
    return InferenceRequest(tuple(messages), GenerationOptions(policy.max_output_tokens))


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
        self, provider: InferenceProvider, context: RunContext, policy: GenerationPolicy
    ) -> None:
        self._provider = provider
        self._run_id = context.run_id
        self._request = build_request(context, policy)
        self._pieces: list[str] = []
        self._started: InferenceStarted | None = None
        self._finished: InferenceFinished | None = None
        self._first_text_at: float | None = None
        # Time in which the consumer held an event, such as for a slow client.
        self._delivery_seconds = 0.0

    @property
    def answer(self) -> str:
        """The complete answer; only valid once ``events`` has ended normally."""
        return "".join(self._pieces)

    async def events(self) -> AsyncGenerator[ModelStarted | AnswerDelta]:
        """Report the invocation as it proceeds.

        Ends normally only if the answer is complete and usable, and the provider has
        released its resources. Otherwise raises ``RunFailure``. Time limits are the
        provider's: a second one here could not tell a slow model from a slow client.
        """
        began = time.monotonic()
        result = "cancelled"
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
            if self._finished is None:
                raise InferenceError("invalid_response")
            result = self._finished.reason
            self._check_answer()
        except RunFailure:
            raise  # Complete according to the protocol, but not usable.
        except InferenceError as err:
            result = err.code
            raise RunFailure(_FAILURES[err.code]) from err
        except asyncio.CancelledError as err:
            # As for skills: without a request to this task, something else was cancelled.
            task = asyncio.current_task()
            if task is None or task.cancelling():
                raise
            result = "internal_cancellation"
            raise RunFailure("model_failed") from err
        except Exception:
            result = "defect"
            raise
        finally:
            self._log(result, began)

    def _accept(self, event: InferenceEvent, began: float) -> ModelStarted | AnswerDelta | None:
        """Check the position of ``event``; a provider may be defective."""
        if self._finished is None:
            match event:
                case InferenceStarted() if self._started is None:
                    self._started = event
                    return ModelStarted(self._run_id, event.provider, event.model)
                case TextDelta() if self._started is not None:
                    if self._first_text_at is None:
                        self._first_text_at = time.monotonic() - began
                    self._pieces.append(event.text)
                    return AnswerDelta(self._run_id, event.text)
                case InferenceFinished() if self._started is not None:
                    self._finished = event
                    return None
                case _:
                    pass
        raise InferenceError("invalid_response")

    def _check_answer(self) -> None:
        assert self._finished is not None
        if self._finished.reason == "length":
            raise RunFailure("answer_truncated")
        # Types are not enforced at runtime, so the reason could be anything.
        if self._finished.reason != "stop" or not self.answer.strip():
            raise RunFailure("model_failed")

    def _log(self, result: str, began: float) -> None:
        """Record measurements, but never any text of the conversation."""
        elapsed = time.monotonic() - began
        measurements: dict[str, object] = {
            "provider": self._started and self._started.provider,
            "model": self._started and self._started.model,
            "result": result,
            # Measured here.
            "first_text_s": self._first_text_at,
            "elapsed_s": elapsed,
            "delivery_s": self._delivery_seconds,
            "text_deltas": len(self._pieces),
        }
        if self._finished is not None:
            usage, timings = self._finished.usage, self._finished.timings
            # Reported by the service.
            measurements |= {
                "input_tokens": usage.input_tokens,
                "cached_input_tokens": usage.cached_input_tokens,
                "output_tokens": usage.output_tokens,
                "service_total_s": timings.total_seconds,
                "service_load_s": timings.load_seconds,
                "service_prompt_s": timings.prompt_seconds,
                "service_generation_s": timings.generation_seconds,
            }
        _LOGGER.info(
            "Model call of run %s: %s",
            self._run_id,
            " ".join(f"{name}={_describe(value)}" for name, value in measurements.items()),
        )


def _describe(value: object) -> str:
    if value is None:
        return "unknown"
    return f"{value:.3f}" if isinstance(value, float) else str(value)
