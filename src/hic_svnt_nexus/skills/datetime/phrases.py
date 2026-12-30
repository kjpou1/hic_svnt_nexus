"""Phrases that ask for the date/time skill, in English, Italian and Spanish.

Each phrase names its language, whatever a client believes it to be. The answer has the same
language, unless the policy of the skill decides otherwise.
"""

import re
from dataclasses import dataclass

from hic_svnt_nexus.harness.router import PhraseRule
from hic_svnt_nexus.harness.skill import SkillCall
from hic_svnt_nexus.skills.datetime.skill import NAME


@dataclass(frozen=True)
class _Language:
    """What may be said around a question."""

    code: str
    before: str
    after: str

    def rule(self, query: str, *phrases: str) -> PhraseRule:
        pattern = re.compile(f"{self.before}(?:{'|'.join(phrases)}){self.after}")
        return PhraseRule(pattern, SkillCall(NAME, {"query": query}, self.code))


_EN = _Language(
    "en",
    r"(?:please )?(?:(?:can|could) you (?:please )?)?(?:tell me )?",
    r"(?: right now| now)?(?: please)?",
)
_WHAT_IS = r"(?:what(?:'s| is|s) )?"

_IT = _Language(
    "it",
    r"(?:per favore )?(?:dimmi |mi dici |(?:mi )?sai dire |(?:mi )?sai dirmi |sai "
    r"|(?:puoi|potresti) dirmi |mi (?:puoi|potresti) dire )?",
    r"(?: adesso| ora| in questo momento)?(?: per favore)?",
)
_TELL_IT = r"(?:dimmi|mi dici|(?:puoi|potresti) dirmi|mi (?:puoi|potresti) dire)"

_ES = _Language(
    "es",
    r"(?:por favor )?(?:dime |me dices |sabes "
    r"|(?:puedes|podrías|podrias) decirme |me (?:puedes|podrías|podrias) decir )?",
    r"(?: ahora mismo| ahora)?(?: por favor)?",
)
_TELL_ES = (
    r"(?:dime|me dices|(?:puedes|podrías|podrias) decirme|me (?:puedes|podrías|podrias) decir)"
)

# Accents are optional, because not everybody types them.
PHRASES = (
    _EN.rule("time", r"what time is it", r"what time it is", rf"{_WHAT_IS}the (?:current )?time"),
    _EN.rule(
        "date",
        r"what date is it(?: today)?",
        rf"{_WHAT_IS}(?:the (?:current )?date(?: today)?|today's date)",
    ),
    _EN.rule(
        "weekday",
        r"what day (?:of the week )?is it(?: today)?",
        r"what day (?:of the week )?is today",
    ),
    _IT.rule(
        "time",
        r"che ore sono",
        r"che ora [eè]",
        r"qual [eè] l'ora(?: esatta)?",
        rf"{_TELL_IT} l'ora(?: esatta)?",
    ),
    _IT.rule(
        "date",
        r"che data [eè](?: oggi)?",
        r"oggi che data [eè]",
        r"qual [eè] la data(?: di oggi| odierna)?",
        r"quanti ne abbiamo(?: oggi)?",
        rf"{_TELL_IT} la data(?: di oggi)?",
    ),
    _IT.rule(
        "weekday",
        r"che giorno (?:della settimana )?[eè](?: oggi)?",
        r"oggi che giorno (?:della settimana )?[eè]",
    ),
    _ES.rule(
        "time",
        r"qu[eé] hora es",
        r"qu[eé] horas son",
        r"cu[aá]l es la hora",
        rf"{_TELL_ES} la hora",
    ),
    _ES.rule(
        "date",
        r"qu[eé] fecha es(?: hoy)?",
        r"cu[aá]l es la fecha(?: de hoy)?",
        r"a qu[eé] fecha estamos(?: hoy)?",
        r"a cu[aá]ntos estamos(?: hoy)?",
        rf"{_TELL_ES} la fecha(?: de hoy)?",
    ),
    _ES.rule(
        "weekday",
        r"qu[eé] d[ií]a (?:de la semana )?es(?: hoy)?",
        r"hoy qu[eé] d[ií]a (?:de la semana )?es",
    ),
)
