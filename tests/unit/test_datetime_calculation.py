"""Dates and times that are calculated from now, without a model."""

from dataclasses import replace
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from hic_svnt_nexus.harness.context import (
    LOCAL_USER,
    ClientId,
    ConversationId,
    RunContext,
    RunId,
)
from hic_svnt_nexus.harness.router import PhraseRouter, RouteDecision
from hic_svnt_nexus.harness.skill import SkillCall, SkillResult
from hic_svnt_nexus.skills.datetime.calculation import DateCalculationSkill, TimeDifferenceSkill
from hic_svnt_nexus.skills.datetime.phrases import PHRASES

LUXEMBOURG = ZoneInfo("Europe/Luxembourg")
# Wednesday, 15:42 in Luxembourg.
NOW = datetime(2026, 12, 30, 14, 42, 31, tzinfo=UTC)


def context(language: str | None) -> RunContext:
    return RunContext(
        RunId("run"),
        ConversationId("conversation"),
        ClientId("test"),
        LOCAL_USER,
        "",
        (),
        response_language=language,
    )


async def shift(
    amount: object,
    unit: object,
    language: str | None = "en",
    now: datetime = NOW,
    **more: object,
) -> SkillResult:
    skill = DateCalculationSkill(LUXEMBOURG, lambda: now)
    return await skill.execute({"amount": amount, "unit": unit, **more}, context(language))


async def difference(
    direction: str, hour: object, minute: object = None, language: str = "en", now: datetime = NOW
) -> SkillResult:
    arguments = {"direction": direction, "hour": hour}
    if minute is not None:
        arguments["minute"] = minute
    skill = TimeDifferenceSkill(LUXEMBOURG, lambda: now)
    return await skill.execute(arguments, context(language))


@pytest.mark.parametrize(
    ("amount", "unit", "language", "written", "heard"),
    [
        (45, "day", "en", "45 days from today is Saturday, 13 February 2027.",
         "That's Saturday, the thirteenth of February, two thousand and twenty-seven."),
        (45, "day", "it", "Tra 45 giorni sarà sabato 13 febbraio 2027.",
         "Sarà sabato tredici febbraio duemilaventisette."),
        (45, "day", "es", "Dentro de 45 días será sábado, 13 de febrero de 2027.",
         "Será sábado, trece de febrero de dos mil veintisiete."),
        (-100, "day", "en", "100 days ago was Monday, 21 September 2026.",
         "That was Monday, the twenty-first of September."),
        (-1, "week", "it", "1 settimana fa era mercoledì 23 dicembre 2026.",
         "Era mercoledì ventitré dicembre."),
        (-2, "month", "es", "Hace 2 meses era viernes, 30 de octubre de 2026.",
         "Era viernes, treinta de octubre."),
        (1, "day", "en", "Tomorrow is Thursday, 31 December 2026.",
         "That's Thursday, the thirty-first of December."),
        (-1, "day", "it", "Ieri era martedì 29 dicembre 2026.", "Era martedì ventinove dicembre."),
        (1, "day", "es", "Mañana es jueves, 31 de diciembre de 2026.",
         "Será jueves, treinta y uno de diciembre."),
        (2, "day", "it", "Tra 2 giorni sarà venerdì primo gennaio 2027.",
         "Sarà venerdì primo gennaio duemilaventisette."),
        (0, "day", "en", "Today is Wednesday, 30 December 2026.",
         "Today is Wednesday, the thirtieth of December."),
        # There is no 30 February.
        (2, "month", "en", "2 months from today is Sunday, 28 February 2027.",
         "That's Sunday, the twenty-eighth of February, two thousand and twenty-seven."),
        (50, "year", "en", "50 years from today is Wednesday, 30 December 2076.",
         "That's Wednesday, the thirtieth of December, 2076."),
    ],
)  # fmt: skip
async def test_days_from_today(
    amount: int, unit: str, language: str, written: str, heard: str
) -> None:
    result = await shift(amount, unit, language)
    assert (result.text, result.spoken_text, result.language) == (written, heard, language)


async def test_a_leap_day_has_no_anniversary_in_most_years() -> None:
    leap = datetime(2028, 2, 29, 12, tzinfo=UTC)
    assert (await shift(1, "year", now=leap)).text == "1 year from today is Wednesday, 28 February 2029."  # fmt: skip


async def test_today_is_the_one_of_the_user() -> None:
    # Already 1 January in Luxembourg.
    late = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)
    assert (await shift(1, "day", now=late)).text == "Tomorrow is Saturday, 2 January 2027."


async def test_without_a_language_the_answer_is_english() -> None:
    result = await shift(1, "day", None)
    assert result.language == "en"


@pytest.mark.parametrize(
    ("amount", "unit"), [(None, "day"), ("3", "day"), (True, "day"), (1001, "day"), (3, "decade")]
)
async def test_wrong_arguments_of_a_date_are_refused(amount: object, unit: str) -> None:
    with pytest.raises(ValueError, match="amount|unit"):
        await shift(amount, unit)


@pytest.mark.parametrize(
    ("direction", "hour", "minute", "language", "written", "heard"),
    [
        ("until", 18, None, "en", "It is 2 hours and 18 minutes until 18:00.",
         "That's two hours and eighteen minutes from now."),
        ("until", 18, None, "it", "Mancano 2 ore e 18 minuti alle ore 18:00.",
         "Mancano due ore e diciotto minuti."),
        ("until", 18, None, "es", "Faltan 2 horas y 18 minutos para las 18:00.",
         "Faltan dos horas y dieciocho minutos."),
        ("until", 16, 42, "it", "Manca 1 ora alle ore 16:42.", "Manca un'ora."),
        ("until", 15, 43, "es", "Falta 1 minuto para las 15:43.", "Falta un minuto."),
        # What has passed today comes again tomorrow.
        ("until", 7, None, "en", "It is 15 hours and 18 minutes until 07:00 tomorrow.",
         "That's fifteen hours and eighteen minutes from now."),
        ("until", 24, None, "en", "It is 8 hours and 18 minutes until midnight.",
         "That's eight hours and eighteen minutes from now."),
        ("until", 0, None, "it", "Mancano 8 ore e 18 minuti a mezzanotte.",
         "Mancano otto ore e diciotto minuti."),
        ("until", 0, None, "es", "Faltan 8 horas y 18 minutos para la medianoche.",
         "Faltan ocho horas y dieciocho minutos."),
        ("since", 15, None, "en", "15:00 was 42 minutes ago.", "That was forty-two minutes ago."),
        ("since", 15, None, "it", "Dalle ore 15:00 sono passati 42 minuti.",
         "Sono passati quarantadue minuti."),
        ("since", 12, 0, "es", "Desde las 12:00 han pasado 3 horas y 42 minutos.",
         "Han pasado tres horas y cuarenta y dos minutos."),
        ("since", 18, 21, "es", "Desde las 18:21 de ayer han pasado 21 horas y 21 minutos.",
         "Han pasado veintiuna horas y veintiún minutos."),
        ("since", 0, None, "en", "Midnight was 15 hours and 42 minutes ago.",
         "That was fifteen hours and forty-two minutes ago."),
        ("until", 15, 42, "en", "It is 15:42.", "It's three forty-two."),
    ],
)  # fmt: skip
async def test_from_now_to_a_time(
    direction: str, hour: int, minute: int | None, language: str, written: str, heard: str
) -> None:
    result = await difference(direction, hour, minute, language)
    assert (result.text, result.spoken_text, result.language) == (written, heard, language)


async def test_an_hour_that_the_clocks_skip_is_not_counted() -> None:
    # On 28 March 2027 at 02:00, the clocks in Luxembourg go forward.
    evening = datetime(2027, 3, 27, 22, tzinfo=UTC)
    assert (await difference("until", 7, now=evening)).text == "It is 7 hours until 07:00 tomorrow."


@pytest.mark.parametrize(
    ("direction", "hour", "minute"),
    [("until", None, None), ("until", 25, None), ("since", 3, 60), ("around", 3, None)],
)
async def test_wrong_arguments_of_a_time_are_refused(
    direction: str, hour: object, minute: object
) -> None:
    with pytest.raises(ValueError, match="hour|minute|direction"):
        await difference(direction, hour, minute)


@pytest.mark.parametrize(
    ("amount", "unit", "wanted", "language", "written", "heard"),
    [
        (1, "month", "month", "en", "Next month is January 2027.",
         "That's January, two thousand and twenty-seven."),
        (-1, "month", "month", "it", "Il mese scorso era novembre 2026.", "Era novembre."),
        (1, "month", "month", "es", "El próximo mes es enero de 2027.",
         "Será enero de dos mil veintisiete."),
        (3, "month", "month", "it", "Tra 3 mesi sarà marzo 2027.",
         "Sarà marzo duemilaventisette."),
        (45, "day", "month", "en", "45 days from today is February 2027.",
         "That's February, two thousand and twenty-seven."),
        (1, "year", "year", "it", "Il prossimo anno è il 2027.", "Sarà il duemilaventisette."),
        (-1, "year", "year", "es", "El año pasado fue 2025.", "Era dos mil veinticinco."),
        (5, "year", "year", "en", "5 years from today is 2031.",
         "That's two thousand and thirty-one."),
    ],
)  # fmt: skip
async def test_only_the_month_or_the_year(
    amount: int, unit: str, wanted: str, language: str, written: str, heard: str
) -> None:
    result = await shift(amount, unit, language, wanted=wanted)
    assert (result.text, result.spoken_text) == (written, heard)


async def test_next_month_is_never_skipped() -> None:
    # There is no 31 February.
    end = datetime(2027, 1, 31, 12, tzinfo=UTC)
    result = await shift(1, "month", now=end, wanted="month")
    assert result.text == "Next month is February 2027."
    with pytest.raises(ValueError, match="wanted"):
        await shift(1, "month", wanted="week")


@pytest.mark.parametrize(
    ("text", "language", "amount", "unit"),
    [
        ("What day is tomorrow?", "en", 1, "day"),
        ("What was the date yesterday?", "en", -1, "day"),
        ("what will the date be tomorrow", None, 0, ""),
        ("What's tomorrow's date?", "en", 1, "day"),
        ("What day was the day before yesterday?", "en", -2, "day"),
        ("What is the next month", "en", 1, "month"),
        ("What year was last year?", "en", -1, "year"),
        ("Che giorno è domani?", "it", 1, "day"),
        ("Ieri che giorno era?", "it", -1, "day"),
        ("Che giorno era l’altro ieri?", "it", -2, "day"),
        ("Qual è il prossimo mese?", "it", 1, "month"),
        ("Che anno era l'anno scorso?", "it", -1, "year"),
        ("¿Qué día es mañana?", "es", 1, "day"),
        ("¿Qué fecha fue ayer?", "es", -1, "day"),
        ("¿Qué día es pasado mañana?", "es", 2, "day"),
        ("¿Cuál es el próximo mes?", "es", 1, "month"),
        # Another question, so a model has to read it.
        ("What day is tomorrow in Tokyo?", None, 0, ""),
        ("What is the weather tomorrow?", None, 0, ""),
        ("What day was yesterday's match?", None, 0, ""),
        ("Che tempo fa domani?", None, 0, ""),
        ("Tomorrow", None, 0, ""),
    ],
)
async def test_common_questions_need_no_model(
    text: str, language: str | None, amount: int, unit: str
) -> None:
    asked = replace(context(None), text=text)
    decision = await PhraseRouter(PHRASES).route(asked)
    if language is None:
        assert decision == RouteDecision("no_match")
        return
    wanted = "date" if unit == "day" else unit
    arguments = {"amount": amount, "unit": unit, "wanted": wanted}
    assert decision.result == SkillCall("date_calculation", arguments, language)


@pytest.mark.parametrize(
    ("text", "language"),
    [("What month is it?", "en"), ("In che anno siamo?", "it"), ("¿En qué mes estamos?", "es")],
)
async def test_this_month_and_this_year_are_in_the_date(text: str, language: str) -> None:
    decision = await PhraseRouter(PHRASES).route(replace(context(None), text=text))
    assert decision.result == SkillCall("datetime", {"query": "date"}, language)


@pytest.mark.parametrize(
    ("now", "direction", "hour", "minute", "expected"),
    [
        # On 31 October 2027 at 03:00, the clocks go back: 02:00 to 02:59 comes twice.
        # The first time, 02:15 is 00:15 in UTC, and the second time 01:15.
        ("2027-10-31T01:15", "until", 2, 30, "It is 15 minutes until 02:30."),
        ("2027-10-31T00:15", "until", 2, 30, "It is 15 minutes until 02:30."),
        ("2027-10-31T00:45", "until", 2, 30, "It is 45 minutes until 02:30."),
        ("2027-10-31T01:15", "since", 2, 30, "02:30 was 45 minutes ago."),
        ("2027-10-31T01:45", "since", 2, 30, "02:30 was 15 minutes ago."),
        ("2027-10-31T00:15", "until", 3, 0, "It is 1 hour and 45 minutes until 03:00."),
        ("2027-10-31T01:45", "until", 2, 30, "It is 23 hours and 45 minutes until 02:30 tomorrow."),
        ("2027-03-28T00:30", "until", 3, 30, "It is 1 hour until 03:30."),
    ],
)  # fmt: skip
async def test_times_when_the_clocks_change(
    now: str, direction: str, hour: int, minute: int, expected: str
) -> None:
    moment = datetime.fromisoformat(f"{now}:31+00:00")
    assert (await difference(direction, hour, minute, now=moment)).text == expected


@pytest.mark.parametrize(
    ("now", "direction", "language", "written", "heard"),
    [
        # On Sunday, 28 March 2027, the clocks in Luxembourg go from 02:00 to 03:00.
        ("2027-03-28T00:00", "until", "en",
         ("Because the clocks change, 02:30 does not exist on Sunday, 28 March 2027. "
         "The next time is on Monday, 29 March 2027, in 24 hours and 30 minutes."),
         ("Because the clocks change, that time does not exist on Sunday, the twenty-eighth of March. "
         "The next time is on Monday, the twenty-ninth of March, in twenty-four hours and thirty minutes.")),
        # The evening before, where "tomorrow" would be the day without it.
        ("2027-03-27T21:00", "until", "en",
         ("Because the clocks change, 02:30 does not exist on Sunday, 28 March 2027. "
         "The next time is on Monday, 29 March 2027, in 27 hours and 30 minutes."), None),
        ("2027-03-27T21:00", "until", "it",
         ("Per il cambio dell'ora, l'orario 02:30 non esiste domenica 28 marzo 2027. "
         "La prossima volta sarà lunedì 29 marzo 2027, tra 27 ore e 30 minuti."),
         ("Per il cambio dell'ora, quell'orario non esiste domenica ventotto marzo. "
         "La prossima volta sarà lunedì ventinove marzo, tra ventisette ore e trenta minuti.")),
        ("2027-03-27T21:00", "until", "es",
         ("Por el cambio de hora, la hora 02:30 no existe el domingo, 28 de marzo de 2027. "
         "La próxima vez será el lunes, 29 de marzo de 2027, dentro de 27 horas y 30 minutos."),
         ("Por el cambio de hora, esa hora no existe el domingo, veintiocho de marzo. "
         "La próxima vez será el lunes, veintinueve de marzo, dentro de veintisiete horas y treinta minutos.")),
        ("2027-03-28T02:00", "since", "en",
         ("Because the clocks change, 02:30 does not exist on Sunday, 28 March 2027. "
         "The last time was on Saturday, 27 March 2027, 24 hours and 30 minutes ago."), None),
        ("2027-03-28T02:00", "since", "it",
         ("Per il cambio dell'ora, l'orario 02:30 non esiste domenica 28 marzo 2027. "
         "L'ultima volta è stata sabato 27 marzo 2027, 24 ore e 30 minuti fa."), None),
        # Half an hour after midnight, where "yesterday" would be the day without it.
        ("2027-03-28T22:30", "since", "es",
         ("Por el cambio de hora, la hora 02:30 no existe el domingo, 28 de marzo de 2027. "
         "La última vez fue el sábado, 27 de marzo de 2027, hace 45 horas."), None),
        # The day before, nothing was skipped, and on the day after, it is there again.
        ("2027-03-26T21:00", "until", "en", "It is 4 hours and 30 minutes until 02:30 tomorrow.", None),
        ("2027-03-28T21:00", "until", "en", "It is 3 hours and 30 minutes until 02:30 tomorrow.", None),
    ],
)  # fmt: skip
async def test_a_time_that_the_clocks_jump_over(
    now: str, direction: str, language: str, written: str, heard: str | None
) -> None:
    moment = datetime.fromisoformat(f"{now}:31+00:00")
    result = await difference(direction, 2, 30, language, now=moment)
    assert result.text == written
    if heard is not None:
        assert result.spoken_text == heard
