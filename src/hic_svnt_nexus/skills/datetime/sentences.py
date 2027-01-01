"""Answers of the skills that calculate: one to be read, with digits, and one to be heard."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from hic_svnt_nexus.skills.datetime.names import DAYS, MONTHS
from hic_svnt_nexus.skills.datetime.spoken import en_gb, es_es, it_it

Unit = Literal["day", "week", "month", "year"]
Direction = Literal["until", "since"]
Wanted = Literal["date", "month", "year"]
_UNITS: dict[str, dict[Unit, tuple[str, str]]] = {
    "en": {
        "day": ("day", "days"),
        "week": ("week", "weeks"),
        "month": ("month", "months"),
        "year": ("year", "years"),
    },
    "it": {
        "day": ("giorno", "giorni"),
        "week": ("settimana", "settimane"),
        "month": ("mese", "mesi"),
        "year": ("anno", "anni"),
    },
    "es": {
        "day": ("día", "días"),
        "week": ("semana", "semanas"),
        "month": ("mes", "meses"),
        "year": ("año", "años"),
    },
}


# For the month and for the year, each to come and passed.
_NEXT = {
    "en": (("Next month is", "Last month was"), ("Next year is", "Last year was")),
    "it": (
        ("Il prossimo mese è", "Il mese scorso era"),
        ("Il prossimo anno è", "L'anno scorso era"),
    ),
    "es": (
        ("El próximo mes es", "El mes pasado fue"),
        ("El próximo año es", "El año pasado fue"),
    ),
}


@dataclass(frozen=True)
class Shift:
    """A day that is ``amount`` units from today. ``amount`` is not 0."""

    today: datetime
    day: datetime
    amount: int
    unit: Unit
    # A month or a year is named without its days.
    wanted: Wanted = "date"

    @property
    def is_neighbour(self) -> bool:
        """Yesterday or tomorrow, which have names of their own."""
        return self.unit == "day" and abs(self.amount) == 1

    @property
    def is_next(self) -> bool:
        """The month or the year before or after this one, which have names of their own too."""
        return self.unit == self.wanted and abs(self.amount) == 1


@dataclass(frozen=True)
class Difference:
    """From now to a time of day, which may be tomorrow's or yesterday's."""

    time: datetime
    direction: Direction
    hours: int
    minutes: int
    is_today: bool
    # When anybody would expect this time, if the clocks jump over it there.
    skipped: datetime | None = None

    @property
    def is_midnight(self) -> bool:
        return (self.time.hour, self.time.minute) == (0, 0)


def _written_date(language: str, day: datetime, wanted: Wanted) -> str:
    name, month = DAYS[language][day.weekday()], MONTHS[language][day.month - 1]
    if wanted == "year":
        return f"il {day.year}" if language == "it" else str(day.year)
    if wanted == "month":
        return f"{month} de {day.year}" if language == "es" else f"{month} {day.year}"
    match language:
        case "it":
            return f"{name} {'primo' if day.day == 1 else day.day} {month} {day.year}"
        case "es":
            return f"{name}, {day.day} de {month} de {day.year}"
        case _:
            return f"{name}, {day.day} {month} {day.year}"


def write_shift(language: str, shift: Shift) -> str:
    """The number is repeated, so that a wrong one can be seen."""
    date, count = _written_date(language, shift.day, shift.wanted), abs(shift.amount)
    is_past = shift.amount < 0
    if shift.is_next:
        return f"{_NEXT[language][shift.wanted == 'year'][is_past]} {date}."
    unit = f"{count} {_UNITS[language][shift.unit][count != 1]}"
    match language:
        case "it":
            if shift.is_neighbour:
                return f"Ieri era {date}." if is_past else f"Domani è {date}."
            return f"{unit} fa era {date}." if is_past else f"Tra {unit} sarà {date}."
        case "es":
            if shift.is_neighbour:
                return f"Ayer fue {date}." if is_past else f"Mañana es {date}."
            return f"Hace {unit} era {date}." if is_past else f"Dentro de {unit} será {date}."
        case _:
            if shift.is_neighbour:
                return f"Yesterday was {date}." if is_past else f"Tomorrow is {date}."
            return f"{unit} ago was {date}." if is_past else f"{unit} from today is {date}."


def _spoken_year(year: int, thousands: str, cardinal: Callable[[int], str]) -> str:
    # The numbers in words end at 59.
    return thousands + cardinal(year - 2000) if 2000 < year < 2060 else str(year)


def _spoken_day(language: str, day: datetime) -> str:
    name, month = DAYS[language][day.weekday()], MONTHS[language][day.month - 1]
    match language:
        case "it":
            return f"{name} {'primo' if day.day == 1 else it_it.cardinal(day.day)} {month}"
        case "es":
            return f"{name}, {es_es.cardinal(day.day)} de {month}"
        case _:
            return f"{name}, the {en_gb.ordinal(day.day)} of {month}"


def speak_shift(language: str, shift: Shift) -> str:
    """Without the number, and with the year only if it is another one."""
    day, is_past = shift.day, shift.amount < 0
    said = _spoken_day(language, day)
    is_other_year = day.year != shift.today.year
    if shift.wanted != "date":
        return _speak_month_or_year(language, shift, is_other_year)
    match language:
        case "it":
            year = f" {_spoken_year(day.year, 'duemila', it_it.cardinal)}" if is_other_year else ""
            return f"{'Era' if is_past else 'Sarà'} {said}{year}."
        case "es":
            year = (
                f" de {_spoken_year(day.year, 'dos mil ', es_es.cardinal)}" if is_other_year else ""
            )
            verb = "Era" if is_past else "Será"
            return f"{verb} {said}{year}."
        case _:
            year = (
                f", {_spoken_year(day.year, 'two thousand and ', en_gb.cardinal)}"
                if is_other_year
                else ""
            )
            verb = "That was" if is_past else "That's"
            return f"{verb} {said}{year}."


def _speak_month_or_year(language: str, shift: Shift, is_other_year: bool) -> str:
    day, is_past, is_year = shift.day, shift.amount < 0, shift.wanted == "year"
    month = MONTHS[language][day.month - 1]
    match language:
        case "it":
            verb, year = "Era" if is_past else "Sarà", _spoken_year(day.year, "duemila", it_it.cardinal)  # fmt: skip
            if is_year:
                return f"{verb} il {year}."
            return f"{verb} {month}{f' {year}' if is_other_year else ''}."
        case "es":
            verb, year = "Era" if is_past else "Será", _spoken_year(day.year, "dos mil ", es_es.cardinal)  # fmt: skip
            if is_year:
                return f"{verb} {year}."
            return f"{verb} {month}{f' de {year}' if is_other_year else ''}."
        case _:
            verb = "That was" if is_past else "That's"
            year = _spoken_year(day.year, "two thousand and ", en_gb.cardinal)
            if is_year:
                return f"{verb} {year}."
            return f"{verb} {month}{f', {year}' if is_other_year else ''}."


def _join(hours: int, minutes: int, parts: tuple[str, str], conjunction: str) -> str:
    """Leave out what is zero, but not both."""
    said = [part for part, number in zip(parts, (hours, minutes), strict=True) if number]
    return f" {conjunction} ".join(said or parts[1:])


def _duration(language: str, hours: int, minutes: int, *, in_words: bool) -> str:
    match language:
        case "it":
            hour = "un'ora" if in_words and hours == 1 else f"{_say(it_it.cardinal, hours, in_words)} {'ora' if hours == 1 else 'ore'}"  # fmt: skip
            minute = "un minuto" if in_words and minutes == 1 else f"{_say(it_it.cardinal, minutes, in_words)} {'minuto' if minutes == 1 else 'minuti'}"  # fmt: skip
            return _join(hours, minutes, (hour, minute), "e")
        case "es":
            # "Uno" follows the word after it: "veintiuna horas", "veintiún minutos".
            said_hours = _say(es_es.cardinal, hours, in_words)
            said_minutes = _say(es_es.cardinal, minutes, in_words)
            if said_hours.endswith("uno"):
                said_hours = f"{said_hours[:-1]}a"
            if said_minutes.endswith("veintiuno"):
                said_minutes = "veintiún"
            elif said_minutes.endswith("uno"):
                said_minutes = said_minutes[:-1]
            hour = f"{said_hours} {'hora' if hours == 1 else 'horas'}"
            minute = f"{said_minutes} {'minuto' if minutes == 1 else 'minutos'}"
            return _join(hours, minutes, (hour, minute), "y")
        case _:
            hour = f"{_say(en_gb.cardinal, hours, in_words)} {'hour' if hours == 1 else 'hours'}"
            minute = (
                f"{_say(en_gb.cardinal, minutes, in_words)} "
                f"{'minute' if minutes == 1 else 'minutes'}"
            )
            return _join(hours, minutes, (hour, minute), "and")


def _say(cardinal: Callable[[int], str], number: int, in_words: bool) -> str:
    return cardinal(number) if in_words else str(number)


def _italian_verb(difference: Difference) -> str:
    """It follows the first number that is said."""
    hours, minutes = difference.hours, difference.minutes
    is_one = hours == 1 or (hours == 0 and minutes == 1)
    if difference.direction == "until":
        return "manca" if is_one else "mancano"
    if hours:
        return "è passata" if is_one else "sono passate"
    return "è passato" if is_one else "sono passati"


def _spanish_verb(difference: Difference) -> str:
    is_one = difference.hours == 1 or (difference.hours == 0 and difference.minutes == 1)
    if difference.direction == "until":
        return "falta" if is_one else "faltan"
    return "ha pasado" if is_one else "han pasado"


def write_difference(language: str, difference: Difference) -> str:
    """Name the time and its day, so that a misunderstanding can be seen."""
    time, is_until = f"{difference.time:%H:%M}", difference.direction == "until"
    duration = _duration(language, difference.hours, difference.minutes, in_words=False)
    if difference.skipped:
        days = (
            _written_date(language, difference.skipped, "date"),
            _written_date(language, difference.time, "date"),
        )
        return _explain_skipped(language, time, days, duration, is_until)
    is_other_day = not difference.is_today and not difference.is_midnight
    match language:
        case "it":
            day = (" di domani" if is_until else " di ieri") if is_other_day else ""
            verb = _italian_verb(difference)
            if is_until:
                time = "a mezzanotte" if difference.is_midnight else f"alle ore {time}{day}"
                return f"{verb.capitalize()} {duration} {time}."
            time = "Da mezzanotte" if difference.is_midnight else f"Dalle ore {time}{day}"
            return f"{time} {verb} {duration}."
        case "es":
            day = (" de mañana" if is_until else " de ayer") if is_other_day else ""
            article = "la" if difference.time.hour == 1 or difference.is_midnight else "las"
            time = f"{article} {'medianoche' if difference.is_midnight else time}{day}"
            verb = _spanish_verb(difference)
            if is_until:
                return f"{verb.capitalize()} {duration} para {time}."
            return f"Desde {time} {verb} {duration}."
        case _:
            day = (" tomorrow" if is_until else " yesterday") if is_other_day else ""
            time = "midnight" if difference.is_midnight else f"{time}{day}"
            if is_until:
                return f"It is {duration} until {time}."
            return f"{time[0].upper()}{time[1:]} was {duration} ago."


def _explain_skipped(
    language: str, time: str, days: tuple[str, str], duration: str, is_until: bool
) -> str:
    """Name both days: "tomorrow" could be the one without this time. Spoken without ``time``."""
    skipped, day = days
    match language:
        case "it":
            what = f"l'orario {time}" if time else "quell'orario"
            when = f"La prossima volta sarà {day}, tra {duration}."
            if not is_until:
                when = f"L'ultima volta è stata {day}, {duration} fa."
            return f"Per il cambio dell'ora, {what} non esiste {skipped}. {when}"
        case "es":
            what = f"la hora {time}" if time else "esa hora"
            when = f"La próxima vez será el {day}, dentro de {duration}."
            if not is_until:
                when = f"La última vez fue el {day}, hace {duration}."
            return f"Por el cambio de hora, {what} no existe el {skipped}. {when}"
        case _:
            what = time or "that time"
            when = f"The next time is on {day}, in {duration}."
            if not is_until:
                when = f"The last time was on {day}, {duration} ago."
            return f"Because the clocks change, {what} does not exist on {skipped}. {when}"


def speak_difference(language: str, difference: Difference) -> str:
    duration = _duration(language, difference.hours, difference.minutes, in_words=True)
    if difference.skipped:
        days = _spoken_day(language, difference.skipped), _spoken_day(language, difference.time)
        return _explain_skipped(language, "", days, duration, difference.direction == "until")
    match language:
        case "it":
            return f"{_italian_verb(difference).capitalize()} {duration}."
        case "es":
            return f"{_spanish_verb(difference).capitalize()} {duration}."
        case _:
            if difference.direction == "until":
                return f"That's {duration} from now."
            return f"That was {duration} ago."
