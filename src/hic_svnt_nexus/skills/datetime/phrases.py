"""English phrases that ask for the date/time skill."""

import re

from hic_svnt_nexus.harness.router import PhraseRule
from hic_svnt_nexus.harness.skill import SkillCall
from hic_svnt_nexus.skills.datetime.skill import NAME

_BEFORE = r"(?:please )?(?:(?:can|could) you (?:please )?)?(?:tell me )?"
_AFTER = r"(?: right now| now)?(?: please)?"
_WHAT_IS = r"(?:what(?:'s| is|s) )?"


def _rule(query: str, *phrases: str) -> PhraseRule:
    pattern = re.compile(f"{_BEFORE}(?:{'|'.join(phrases)}){_AFTER}")
    return PhraseRule(pattern, SkillCall(NAME, {"query": query}))


PHRASES = (
    _rule("time", r"what time is it", r"what time it is", rf"{_WHAT_IS}the (?:current )?time"),
    _rule(
        "date",
        r"what date is it(?: today)?",
        rf"{_WHAT_IS}(?:the (?:current )?date(?: today)?|today's date)",
    ),
    _rule(
        "weekday",
        r"what day (?:of the week )?is it(?: today)?",
        r"what day (?:of the week )?is today",
    ),
)
