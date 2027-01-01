"""Contract for model inference, independent of services and transports."""

import math
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass, field
from typing import Literal, Protocol, get_args

from hic_svnt_nexus.harness.tools.contract import ToolDefinition

MessageRole = Literal["system", "user", "assistant", "tool"]
CompletionReason = Literal["stop", "length"]
InferenceErrorCode = Literal[
    "busy",
    "invalid_request",
    "unavailable",
    "timeout",
    "authentication_failed",
    "rate_limited",
    "model_not_found",
    "invalid_response",
    "unsupported_response",
    "provider_error",
]


class InferenceError(Exception):
    """An invocation failed. Holds only a known code, never text from the service.

    Raise it after leaving the handler of the original error. Raised inside, even
    with ``from None``, it would keep a reference to that error and its content.
    """

    def __init__(self, code: InferenceErrorCode) -> None:
        if code not in get_args(InferenceErrorCode):
            # The rejected value is not shown: it may be text from a service.
            raise ValueError("unknown inference error code")
        super().__init__(code)
        self.code: InferenceErrorCode = code


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A model asks for a tool, with everything needed. Nothing has been executed.

    The model wrote name and arguments: the tool may not exist, and the arguments may not fit.
    """

    # Connects the call with its result. From the service, or made by the provider if the
    # service has none. Unique among the calls of one answer.
    id: str
    name: str
    arguments: Mapping[str, object]

    def __post_init__(self) -> None:
        if not self.id or not self.name:
            raise ValueError("a tool call needs an id and a name")


@dataclass(frozen=True, slots=True)
class Message:
    """``content`` of the role ``tool`` is what the model may read of one result."""

    role: MessageRole
    content: str
    # Of the assistant, in the order in which it asked. There may be text too.
    tool_calls: tuple[ToolCall, ...] = ()
    # The call that a message of the role ``tool`` answers.
    tool_call_id: str | None = None

    def __post_init__(self) -> None:
        if self.tool_calls and self.role != "assistant":
            raise ValueError("only a message of the assistant may have tool calls")
        if bool(self.tool_call_id) != (self.role == "tool"):
            raise ValueError("a message has a tool call id if, and only if, it is a result")


@dataclass(frozen=True, slots=True)
class GenerationOptions:
    """Limits and preferences; ``None`` leaves the choice to the service."""

    max_output_tokens: int
    temperature: float | None = None
    seed: int | None = None
    # Makes words that have occurred less likely. Some models have a high value of their own.
    presence_penalty: float | None = None

    def __post_init__(self) -> None:
        # A service may read other values, such as -1, as "no limit".
        if not _is_integer(self.max_output_tokens) or self.max_output_tokens < 1:
            raise ValueError("max_output_tokens must be a positive integer")
        if self.temperature is not None and not _is_measurement(self.temperature):
            raise ValueError("temperature must be a finite number and not negative")
        if self.seed is not None and not _is_integer(self.seed):
            raise ValueError("seed must be an integer")
        if self.presence_penalty is not None and not _is_measurement(self.presence_penalty):
            raise ValueError("presence_penalty must be a finite number and not negative")


@dataclass(frozen=True, slots=True)
class InferenceRequest:
    """Prepared model input. The provider already knows its model."""

    messages: tuple[Message, ...]
    options: GenerationOptions
    # A JSON schema that the answer has to follow. It guides the model and proves nothing:
    # an answer may end too early, so check it. A provider that cannot do this must refuse
    # with ``invalid_request``.
    answer_schema: Mapping[str, object] | None = None
    # What the model may ask for. A provider that cannot do this must refuse with
    # ``invalid_request``, here and for messages with calls or results.
    tools: tuple[ToolDefinition, ...] = ()

    def __post_init__(self) -> None:
        if not self.messages or self.messages[-1].role not in ("user", "tool"):
            raise ValueError("the last message must come from the user, or be a result")
        if any(message.role == "system" for message in self.messages[1:]):
            raise ValueError("only the first message may be a system message")
        if len({tool.name for tool in self.tools}) < len(self.tools):
            raise ValueError("the names of the tools must be unique")
        _check_results(self.messages)


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Counts reported by the service; ``None`` means unknown."""

    # Includes cached input.
    input_tokens: int | None = None
    # May include tokens that are not visible in the answer.
    output_tokens: int | None = None
    cached_input_tokens: int | None = None

    def __post_init__(self) -> None:
        for count in (self.input_tokens, self.output_tokens, self.cached_input_tokens):
            if count is not None and (not _is_integer(count) or count < 0):
                raise ValueError("token counts must be integers and not negative")
        if (
            self.input_tokens is not None
            and self.cached_input_tokens is not None
            and self.cached_input_tokens > self.input_tokens
        ):
            raise ValueError("cached input tokens must not exceed the input tokens")


@dataclass(frozen=True, slots=True)
class InferenceTimings:
    """Durations reported by the service, not measured by Nexus; ``None`` means unknown."""

    total_seconds: float | None = None
    load_seconds: float | None = None
    prompt_seconds: float | None = None
    generation_seconds: float | None = None

    def __post_init__(self) -> None:
        for seconds in (
            self.total_seconds,
            self.load_seconds,
            self.prompt_seconds,
            self.generation_seconds,
        ):
            if seconds is not None and not _is_measurement(seconds):
                raise ValueError("durations must be finite numbers and not negative")


@dataclass(frozen=True, slots=True)
class InferenceStarted:
    """Admitted locally; the service has not been contacted yet.

    Names the configured provider and model, not what a service actually used.
    """

    provider: str
    model: str
    # The body that is about to be sent, exactly as it is, and nothing else: no address and no
    # headers. It holds text of the conversation. None if the provider has no such body.
    submitted: bytes | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class TextDelta:
    """An exact, nonempty piece of the visible answer; not necessarily one token.

    Whitespace is part of the answer, even when it is the whole piece.
    """

    text: str

    def __post_init__(self) -> None:
        if not self.text:
            raise ValueError("a text delta must not be empty")


@dataclass(frozen=True, slots=True)
class InferenceFinished:
    """Generation ended as the protocol requires.

    This does not make the answer usable: it may be truncated or have no text.
    """

    reason: CompletionReason
    usage: TokenUsage = TokenUsage()
    timings: InferenceTimings = InferenceTimings()


InferenceEvent = InferenceStarted | TextDelta | ToolCall | InferenceFinished


class InferenceProvider(Protocol):
    """A connection to a service, bound to one model.

    Its model and connection settings do not change. Invocations may run
    concurrently and share its client and admission limit, but no execution state.
    """

    def stream(self, request: InferenceRequest) -> AsyncGenerator[InferenceEvent]:
        """Run one invocation in the task that consumes the events.

        Nothing happens before iteration begins. A normal stream is one
        ``InferenceStarted``, any number of ``TextDelta`` and ``ToolCall`` in any order,
        and one ``InferenceFinished``, which follows only after the service's protocol was
        checked and the invocation's resources were released.

        Every call that the model asked for is reported, complete and once, and none if the
        request offers no tools. The reason of the end does not say whether there was one.

        Known failures raise ``InferenceError``. Raised before ``InferenceStarted``,
        it means that the service was not contacted. ``CancelledError`` always
        propagates, and errors during cleanup must not replace it. Implementations
        must not hold a timeout or task group across a ``yield``.

        Consumers close the generator, for example with ``contextlib.aclosing``, and
        read it to its end: an ``InferenceFinished`` that is not last, or is missing,
        is a failure.
        """
        ...


def _check_results(messages: tuple[Message, ...]) -> None:
    """Fail unless each call is answered directly after it, once, and in the same order.

    So nobody can drop a call silently: one that is not executed needs a result that says so.
    """
    expected: list[str] = []
    for message in messages:
        if message.role == "tool":
            if not expected or message.tool_call_id != expected.pop(0):
                raise ValueError("a result message must follow its call, in the order of the calls")
            continue
        if expected:
            break
        expected = [call.id for call in message.tool_calls]
        if len(set(expected)) < len(expected):
            raise ValueError("the ids of the calls in one message must be unique")
    if expected:
        raise ValueError("a message with tool calls needs a result for each of them")


def _is_integer(value: object) -> bool:
    # bool is a subclass of int.
    return isinstance(value, int) and not isinstance(value, bool)


def _is_measurement(value: object) -> bool:
    """Whether ``value`` is a finite number and not negative."""
    # The comparison is also false for NaN.
    return isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value < math.inf
