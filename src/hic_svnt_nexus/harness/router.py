"""Choosing a skill for a request."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from hic_svnt_nexus.harness.context import RunContext
from hic_svnt_nexus.harness.skill import SkillCall


class Router(Protocol):
    """Decides how to handle a request."""

    async def route(self, context: RunContext) -> SkillCall | None:
        """Return the skill to execute, or ``None`` if the request is unsupported."""
        ...


@dataclass(frozen=True, slots=True)
class PhraseRule:
    """Maps phrases to a skill call. The pattern must match normalized text."""

    pattern: re.Pattern[str]
    call: SkillCall


class PhraseRouter:
    """Deterministic router: the first rule matching the whole request wins.

    Matching keywords instead would answer a question that was not asked, such
    as giving the local time for "what time is it in Tokyo".
    """

    def __init__(self, rules: Iterable[PhraseRule]) -> None:
        self._rules = tuple(rules)

    async def route(self, context: RunContext) -> SkillCall | None:
        text = normalize(context.text)
        for rule in self._rules:
            if rule.pattern.fullmatch(text):
                return rule.call
        return None


def normalize(text: str) -> str:
    """Lowercase, and reduce punctuation and whitespace to single spaces."""
    text = text.casefold().replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    return " ".join(re.sub(r"[^\w\s']", " ", text).split())
