"""One contact with an MCP server: what it may do, and how it ended. Knows no library."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import SecretStr

from hic_svnt_nexus.core.config import McpServerConfig

type Step = Literal["connect", "list", "call"]
type ContactErrorCode = Literal[
    "disabled",
    "unavailable",
    "redirected",
    "unauthenticated",
    "rejected",
    "timeout",
    "too_large",
    "invalid_response",
    "definition_changed",
    "outcome_unknown",
]


@dataclass(frozen=True, slots=True)
class ServerAccess:
    """The permission to contact a server now, as the configuration gives it."""

    name: str
    config: McpServerConfig
    key: SecretStr | None


type GetAccess = Callable[[str], Awaitable[ServerAccess]]


class AccessDeniedError(Exception):
    """The server must not be contacted. Nothing was sent. ``code`` is a fixed word."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ContactError(Exception):
    """A contact failed. The message has only fixed words, and nothing from the server."""

    def __init__(self, code: ContactErrorCode, step: Step, elsewhere: str | None = None) -> None:
        super().__init__(f"{code} ({step})")
        self.code: ContactErrorCode = code
        self.step: Step = step
        # The origin to which the server wanted to send the request. Nothing went there.
        self.elsewhere = elsewhere


@dataclass(slots=True)
class Gate:
    """Decides, right before each request, whether it may leave. Once closed, it stays closed.

    It also notes what the network layer has seen, because errors of a library do not say it.
    """

    is_closed: bool = False
    # Asked right before a call of a tool. ``None``: a person calls it, and needs no permission.
    may_call: Callable[[], bool] | None = None
    call_refused: bool = False
    # Whether a call of a tool was handed to the network, and whether its answer has begun.
    call_sent: bool = False
    call_status: int | None = None
    # Of the last message that was sent.
    status: int | None = None
    problem: Literal["redirected", "too_large", "encoded"] | None = None
    elsewhere: str | None = None

    def close(self) -> None:
        self.is_closed = True


@dataclass(frozen=True, slots=True)
class RemoteTool:
    """A tool as its server lists it, before anything was checked."""

    name: str
    description: str
    input_schema: dict[str, object]
    # What the server says about it, such as that it only reads. Not to be trusted.
    claims: dict[str, bool] = field(default_factory=dict[str, bool])
