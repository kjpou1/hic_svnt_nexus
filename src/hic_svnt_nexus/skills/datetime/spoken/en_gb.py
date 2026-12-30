"""English as spoken in Britain: "It's twenty-five to three." """

from datetime import datetime

from hic_svnt_nexus.skills.datetime.names import DAYS, MONTHS
from hic_svnt_nexus.skills.datetime.spoken.convention import Convention

_NUMBERS = (
    *("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"),
    *("eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen"),
    *("eighteen", "nineteen"),
)
_TENS = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty"}
_ORDINALS = {
    1: "first",
    2: "second",
    3: "third",
    5: "fifth",
    8: "eighth",
    9: "ninth",
    12: "twelfth",
    20: "twentieth",
    30: "thirtieth",
}


def cardinal(number: int) -> str:
    """0 to 59."""
    if number < 20:
        return _NUMBERS[number]
    tens, ones = divmod(number, 10)
    return f"{_TENS[tens]}-{_NUMBERS[ones]}" if ones else _TENS[tens]


def ordinal(number: int) -> str:
    """1 to 31."""
    if number in _ORDINALS:
        return _ORDINALS[number]
    if number > 20:
        return f"{_TENS[number // 10]}-{ordinal(number % 10)}"
    return f"{_NUMBERS[number]}th"


def _hour(hour: int) -> str:
    return cardinal(hour % 12 or 12)


class BritishEnglish:
    def __init__(self, convention: Convention) -> None:
        self._convention = convention

    def time(self, moment: datetime) -> str:
        return f"It's {self._time(moment.hour, moment.minute)}."

    def _time(self, hour: int, minute: int) -> str:
        if minute == 0:
            return {0: "midnight", 12: "noon"}.get(hour, f"{_hour(hour)} o'clock")
        if self._convention.counts_back(minute):
            before = "a quarter" if minute == 45 else cardinal(60 - minute)
            return f"{before} to {_hour(hour + 1)}"
        after = "midnight" if hour == 0 else _hour(hour)
        match minute:
            case 15:
                return f"a quarter past {after}"
            case 30:
                return f"half past {after}"
            case 5 | 10 | 20 | 25:
                return f"{cardinal(minute)} past {after}"
            case 1:
                return f"one minute past {after}"
            case _ if minute < 10:
                return f"{cardinal(minute)} minutes past {after}"
            case _:
                return f"{_hour(hour)} {cardinal(minute)}"

    def date(self, moment: datetime) -> str:
        day, month = DAYS["en"][moment.weekday()], MONTHS["en"][moment.month - 1]
        return f"Today is {day}, the {ordinal(moment.day)} of {month}."

    def weekday(self, moment: datetime) -> str:
        return f"Today is {DAYS['en'][moment.weekday()]}."
