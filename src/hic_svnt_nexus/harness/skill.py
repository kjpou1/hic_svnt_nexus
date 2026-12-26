"""Skill execution contract, independent of how a skill is chosen."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from hic_svnt_nexus.harness.context import RunContext


@dataclass(frozen=True, slots=True)
class SkillCall:
    """A decision to execute one skill."""

    skill: str
    arguments: Mapping[str, object] = field(default_factory=dict[str, object])


@dataclass(frozen=True, slots=True)
class SkillResult:
    """What a skill produced."""

    text: str


class Skill(Protocol):
    """A capability that the harness can execute."""

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        """Perform the skill.

        Arguments come from a router and must be validated here. Any exception
        fails the run. Cancellation must be allowed to propagate.
        """
        ...


class SkillLookup(Protocol):
    """Finds skills by name."""

    def get(self, name: str) -> Skill | None: ...
