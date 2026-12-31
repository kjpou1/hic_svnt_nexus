"""Phrases that ask for the date/time skill, in English, Italian and Spanish.

Each phrase names its language, whatever a client believes it to be. The answer has the same
language, unless the policy of the skill decides otherwise.
"""

import re
from dataclasses import dataclass

from hic_svnt_nexus.harness.router import PhraseRule
from hic_svnt_nexus.harness.skill import SkillCall
from hic_svnt_nexus.skills.datetime.calculation import DateCalculationSkill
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

    def shifted(self, amount: int, unit: str, wanted: str, *phrases: str) -> PhraseRule:
        """Another day, month or year, which a different skill tells."""
        pattern = re.compile(f"{self.before}(?:{'|'.join(phrases)}){self.after}")
        arguments = {"amount": amount, "unit": unit, "wanted": wanted}
        return PhraseRule(pattern, SkillCall(DateCalculationSkill.name, arguments, self.code))


_EN = _Language(
    "en",
    r"(?:please )?(?:(?:can|could) you (?:please )?)?(?:tell me )?",
    r"(?: right now| now)?(?: please)?",
)
_WHAT_IS = r"(?:what(?:'s| is|s) )?"

_WHAT_WAS = r"(?:what(?:'s| is|s| was) )?"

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
    _EN.rule("date", r"what (?:month|year) is it", r"what (?:month|year) are we in"),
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
    _IT.rule("date", r"(?:in )?che (?:mese|anno) (?:[eè]|siamo)"),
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
    _ES.rule("date", r"(?:en )?qu[eé] (?:mes|a[nñ]o) (?:es|estamos)"),
    _ES.rule(
        "weekday",
        r"qu[eé] d[ií]a (?:de la semana )?es(?: hoy)?",
        r"hoy qu[eé] d[ií]a (?:de la semana )?es",
    ),
    # Yesterday and tomorrow. The model once took "what day is tomorrow" for today.
    *(
        _EN.shifted(
            amount,
            "day",
            "date",
            rf"what (?:day|date|day of the week|weekday) (?:is|was|will) (?:it )?(?:be )?{day}",
            rf"what (?:day|date) (?:is|was|will) {day} be",
            rf"{_WHAT_WAS}(?:the )?(?:date|day) (?:for |of )?{day}",
            rf"{_WHAT_WAS}{day}'s (?:date|day)",
        )
        for amount, day in (
            (1, "tomorrow"),
            (-1, "yesterday"),
            (2, "(?:the )?day after tomorrow"),
            (-2, "(?:the )?day before yesterday"),
        )
    ),
    *(
        _IT.shifted(
            amount,
            "day",
            "date",
            rf"che (?:giorno|data) (?:della settimana )?(?:[eè]|era|sar[aà]) {day}",
            rf"{day} che (?:giorno|data) (?:della settimana )?(?:[eè]|era|sar[aà])",
            rf"qual (?:[eè]|era|sar[aà]) la data di {day}",
        )
        for amount, day in (
            (1, "domani"),
            (-1, "ieri"),
            (2, "dopodomani"),
            (-2, "(?:l'altro ieri|l'altroieri|ieri l'altro|avantieri)"),
        )
    ),
    *(
        _ES.shifted(
            amount,
            "day",
            "date",
            rf"qu[eé] (?:d[ií]a|fecha) (?:de la semana )?(?:es|era|fue|ser[aá]) {day}",
            rf"{day} qu[eé] (?:d[ií]a|fecha) (?:de la semana )?(?:es|era|fue|ser[aá])",
            rf"cu[aá]l (?:es|era|fue|ser[aá]) la fecha de {day}",
        )
        for amount, day in (
            (1, "ma[nñ]ana"),
            (-1, "ayer"),
            (2, "pasado ma[nñ]ana"),
            (-2, "(?:anteayer|antes de ayer)"),
        )
    ),
    # The month and the year before and after this one.
    _EN.shifted(
        1,
        "month",
        "month",
        rf"{_WHAT_WAS}(?:the )?next month",
        r"what month (?:is|comes) next(?: month)?",
    ),
    _EN.shifted(
        -1, "month", "month", rf"{_WHAT_WAS}(?:the )?last month", r"what month was last month"
    ),
    _IT.shifted(
        1, "month", "month", r"(?:qual|che mese) [eè] (?:il prossimo mese|il mese prossimo)"
    ),
    _IT.shifted(-1, "month", "month", r"(?:qual|che mese) era (?:lo scorso mese|il mese scorso)"),
    _ES.shifted(
        1, "month", "month", r"(?:cu[aá]l|qu[eé] mes) es el (?:pr[oó]ximo mes|mes que viene)"
    ),
    _ES.shifted(-1, "month", "month", r"(?:cu[aá]l|qu[eé] mes) (?:fue|era) el mes pasado"),
    _EN.shifted(
        1,
        "year",
        "year",
        rf"{_WHAT_WAS}(?:the )?next year",
        r"what year (?:is|comes) next(?: year)?",
    ),
    _EN.shifted(-1, "year", "year", rf"{_WHAT_WAS}(?:the )?last year", r"what year was last year"),
    _IT.shifted(1, "year", "year", r"(?:qual|che anno) [eè] (?:il prossimo anno|l'anno prossimo)"),
    _IT.shifted(-1, "year", "year", r"(?:qual|che anno) era (?:lo scorso anno|l'anno scorso)"),
    _ES.shifted(
        1, "year", "year", r"(?:cu[aá]l|qu[eé] a[nñ]o) es el (?:pr[oó]ximo a[nñ]o|a[nñ]o que viene)"
    ),
    _ES.shifted(-1, "year", "year", r"(?:cu[aá]l|qu[eé] a[nñ]o) (?:fue|era) el a[nñ]o pasado"),
)
