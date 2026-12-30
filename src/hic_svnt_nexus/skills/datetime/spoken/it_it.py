"""Italian: "Sono le tre meno venticinque." """

from datetime import datetime

from hic_svnt_nexus.skills.datetime.names import DAYS, MONTHS
from hic_svnt_nexus.skills.datetime.spoken.convention import Convention

_HALF = "mezza"  # "mezzo" is correct too.
_NUMBERS = (
    *("zero", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove", "dieci"),
    *("undici", "dodici", "tredici", "quattordici", "quindici", "sedici", "diciassette"),
    *("diciotto", "diciannove"),
)
_TENS = {2: "venti", 3: "trenta", 4: "quaranta", 5: "cinquanta"}


def cardinal(number: int) -> str:
    """0 to 59."""
    if number < 20:
        return _NUMBERS[number]
    tens, ones = divmod(number, 10)
    match ones:
        case 0:
            return _TENS[tens]
        case 1 | 8:
            # The vowel is dropped: "ventuno", "ventotto".
            return _TENS[tens][:-1] + _NUMBERS[ones]
        case 3:
            return f"{_TENS[tens]}tré"
        case _:
            return _TENS[tens] + _NUMBERS[ones]


def _hour(hour: int) -> str:
    """With its verb, which follows the hour that is said."""
    match hour % 24:
        case 0:
            return "È mezzanotte"
        case 12:
            return "È mezzogiorno"
        case 1 | 13:
            return "È l'una"
        case _:
            return f"Sono le {cardinal(hour % 12)}"


class Italian:
    def __init__(self, convention: Convention) -> None:
        self._convention = convention

    def time(self, moment: datetime) -> str:
        hour, minute = moment.hour, moment.minute
        if self._convention.counts_back(minute):
            before = "un quarto" if minute == 45 else cardinal(60 - minute)
            return f"{_hour(hour + 1)} meno {before}."
        if minute == 0:
            return f"{_hour(hour)}."
        special = {1: "un minuto", 15: "un quarto", 30: _HALF}
        return f"{_hour(hour)} e {special.get(minute) or cardinal(minute)}."

    def date(self, moment: datetime) -> str:
        day, month = DAYS["it"][moment.weekday()], MONTHS["it"][moment.month - 1]
        number = "primo" if moment.day == 1 else cardinal(moment.day)
        return f"Oggi è {day} {number} {month}."

    def weekday(self, moment: datetime) -> str:
        return f"Oggi è {DAYS['it'][moment.weekday()]}."
