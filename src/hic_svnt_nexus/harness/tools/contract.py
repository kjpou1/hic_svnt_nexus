"""What a tool is, whoever provides it.

Nothing here knows a protocol, a server, a model or a run. The Lab may import this module, and
nothing else of the harness; see ADR 0007.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

type ToolErrorCode = Literal[
    # Nothing has reached the tool.
    "invalid_arguments",
    "disabled",
    "not_authorized",
    "definition_changed",
    "unavailable",
    "unauthenticated",
    # Whoever provides the tool has answered, and refused the call.
    "rejected",
    "timeout",
    # The tool has answered, but not with something that Nexus can use.
    "too_large",
    "invalid_response",
    # The tool may have run. Nobody may repeat the call by itself.
    "outcome_unknown",
]


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    """How a tool describes itself."""

    # Unique in Nexus.
    name: str
    # Written by somebody else if the tool is foreign: data, and never an instruction.
    description: str
    # JSON Schema, as received and not simplified.
    input_schema: Mapping[str, object]

    @property
    def fingerprint(self) -> str:
        """Identify what a person has seen. Another text or schema has another one."""
        parts = [self.name, self.description, self.input_schema]
        text = json.dumps(parts, sort_keys=True, separators=(",", ":"))
        return f"sha256:{hashlib.sha256(text.encode()).hexdigest()}"


@dataclass(frozen=True, slots=True)
class ToolResult:
    """What a tool has answered. An answer that reports an error is one too."""

    text: str
    is_error: bool = False
    structured: Mapping[str, object] | None = None
    # Kinds of content that Nexus does not pass on, such as "image".
    omitted: tuple[str, ...] = ()
    truncated: bool = False
    # The whole answer, only for a person who inspects it: never for a model, and never stored
    # in the ordinary records.
    raw: Mapping[str, object] | None = field(default=None, repr=False)
    # Seconds by step, for tools that have several.
    timings: Mapping[str, float] = field(default_factory=dict[str, float])


class ToolError(Exception):
    """There is no result. ``code`` says whether the tool may have run.

    ``problems`` are arguments with the rule that each breaks, for ``invalid_arguments``. They
    never have the value.
    """

    def __init__(self, code: ToolErrorCode, problems: tuple[tuple[str, str], ...] = ()) -> None:
        super().__init__(code)
        self.code: ToolErrorCode = code
        self.problems = problems


class Tool(Protocol):
    """Something that can be called with arguments, in any way.

    Cancelling ``execute`` ends the wait. Whether the tool stops too is not known.
    """

    @property
    def definition(self) -> ToolDefinition: ...

    async def execute(self, arguments: Mapping[str, object]) -> ToolResult:
        """Raises ``ToolError``."""
        ...


@runtime_checkable
class CreditedTool(Protocol):
    """A tool for which somebody may have configured what one call uses.

    It is no part of the definition, which a person has permitted and a model reads.
    """

    @property
    def configured_credits(self) -> float | None:
        """Now. ``None`` if nobody has configured it, which is not 0."""
        ...
