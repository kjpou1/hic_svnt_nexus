"""Which prompt a model gets, and how a skill asks one."""

import hashlib
from dataclasses import dataclass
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
