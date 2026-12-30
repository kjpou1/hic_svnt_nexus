"""Answers to be read, with digits: 14:35."""

from datetime import datetime

from hic_svnt_nexus.skills.datetime.names import DAYS, MONTHS
from hic_svnt_nexus.skills.datetime.wording import Wording


class _English:
    def time(self, moment: datetime) -> str:
        return f"It is {moment:%H:%M}."

    def date(self, moment: datetime) -> str:
        month = MONTHS["en"][moment.month - 1]
        return f"Today is {DAYS['en'][moment.weekday()]}, {moment.day} {month} {moment.year}."

    def weekday(self, moment: datetime) -> str:
        return f"Today is {DAYS['en'][moment.weekday()]}."


class _Italian:
    def time(self, moment: datetime) -> str:
        if moment.hour == 1:
            return f"È l'una e {moment.minute}." if moment.minute else "È l'una."
        return f"Sono le {moment:%H:%M}."

    def date(self, moment: datetime) -> str:
        number = "primo" if moment.day == 1 else str(moment.day)
        month = MONTHS["it"][moment.month - 1]
        return f"Oggi è {DAYS['it'][moment.weekday()]} {number} {month} {moment.year}."

    def weekday(self, moment: datetime) -> str:
        return f"Oggi è {DAYS['it'][moment.weekday()]}."


class _Spanish:
    def time(self, moment: datetime) -> str:
        if moment.hour == 1:
            return f"Es la una y {moment.minute}." if moment.minute else "Es la una."
        return f"Son las {moment:%H:%M}."

    def date(self, moment: datetime) -> str:
        month = MONTHS["es"][moment.month - 1]
        day = DAYS["es"][moment.weekday()]
        return f"Hoy es {day}, {moment.day} de {month} de {moment.year}."

    def weekday(self, moment: datetime) -> str:
        return f"Hoy es {DAYS['es'][moment.weekday()]}."


WRITTEN = Wording({"en": _English(), "it": _Italian(), "es": _Spanish()})
