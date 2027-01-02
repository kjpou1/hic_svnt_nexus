"""Requests, conversations and the context of a run."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NewType, Protocol

from hic_svnt_nexus.harness.prompts import SkillModel

if TYPE_CHECKING:
    # Records name runs, so they import this module.
    from hic_svnt_nexus.harness.inspection import RunInspector
    from hic_svnt_nexus.harness.records import ModelCallRecord

ClientId = NewType("ClientId", str)
ConversationId = NewType("ConversationId", str)
RunId = NewType("RunId", str)
UserId = NewType("UserId", str)

Outcome = Literal["answered", "unsupported"]

LOCAL_USER = UserId("local")
"""The only user until authentication exists."""


class RequestError(Exception):
    """A request was refused before a run started."""


class InvalidRequestError(RequestError):
    """The message is empty or too long."""


class ConversationNotFoundError(RequestError):
    """The conversation does not exist or is no longer retained."""


class ConversationBusyError(RequestError):
    """Another run owns the conversation."""


LanguageSource = Literal["client", "speech_recognition"]
Origin = Literal["production", "experiment", "evaluation"]
"""What a request was made for. Only recorded; it changes nothing."""


@dataclass(frozen=True, slots=True)
class RunRequest:
    """A user message, as submitted by any client."""

    conversation_id: ConversationId
    client_id: ClientId
    text: str
    user_id: UserId = LOCAL_USER
    # The language of the message, such as "it", if the client knows it.
    language: str | None = None
    # How the client knows it. Only recorded; it changes nothing.
    language_source: LanguageSource = "client"
    origin: Origin = "production"


@dataclass(frozen=True, slots=True)
class Turn:
    """A completed exchange."""

    user: str
    assistant: str
    outcome: Outcome = "answered"


@dataclass(frozen=True, slots=True)
class RunContext:
    """Everything one run knows; never shared between runs."""

    run_id: RunId
    conversation_id: ConversationId
    client_id: ClientId
    user_id: UserId
    text: str
    history: tuple[Turn, ...]
    """Turns completed before this run, oldest first."""
    language: str | None = None
    """The language of the message, if the client knows it."""
    response_language: str | None = None
    """The language that a skill has to answer in. Resolved once, just before the skill is
    executed, and ``None`` until then or if nothing decides it."""
    model: SkillModel | None = None
    """For the skill that is executed, and nobody else. ``None`` without inference."""
    note_model_call: "Callable[[ModelCallRecord], None] | None" = None
    """For routers. ``ModelCall`` tells it about its end, so that a call is also known if the
    router never returns. A skill does not get it."""
    inspector: "RunInspector | None" = None
    """For routers, while somebody wants to see what models are sent. A skill does not get it,
    because its access to the model has it."""


class ConversationLease(Protocol):
    """Exclusive ownership of a conversation by one run."""

    @property
    def history(self) -> tuple[Turn, ...]: ...

    def commit(self, turn: Turn) -> None:
        """Append a completed turn; requires that the lease is still held."""
        ...

    def release(self) -> None:
        """Give up ownership; does nothing when already released."""
        ...


class ConversationStore(Protocol):
    """Grants access to conversations."""

    def claim(self, conversation_id: ConversationId) -> ConversationLease:
        """Take ownership without waiting.

        Raises ``ConversationNotFoundError`` or ``ConversationBusyError``.
        """
        ...
