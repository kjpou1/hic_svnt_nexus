"""Dates in the texts of others: finding them, and saying which are past.

A small model reads "the next strike is on 20 November" and repeats it in January, whatever it
was told about today (EXP-024). So Nexus compares the dates, and the model only reads the result.
"""

import re
from collections.abc import Iterator
from datetime import date

_MONTHS = {
    name: number
    for names in (
        "january february march april may june july august september october november december",
        (
            "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre "
            "novembre dicembre"
        ),
        "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
        "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
        "januar februar märz april mai juni juli august september oktober november dezember",
        "jan feb mar apr may jun jul aug sep oct nov dec",
    )
    for number, name in enumerate(names.split(), 1)
} | {"sept": 9}
_NAME = "|".join(sorted(_MONTHS, key=len, reverse=True))
_YEAR = r"(?P<year>20\d\d)"
# Only with a year: without one, nobody knows which is meant. Not 1/2/2027, which has two meanings.
_FORMS = (
    re.compile(
        rf"(?<!\d)(?P<day>\d{{1,2}})(?:st|nd|rd|th|er|[°º.])?\s(?:de |of )?"
        rf"(?P<month>{_NAME})\b\.?,?\s(?:de |del )?{_YEAR}(?!\d)",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?P<month>{_NAME})\b\.?\s(?P<day>\d{{1,2}})(?:st|nd|rd|th)?,?\s{_YEAR}(?!\d)",
        re.IGNORECASE,
    ),
    # Not within a web address, which has to stay as it is.
    re.compile(rf"(?<![\w/=-]){_YEAR}-(?P<month>\d\d)-(?P<day>\d\d)(?![\d/-])"),
)


def find_dates(text: str) -> Iterator[tuple[int, date]]:
    """Yield where each date ends, and the date. In no particular order."""
    for form in _FORMS:
        for match in form.finditer(text):
            month = match["month"].lower()
            number = _MONTHS[month] if month in _MONTHS else int(month)
            try:
                yield match.end(), date(int(match["year"]), number, int(match["day"]))
            except ValueError:
                continue


def mark_dates(text: str, today: date) -> str:
    """Write after every date in a text whether it is past."""
    parts: list[str] = []
    last = 0
    for end, day in sorted(find_dates(text)):
        word = "past" if day < today else "today" if day == today else "still to come"
        parts += text[last:end], f" [{word}]"
        last = end
    return "".join(parts) + text[last:]


def describe_dates(text: str, today: date) -> str:
    """Say in a sentence or two which dates in ``text`` are still to come."""
    days = {day for _, day in find_dates(text)}
    said = f"Today is {_say(today)}."
    if not days:
        return said
    ahead = sorted(day for day in days if day >= today)[:5]
    if not ahead:
        return f"{said} No date in the results is still to come, so call none of them next."
    return (
        f"{said} Dates in the results that are still to come: {', '.join(map(_say, ahead))}. "
        "Never call an earlier one next or upcoming."
    )


def _say(day: date) -> str:
    return f"{day.day} {day:%B %Y}"
