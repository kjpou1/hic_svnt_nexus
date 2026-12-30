"""Spanish as spoken in Spain: "Son las tres menos veinticinco." """

from datetime import datetime

from hic_svnt_nexus.skills.datetime.names import DAYS, MONTHS
from hic_svnt_nexus.skills.datetime.spoken.convention import Convention

_NUMBERS = (
    *("cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez"),
    *("once", "doce", "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho"),
    *("diecinueve", "veinte", "veintiuno", "veintidós", "veintitrés", "veinticuatro"),
    *("veinticinco", "veintiséis", "veintisiete", "veintiocho", "veintinueve"),
)
_TENS = {3: "treinta", 4: "cuarenta", 5: "cincuenta"}


def cardinal(number: int) -> str:
    """0 to 59."""
    if number < 30:
        return _NUMBERS[number]
    tens, ones = divmod(number, 10)
    return f"{_TENS[tens]} y {_NUMBERS[ones]}" if ones else _TENS[tens]


def _hour(hour: int) -> str:
    """With its verb, which follows the hour that is said."""
    number = hour % 12 or 12
    return "Es la una" if number == 1 else f"Son las {cardinal(number)}"


class EuropeanSpanish:
    def __init__(self, convention: Convention) -> None:
        self._convention = convention

    def time(self, moment: datetime) -> str:
        hour, minute = moment.hour, moment.minute
        if self._convention.counts_back(minute):
            before = "cuarto" if minute == 45 else cardinal(60 - minute)
            return f"{_hour(hour + 1)} menos {before}."
        if minute == 0:
            return {0: "Es medianoche.", 12: "Es mediodía."}.get(hour, f"{_hour(hour)}.")
        special = {1: "un minuto", 15: "cuarto", 30: "media"}
        return f"{_hour(hour)} y {special.get(minute) or cardinal(minute)}."

    def date(self, moment: datetime) -> str:
        day, month = DAYS["es"][moment.weekday()], MONTHS["es"][moment.month - 1]
        # America says "primero" for the first.
        return f"Hoy es {day}, {cardinal(moment.day)} de {month}."

    def weekday(self, moment: datetime) -> str:
        return f"Hoy es {DAYS['es'][moment.weekday()]}."
