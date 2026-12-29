"""Skill execution contract, independent of how a skill is chosen."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from hic_svnt_nexus.harness.context import RunContext


@dataclass(frozen=True, slots=True)
class SkillCall:
    """A decision to execute one skill.

    Arguments should be plain data: the engine copies them for every run.
    """

    skill: str
    arguments: Mapping[str, object] = field(default_factory=dict[str, object])


@dataclass(frozen=True, slots=True)
class SkillResult:
    """What a skill produced."""

    # The written response. It is what the conversation remembers.
    text: str
    # The language of the response, such as "it", if the skill knows it. It applies to both
    # wordings, and need not be the language of the question.
    language: str | None = None
    # The same response worded for listening, if that differs.
    spoken_text: str | None = None


class Skill(Protocol):
    """A capability that the harness can execute."""

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        """Perform the skill.

        Arguments come from a router and must be validated here. Any exception
        fails the run, including a ``CancelledError`` from an operation that was
        cancelled inside the skill. Cancellation of the run must propagate.
        """
        ...


class SkillLookup(Protocol):
    """Finds skills by name."""

    def get(self, name: str) -> Skill | None: ...
