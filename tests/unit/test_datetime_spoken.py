"""Answers of the date/time skill that are heard.

Expected words are written by hand, and never taken from the code under test. The libraries
of EXP-016 are no source for them either: their output is for comparison only.
"""

import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from hic_svnt_nexus.harness.context import (
    LOCAL_USER,
    ClientId,
    ConversationId,
    RunContext,
    RunId,
)
from hic_svnt_nexus.harness.skill import SkillResult
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.datetime.spoken import en_gb, es_es, it_it, spoken
from hic_svnt_nexus.skills.datetime.spoken.convention import Convention
from hic_svnt_nexus.skills.datetime.written import WRITTEN

ENGLISH = """
zero, one, two, three, four, five, six, seven, eight, nine,
ten, eleven, twelve, thirteen, fourteen, fifteen, sixteen, seventeen, eighteen, nineteen,
twenty, twenty-one, twenty-two, twenty-three, twenty-four,
twenty-five, twenty-six, twenty-seven, twenty-eight, twenty-nine,
thirty, thirty-one, thirty-two, thirty-three, thirty-four,
thirty-five, thirty-six, thirty-seven, thirty-eight, thirty-nine,
forty, forty-one, forty-two, forty-three, forty-four,
forty-five, forty-six, forty-seven, forty-eight, forty-nine,
fifty, fifty-one, fifty-two, fifty-three, fifty-four,
fifty-five, fifty-six, fifty-seven, fifty-eight, fifty-nine
"""
ITALIAN = """
zero, uno, due, tre, quattro, cinque, sei, sette, otto, nove,
dieci, undici, dodici, tredici, quattordici, quindici, sedici, diciassette, diciotto, diciannove,
venti, ventuno, ventidue, ventitré, ventiquattro,
venticinque, ventisei, ventisette, ventotto, ventinove,
trenta, trentuno, trentadue, trentatré, trentaquattro,
trentacinque, trentasei, trentasette, trentotto, trentanove,
quaranta, quarantuno, quarantadue, quarantatré, quarantaquattro,
quarantacinque, quarantasei, quarantasette, quarantotto, quarantanove,
cinquanta, cinquantuno, cinquantadue, cinquantatré, cinquantaquattro,
cinquantacinque, cinquantasei, cinquantasette, cinquantotto, cinquantanove
"""
SPANISH = """
cero, uno, dos, tres, cuatro, cinco, seis, siete, ocho, nueve,
diez, once, doce, trece, catorce, quince, dieciséis, diecisiete, dieciocho, diecinueve,
veinte, veintiuno, veintidós, veintitrés, veinticuatro,
veinticinco, veintiséis, veintisiete, veintiocho, veintinueve,
treinta, treinta y uno, treinta y dos, treinta y tres, treinta y cuatro,
treinta y cinco, treinta y seis, treinta y siete, treinta y ocho, treinta y nueve,
cuarenta, cuarenta y uno, cuarenta y dos, cuarenta y tres, cuarenta y cuatro,
cuarenta y cinco, cuarenta y seis, cuarenta y siete, cuarenta y ocho, cuarenta y nueve,
cincuenta, cincuenta y uno, cincuenta y dos, cincuenta y tres, cincuenta y cuatro,
cincuenta y cinco, cincuenta y seis, cincuenta y siete, cincuenta y ocho, cincuenta y nueve
"""
ORDINALS = """
first, second, third, fourth, fifth, sixth, seventh, eighth, ninth, tenth,
eleventh, twelfth, thirteenth, fourteenth, fifteenth,
sixteenth, seventeenth, eighteenth, nineteenth, twentieth,
twenty-first, twenty-second, twenty-third, twenty-fourth, twenty-fifth,
twenty-sixth, twenty-seventh, twenty-eighth, twenty-ninth, thirtieth, thirty-first
"""


def words(text: str) -> list[str]:
    return " ".join(text.split()).split(", ")


NUMBERS = {"en": words(ENGLISH), "it": words(ITALIAN), "es": words(SPANISH)}
MONTHS = {
    "en": "January February March April May June July August September October November December",
    "it": "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre "
    "dicembre",
    "es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre "
    "diciembre",
}
DAYS = {
    "en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday",
    "it": "lunedì martedì mercoledì giovedì venerdì sabato domenica",
    "es": "lunes martes miércoles jueves viernes sábado domingo",
}


def say(query: str, language: str, moment: datetime, convention: Convention | None = None) -> str:
    return spoken(convention).answer(query, language, moment)


def at(text: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-29T{text}")


TIMES = [
    ("00:00", "It's midnight.", "È mezzanotte.", "Es medianoche."),
    ("00:01", "It's one minute past midnight.", "È mezzanotte e un minuto.", "Son las doce y un minuto."),
    ("00:05", "It's five past midnight.", "È mezzanotte e cinque.", "Son las doce y cinco."),
    ("00:21", "It's twelve twenty-one.", "È mezzanotte e ventuno.", "Son las doce y veintiuno."),
    ("00:30", "It's half past midnight.", "È mezzanotte e mezza.", "Son las doce y media."),
    ("00:45", "It's a quarter to one.", "È l'una meno un quarto.", "Es la una menos cuarto."),
    ("01:00", "It's one o'clock.", "È l'una.", "Es la una."),
    ("01:01", "It's one minute past one.", "È l'una e un minuto.", "Es la una y un minuto."),
    ("01:30", "It's half past one.", "È l'una e mezza.", "Es la una y media."),
    ("01:35", "It's twenty-five to two.", "Sono le due meno venticinque.", "Son las dos menos veinticinco."),
    ("08:00", "It's eight o'clock.", "Sono le otto.", "Son las ocho."),
    ("11:45", "It's a quarter to twelve.", "È mezzogiorno meno un quarto.", "Son las doce menos cuarto."),
    ("11:59", "It's eleven fifty-nine.", "Sono le undici e cinquantanove.", "Son las once y cincuenta y nueve."),
    ("12:00", "It's noon.", "È mezzogiorno.", "Es mediodía."),
    ("12:05", "It's five past twelve.", "È mezzogiorno e cinque.", "Son las doce y cinco."),
    ("12:30", "It's half past twelve.", "È mezzogiorno e mezza.", "Son las doce y media."),
    ("12:45", "It's a quarter to one.", "È l'una meno un quarto.", "Es la una menos cuarto."),
    ("13:00", "It's one o'clock.", "È l'una.", "Es la una."),
    ("13:40", "It's twenty to two.", "Sono le due meno venti.", "Son las dos menos veinte."),
    ("14:05", "It's five past two.", "Sono le due e cinque.", "Son las dos y cinco."),
    ("14:07", "It's seven minutes past two.", "Sono le due e sette.", "Son las dos y siete."),
    ("14:15", "It's a quarter past two.", "Sono le due e un quarto.", "Son las dos y cuarto."),
    ("14:21", "It's two twenty-one.", "Sono le due e ventuno.", "Son las dos y veintiuno."),
    ("14:35", "It's twenty-five to three.", "Sono le tre meno venticinque.", "Son las tres menos veinticinco."),
    ("14:37", "It's two thirty-seven.", "Sono le due e trentasette.", "Son las dos y treinta y siete."),
    ("14:45", "It's a quarter to three.", "Sono le tre meno un quarto.", "Son las tres menos cuarto."),
    ("14:59", "It's two fifty-nine.", "Sono le due e cinquantanove.", "Son las dos y cincuenta y nueve."),
    ("23:45", "It's a quarter to twelve.", "È mezzanotte meno un quarto.", "Son las doce menos cuarto."),
    ("23:59", "It's eleven fifty-nine.", "Sono le undici e cinquantanove.", "Son las once y cincuenta y nueve."),
]  # fmt: skip


@pytest.mark.parametrize(("time", "english", "italian", "spanish"), TIMES)
def test_times(time: str, english: str, italian: str, spanish: str) -> None:
    assert [say("time", code, at(time)) for code in ("en", "it", "es")] == [
        english,
        italian,
        spanish,
    ]


@pytest.mark.parametrize(
    ("time", "english", "italian", "spanish"),
    [
        ("14:35", "two thirty-five", "Sono le due e trentacinque", "Son las dos y treinta y cinco"),
        ("12:45", "twelve forty-five", "È mezzogiorno e quarantacinque", "Son las doce y cuarenta y cinco"),
        ("14:30", "half past two", "Sono le due e mezza", "Son las dos y media"),
    ],
)  # fmt: skip
def test_convention_without_counting_back(
    time: str, english: str, italian: str, spanish: str
) -> None:
    convention = Convention(count_back=False)
    assert [say("time", code, at(time), convention) for code in ("en", "it", "es")] == [
        f"It's {english}.",
        f"{italian}.",
        f"{spanish}.",
    ]


@pytest.mark.parametrize(
    ("language", "cardinal"),
    [("en", en_gb.cardinal), ("it", it_it.cardinal), ("es", es_es.cardinal)],
)
def test_numbers(language: str, cardinal: Callable[[int], str]) -> None:
    assert [cardinal(number) for number in range(60)] == NUMBERS[language]


# A listener: understands sentences without knowing how they are made.


def hours(language: str, text: str) -> set[int]:
    numbers = NUMBERS[language]
    names = {
        "en": {"midnight": {0}, "noon": {12}},
        "it": {"È mezzanotte": {0}, "È mezzogiorno": {12}, "È l'una": {1, 13}},
        "es": {"Es medianoche": {0}, "Es mediodía": {12}, "Es la una": {1, 13}},
    }[language]
    start, first = {"en": ("", 1), "it": ("Sono le ", 2), "es": ("Son las ", 2)}[language]
    last = 11 if language == "it" else 12
    names |= {
        start + numbers[hour]: {hour % 24, (hour + 12) % 24} for hour in range(first, last + 1)
    }
    return names[text]


def minutes(language: str, text: str) -> int:
    special = {
        "en": {"a quarter": 15, "half": 30, "one minute": 1},
        "it": {"un quarto": 15, "mezza": 30, "un minuto": 1},
        "es": {"cuarto": 15, "media": 30, "un minuto": 1},
    }[language]
    return special.get(text) or NUMBERS[language].index(text.removesuffix(" minutes"))


def understand(language: str, sentence: str) -> set[int]:
    """The minutes of the day that a sentence may mean."""
    text = sentence.removesuffix(".").removeprefix("It's ")
    minute, sign = 0, 1
    if language == "en":
        if " to " in text:
            before, _, hour = text.partition(" to ")
            minute, sign = minutes("en", before), -1
        elif " past " in text:
            before, _, hour = text.partition(" past ")
            minute = minutes("en", before)
        else:
            hour, _, after = text.removesuffix(" o'clock").partition(" ")
            minute = minutes("en", after) if after else 0
    else:
        plus, minus = {"it": (" e ", " meno "), "es": (" y ", " menos ")}[language]
        sign = -1 if minus in text else 1
        hour, _, after = text.partition(minus if sign < 0 else plus)
        minute = minutes(language, after) if after else 0
    return {(h * 60 + sign * minute) % 1440 for h in hours(language, hour)}


@pytest.mark.parametrize("count_back", [True, False])
@pytest.mark.parametrize("language", ["en", "it", "es"])
def test_every_minute_is_understood(language: str, count_back: bool) -> None:
    convention = Convention(count_back)
    for minute in range(1440):
        moment = at("00:00") + timedelta(minutes=minute)
        sentence = say("time", language, moment, convention)
        understood = understand(language, sentence)
        assert minute in understood, sentence
        assert understood <= {minute, (minute + 720) % 1440}, sentence


@pytest.mark.parametrize(
    ("day", "english", "italian", "spanish"),
    [
        ("2027-01-01", "Friday, the first of January", "venerdì primo gennaio", "viernes, uno de enero"),
        ("2026-03-08", "Sunday, the eighth of March", "domenica otto marzo", "domingo, ocho de marzo"),
        ("2028-02-29", "Tuesday, the twenty-ninth of February", "martedì ventinove febbraio", "martes, veintinueve de febrero"),
        ("2026-03-01", "Sunday, the first of March", "domenica primo marzo", "domingo, uno de marzo"),
        ("2026-08-21", "Friday, the twenty-first of August", "venerdì ventuno agosto", "viernes, veintiuno de agosto"),
        ("2026-12-31", "Thursday, the thirty-first of December", "giovedì trentuno dicembre", "jueves, treinta y uno de diciembre"),
    ],
)  # fmt: skip
def test_dates(day: str, english: str, italian: str, spanish: str) -> None:
    moment = datetime.fromisoformat(day)
    assert say("date", "en", moment) == f"Today is {english}."
    assert say("date", "it", moment) == f"Oggi è {italian}."
    assert say("date", "es", moment) == f"Hoy es {spanish}."


def test_every_day_of_a_leap_year() -> None:
    ordinals = words(ORDINALS)
    days = [datetime(2028, 1, 1) + timedelta(days=offset) for offset in range(366)]
    assert days[-1].date() == date(2028, 12, 31)
    for moment in days:
        day = {code: names.split()[moment.weekday()] for code, names in DAYS.items()}
        month = {code: names.split()[moment.month - 1] for code, names in MONTHS.items()}
        italian = "primo" if moment.day == 1 else NUMBERS["it"][moment.day]
        spanish = NUMBERS["es"][moment.day]
        expected = {
            "en": f"Today is {day['en']}, the {ordinals[moment.day - 1]} of {month['en']}.",
            "it": f"Oggi è {day['it']} {italian} {month['it']}.",
            "es": f"Hoy es {day['es']}, {spanish} de {month['es']}.",
        }
        assert {code: say("date", code, moment) for code in expected} == expected


def test_weekdays() -> None:
    moment = datetime(2026, 12, 29)
    assert say("weekday", "en", moment) == "Today is Tuesday."
    assert say("weekday", "it", moment) == "Oggi è martedì."
    assert say("weekday", "es", moment) == "Hoy es martes."


async def execute(skill: DateTimeSkill, query: str, language: str) -> SkillResult:
    run = RunContext(
        *(RunId("r"), ConversationId("c"), ClientId("t"), LOCAL_USER, "", ()),
        response_language=language,
    )
    return await skill.execute({"query": query}, run)


@pytest.mark.parametrize(
    ("utc", "query", "expected"),
    [
        # Clocks go forward on 29 March 2026 and back on 25 October 2026, at 01:00 UTC.
        ((2026, 3, 29, 0, 59), "time", "È l'una e cinquantanove."),
        ((2026, 3, 29, 1, 0), "time", "Sono le tre."),
        ((2026, 10, 25, 0, 59), "time", "Sono le due e cinquantanove."),
        ((2026, 10, 25, 1, 0), "time", "Sono le due."),
        # Already the next day, month and year in Luxembourg.
        ((2026, 12, 31, 22, 59), "date", "Oggi è giovedì trentuno dicembre."),
        ((2026, 12, 31, 23, 0), "date", "Oggi è venerdì primo gennaio."),
        ((2026, 12, 31, 23, 0), "time", "È mezzanotte."),
    ],
)
async def test_configured_timezone(utc: tuple[int, ...], query: str, expected: str) -> None:
    now = datetime(*utc, tzinfo=UTC)  # type: ignore[arg-type,misc]
    skill = DateTimeSkill(ZoneInfo("Europe/Luxembourg"), lambda: now)
    assert (await execute(skill, query, "it")).spoken_text == expected


def test_unknown_language_and_query() -> None:
    with pytest.raises(ValueError, match="unknown language"):
        say("time", "pt", at("12:00"))
    with pytest.raises(ValueError, match="unknown query"):
        say("year", "en", at("12:00"))


async def test_both_wordings_come_from_one_reading_of_the_clock() -> None:
    # Each reading would give another minute.
    readings = [datetime(2026, 12, 29, 14, minute, tzinfo=UTC) for minute in (59, 58, 57)]
    skill = DateTimeSkill(UTC, readings.pop)
    result = await execute(skill, "time", "it")
    assert len(readings) == 2
    assert result == SkillResult("Sono le 14:57.", "it", "Sono le due e cinquantasette.")


@pytest.mark.parametrize("language", ["en", "it", "es"])
async def test_both_wordings_mean_the_same_minute(language: str) -> None:
    for minute in range(1440):
        now = datetime(2026, 12, 29, tzinfo=UTC) + timedelta(minutes=minute)
        result = await execute(DateTimeSkill(UTC, lambda now=now: now), "time", language)
        # One o'clock is the only written time without two numbers.
        digits = [int(number) for number in re.findall(r"\d+", result.text)]
        if len(digits) < 2:
            digits = [1, *(digits or [0])]
        assert result.spoken_text is not None
        assert digits[0] * 60 + digits[1] == minute
        assert minute in understand(language, result.spoken_text)


async def test_both_wordings_use_the_language_of_the_response() -> None:
    """It is an argument, so it need not be the language of the question."""
    now = datetime(2026, 12, 29, 14, 35, tzinfo=UTC)
    question = "What time is it?"
    run = RunContext(
        *(RunId("r"), ConversationId("c"), ClientId("t"), LOCAL_USER, question, ()),
        language="en",
        response_language="it",
    )
    result = await DateTimeSkill(UTC, lambda: now).execute({"query": "time"}, run)
    assert result == SkillResult("Sono le 14:35.", "it", "Sono le tre meno venticinque.")


def test_both_wordings_have_the_same_languages() -> None:
    assert spoken().languages.keys() == WRITTEN.languages.keys()
