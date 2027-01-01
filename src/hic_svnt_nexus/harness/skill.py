"""Skill execution contract, independent of how a skill is chosen."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

from hic_svnt_nexus.harness.context import RunContext


@dataclass(frozen=True, slots=True)
class SkillCall:
    """A decision to execute one skill.

    Arguments should be plain data: the engine copies them for every run.
    """

    skill: str
    arguments: Mapping[str, object] = field(default_factory=dict[str, object])
    # The language that the request was recognized in, such as "it", if the router knows it.
    # No argument: those belong to the skill, and the harness does not read or change them.
    language: str | None = None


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
    # Whether the skill itself decided on ``language``, and did not only follow the language that
    # it was given. Both can be the same one, and only the skill knows the difference.
    chose_language: bool = False


class Skill(Protocol):
    """A capability that the harness can execute."""

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        """Perform the skill.

        Arguments come from a router and must be validated here. The answer has to be in
        ``context.response_language``, unless that is ``None``. Any exception
        fails the run, including a ``CancelledError`` from an operation that was
        cancelled inside the skill. Cancellation of the run must propagate.

        A skill that needs a model asks ``context.model``. If that is ``None``, it raises
        ``RunFailure("model_unavailable")``.
        """
        ...


@dataclass(frozen=True, slots=True)
class Argument:
    """What a skill needs to know, described for a model that has to find it in a request."""

    name: str
    description: str
    # The possible values with their descriptions. Without them and without ``between``, the
    # argument is a text that is copied from the request.
    choices: Mapping[str, str] | None = None
    # A request that does not give it cannot be executed.
    required: bool = True
    # The lowest and the highest value of a whole number. The model may derive it from words, as
    # in "tomorrow", so nobody can check that it stands in the request.
    between: tuple[int, int] | None = None

    @property
    def is_copied(self) -> bool:
        """Whether it is a text of the request."""
        return self.choices is None and self.between is None


@runtime_checkable
class DescribedSkill(Skill, Protocol):
    """A skill that a model may choose, by its ``description`` and ``arguments``.

    To be registered is not enough: a skill that declares no arguments, not even an empty
    sequence, is never offered to a model.
    """

    @property
    def arguments(self) -> Sequence[Argument]: ...


@runtime_checkable
class LanguageDecidingSkill(Skill, Protocol):
    """A skill whose arguments decide the language of its answer, such as a translation.

    No other language policy than ``automatic`` can work for it, so a configuration is refused
    that has one.
    """

    @property
    def decides_language(self) -> Literal[True]: ...


class SkillLookup(Protocol):
    """Finds skills by name."""

    def get(self, name: str) -> Skill | None: ...
