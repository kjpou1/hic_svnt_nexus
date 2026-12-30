"""Answers to be heard, in words: "Sono le tre meno venticinque."

Three things are kept apart:

- The **language**, such as ``es``, comes from the question.
- The **locale**, such as ``es-ES``, is whose rules are spoken. Each module here is one, and
  ``LOCALES`` chooses one for each language.
- The **convention** is a preference that several locales share.

All locales use 12 hours, name noon and midnight, and leave out the year and the part of the
day. No minute is rounded.

Why there is no library: docs/learning/experiments/EXP-016-Spoken-Dates-and-Times.md.
"""

from collections.abc import Callable

from hic_svnt_nexus.skills.datetime.spoken.convention import Convention
from hic_svnt_nexus.skills.datetime.spoken.en_gb import BritishEnglish
from hic_svnt_nexus.skills.datetime.spoken.es_es import EuropeanSpanish
from hic_svnt_nexus.skills.datetime.spoken.it_it import Italian
from hic_svnt_nexus.skills.datetime.wording import Language, Wording

LOCALES: dict[str, Callable[[Convention], Language]] = {
    "en": BritishEnglish,
    "it": Italian,
    "es": EuropeanSpanish,
}


def spoken(convention: Convention | None = None) -> Wording:
    chosen = convention or Convention()
    return Wording({language: locale(chosen) for language, locale in LOCALES.items()})
