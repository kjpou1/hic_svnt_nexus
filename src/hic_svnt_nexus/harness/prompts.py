"""Which prompt a model gets, and how a skill asks one."""

import hashlib
from dataclasses import astuple, dataclass
from typing import Protocol, Self

from hic_svnt_nexus.harness.inference import GenerationOptions


def fingerprint(*texts: str) -> str:
    """Return a short name for ``texts``, which only equal ones share."""
    return hashlib.sha256("\0".join(texts).encode()).hexdigest()[:12]


@dataclass(frozen=True, slots=True)
class PromptIdentity:
    """Which prompt it was, without its text."""

    name: str
    # Of its fixed texts only, never of anything that a user said.
    fingerprint: str

    @classmethod
    def of(cls, name: str, *texts: str) -> Self:
        return cls(name, fingerprint(*texts))


@dataclass(frozen=True, slots=True)
class AfterTools:
    """The instructions that a model reads together with the results of its tools.

    What a result was, such as that a call was not executed, is a report of the loop itself.
    """

    # Around what others wrote, with ``{mark}`` and ``{text}``.
    result: str
    # At the end of the last result, with ``{message}``, ``{dates}`` and ``{style}``.
    answer_now: str
    # What ``{message}`` is: with ``{question}``, or without it if the question is long.
    question: str
    long_question: str
    # What ``{dates}`` are for web pages: ``{date}``, and then one of the two others.
    today: str
    no_date_ahead: str
    dates_ahead: str
    # How to answer, such as for somebody who listens.
    style: str

    def identify(self, first: PromptIdentity) -> PromptIdentity:
        """Name the prompt of every later round, which begins with the ``first`` one."""
        return PromptIdentity.of(f"{first.name}.after_tools", first.fingerprint, *astuple(self))


@dataclass(frozen=True, slots=True)
class SkillPrompt:
    """Everything that a model gets from a skill. Nothing is added to it."""

    identity: PromptIdentity
    # The instructions of the skill.
    system: str
    # The data that they are about, such as a text of the user.
    user: str
    options: GenerationOptions


class SkillModel(Protocol):
    """The access of one skill to the model during one run."""

    async def generate(self, prompt: SkillPrompt) -> str:
        """Return the complete answer, which is neither empty nor cut off.

        Raises ``RunFailure`` with the reason if there is none. A skill lets it pass, and the
        run then fails with that reason. Only one call is allowed, by the task that executes
        the skill, and before the skill returns.
        """
        ...
