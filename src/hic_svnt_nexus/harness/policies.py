"""In which language a skill answers, decided before it is executed."""

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

LanguageMode = Literal["automatic", "fixed", "random"]

type Choose = Callable[[Sequence[str]], str]
"""Takes one of several. Tests replace it, so that they know the result."""

choose_randomly: Choose = random.choice


@dataclass(frozen=True, slots=True)
class LanguagePolicy:
    """Which language the answers of one skill have.

    ``automatic`` leaves it to the router, and so to the question.
    """

    mode: LanguageMode = "automatic"
    # One for ``fixed``, at least one for ``random``, and none for ``automatic``.
    languages: tuple[str, ...] = ()
    # Somebody has chosen it. Otherwise, it is the default. Only recorded.
    configured: bool = False

    def resolve(self, choose: Choose = choose_randomly) -> str | None:
        """Return the language to answer in, or ``None`` if the question decides."""
        if self.mode == "automatic":
            return None
        return choose(self.languages) if self.mode == "random" else self.languages[0]


type LanguagePolicies = Callable[[str], LanguagePolicy]
"""Returns the current policy of a skill, by its name."""


def answer_like_the_question(_: str) -> LanguagePolicy:
    return LanguagePolicy()
