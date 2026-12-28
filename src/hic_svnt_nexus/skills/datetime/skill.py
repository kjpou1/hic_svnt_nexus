"""Current time, date and weekday."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, tzinfo

from hic_svnt_nexus.harness.context import RunContext
from hic_svnt_nexus.harness.skill import SkillResult

NAME = "datetime"


def _utc_now() -> datetime:
    return datetime.now(UTC)


_DAYS = {
    "it": ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"),
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
}
_MONTHS = {
    "it": [
        "gennaio",
        "febbraio",
        "marzo",
        "aprile",
        "maggio",
        "giugno",
        "luglio",
        "agosto",
        "settembre",
        "ottobre",
        "novembre",
        "dicembre",
    ],
    "es": [
        "enero",
        "febrero",
        "marzo",
        "abril",
        "mayo",
        "junio",
        "julio",
        "agosto",
        "septiembre",
        "octubre",
        "noviembre",
        "diciembre",
    ],
}


def _english(query: object, now: datetime) -> str | None:
    match query:
        case "time":
            return f"It is {now:%H:%M}."
        case "date":
            return f"Today is {now:%A}, {now.day} {now:%B %Y}."
        case "weekday":
            return f"Today is {now:%A}."
        case _:
            return None


def _italian(query: object, now: datetime) -> str | None:
    day, month = _DAYS["it"][now.weekday()], _MONTHS["it"][now.month - 1]
    match query:
        case "time" if now.hour == 1:
            return f"È l'una e {now.minute}." if now.minute else "È l'una."
        case "time":
            return f"Sono le {now:%H:%M}."
        case "date":
            number = "primo" if now.day == 1 else str(now.day)
            return f"Oggi è {day} {number} {month} {now.year}."
        case "weekday":
            return f"Oggi è {day}."
        case _:
            return None


def _spanish(query: object, now: datetime) -> str | None:
    day, month = _DAYS["es"][now.weekday()], _MONTHS["es"][now.month - 1]
    match query:
        case "time" if now.hour == 1:
            return f"Es la una y {now.minute}." if now.minute else "Es la una."
        case "time":
            return f"Son las {now:%H:%M}."
        case "date":
            return f"Hoy es {day}, {now.day} de {month} de {now.year}."
        case "weekday":
            return f"Hoy es {day}."
        case _:
            return None


_ANSWERS: dict[object, Callable[[object, datetime], str | None]] = {
    "en": _english,
    "it": _italian,
    "es": _spanish,
}


class DateTimeSkill:
    """Answers from the system clock in one configured timezone.

    The ``query`` argument is ``time``, ``date`` or ``weekday``. The optional
    ``language`` is ``en``, ``it`` or ``es``.
    """

    name = NAME
    description = "Tells the current local time, date or day of the week."

    def __init__(self, timezone: tzinfo, now: Callable[[], datetime] = _utc_now) -> None:
        self._timezone = timezone
        self._now = now

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        now = self._now().astimezone(self._timezone)
        query, language = arguments.get("query"), arguments.get("language", "en")
        answer = _ANSWERS.get(language)
        if answer is None:
            raise ValueError(f"unknown language: {language!r}")
        text = answer(query, now)
        if text is None:
            raise ValueError(f"unknown query: {query!r}")
        return SkillResult(text, str(language))
