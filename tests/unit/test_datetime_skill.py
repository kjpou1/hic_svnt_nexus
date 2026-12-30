from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from hic_svnt_nexus.harness.context import (
    LOCAL_USER,
    ClientId,
    ConversationId,
    RunContext,
    RunId,
    RunRequest,
)
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.events import RunCompleted
from hic_svnt_nexus.harness.router import PhraseRouter, RouteDecision
from hic_svnt_nexus.harness.skill import SkillCall
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.registry import SkillRegistry

LUXEMBOURG = ZoneInfo("Europe/Luxembourg")


def context(text: str = "", response_language: str | None = None) -> RunContext:
    return RunContext(
        RunId("run"),
        ConversationId("conversation"),
        ClientId("test"),
        LOCAL_USER,
        text,
        (),
        response_language=response_language,
    )


def skill_at(*utc: int) -> DateTimeSkill:
    now = datetime(*utc, tzinfo=UTC)  # type: ignore[arg-type,misc]
    return DateTimeSkill(LUXEMBOURG, lambda: now)


@pytest.mark.parametrize(
    ("utc", "query", "expected"),
    [
        ((2026, 12, 26, 13, 5), "time", "It is 14:05."),
        ((2026, 7, 1, 7, 5), "time", "It is 09:05."),
        # Clocks go forward on 29 March 2026 and back on 25 October 2026, at 01:00 UTC.
        ((2026, 3, 29, 0, 59), "time", "It is 01:59."),
        ((2026, 3, 29, 1, 0), "time", "It is 03:00."),
        ((2026, 10, 25, 0, 59), "time", "It is 02:59."),
        ((2026, 10, 25, 1, 0), "time", "It is 02:00."),
        # Already the next day in Luxembourg.
        ((2026, 12, 31, 23, 30), "date", "Today is Friday, 1 January 2027."),
        ((2026, 12, 31, 23, 30), "weekday", "Today is Friday."),
    ],
)
async def test_answers_in_the_configured_timezone(
    utc: tuple[int, ...], query: str, expected: str
) -> None:
    assert (await skill_at(*utc).execute({"query": query}, context())).text == expected


async def ask(language: str, query: str, *utc: int) -> str:
    result = await skill_at(*utc).execute({"query": query}, context("", language))
    assert result.language == language
    return result.text


@pytest.mark.parametrize(
    ("utc", "italian", "spanish"),
    [
        ((2026, 12, 26, 13, 5), "Sono le 14:05.", "Son las 14:05."),
        ((2026, 12, 26, 0, 0), "È l'una.", "Es la una."),
        ((2026, 12, 26, 0, 5), "È l'una e 5.", "Es la una y 5."),
        ((2026, 12, 26, 12, 5), "Sono le 13:05.", "Son las 13:05."),
        ((2026, 12, 26, 1, 0), "Sono le 02:00.", "Son las 02:00."),
    ],
)
async def test_time_in_other_languages(utc: tuple[int, ...], italian: str, spanish: str) -> None:
    assert await ask("it", "time", *utc) == italian
    assert await ask("es", "time", *utc) == spanish


async def test_every_day_in_other_languages() -> None:
    italian = [await ask("it", "weekday", 2026, 6, day, 12) for day in range(1, 8)]
    assert " ".join(italian) == (
        "Oggi è lunedì. Oggi è martedì. Oggi è mercoledì. Oggi è giovedì. "
        "Oggi è venerdì. Oggi è sabato. Oggi è domenica."
    )
    spanish = [await ask("es", "weekday", 2026, 6, day, 12) for day in range(1, 8)]
    assert " ".join(spanish) == (
        "Hoy es lunes. Hoy es martes. Hoy es miércoles. Hoy es jueves. "
        "Hoy es viernes. Hoy es sábado. Hoy es domingo."
    )


async def test_every_month_in_other_languages() -> None:
    italian = [(await ask("it", "date", 2026, m, 2, 12)).split()[-2] for m in range(1, 13)]
    assert italian == [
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
    ]
    spanish = [(await ask("es", "date", 2026, m, 2, 12)).split()[-3] for m in range(1, 13)]
    assert spanish == [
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
    ]
    assert await ask("it", "date", 2026, 6, 1, 12) == "Oggi è lunedì primo giugno 2026."
    assert await ask("es", "date", 2026, 6, 1, 12) == "Hoy es lunes, 1 de junio de 2026."


async def test_rejects_unknown_language() -> None:
    with pytest.raises(ValueError, match="unknown language"):
        await ask("fr", "time", 2026, 1, 1)


async def test_rejects_unknown_query() -> None:
    with pytest.raises(ValueError, match="unknown query"):
        await skill_at(2026, 1, 1).execute({}, context())


@pytest.mark.parametrize(
    ("text", "query"),
    [
        ("What time is it?", "time"),
        ("  what TIME is it right now  ", "time"),
        ("What's the time?", "time"),
        ("What\u2019s the time?", "time"),
        ("Could you please tell me the time?", "time"),
        ("Can you tell me what time it is, please?", "time"),
        ("What is the current time?", "time"),
        ("What's the date today?", "date"),
        ("What is today's date?", "date"),
        ("What date is it?", "date"),
        ("What day is it?", "weekday"),
        ("What day of the week is it today?", "weekday"),
        ("What day is today?", "weekday"),
    ],
)
async def test_routes_supported_phrases(text: str, query: str) -> None:
    call = (await PhraseRouter(PHRASES).route(context(text))).result
    assert isinstance(call, SkillCall)
    assert (call.skill, call.arguments, call.language) == ("datetime", {"query": query}, "en")


@pytest.mark.parametrize(
    ("text", "language", "query"),
    [
        ("Che ore sono?", "it", "time"),
        ("Che ora è?", "it", "time"),
        ("che ora e", "it", "time"),
        ("Per favore, dimmi che ore sono.", "it", "time"),
        ("Mi puoi dire che ore sono adesso, per favore?", "it", "time"),
        ("Puoi dirmi l'ora?", "it", "time"),
        ("Che data è oggi?", "it", "date"),
        ("Qual è la data di oggi?", "it", "date"),
        ("Quanti ne abbiamo oggi?", "it", "date"),
        ("Che giorno è oggi?", "it", "weekday"),
        ("Oggi che giorno è?", "it", "weekday"),
        ("¿Qué hora es?", "es", "time"),
        ("que hora es", "es", "time"),
        ("¿Me puedes decir qué hora es, por favor?", "es", "time"),
        ("Dime la hora.", "es", "time"),
        ("¿Qué fecha es hoy?", "es", "date"),
        ("¿A cuántos estamos?", "es", "date"),
        ("¿Qué día es hoy?", "es", "weekday"),
        ("¿Qué día de la semana es?", "es", "weekday"),
    ],
)
async def test_routes_other_languages(text: str, language: str, query: str) -> None:
    call = (await PhraseRouter(PHRASES).route(context(text))).result
    assert isinstance(call, SkillCall)
    assert (call.arguments, call.language) == ({"query": query}, language)


@pytest.mark.parametrize(
    "text",
    [
        "Che ore sono a Tokyo?",
        "Che giorno è domani?",
        "Dimmi",
        "¿Qué hora es en Madrid?",
        "¿Qué día es mañana?",
        "La hora",
        "What time is it in Tokyo?",
        "What time is it tomorrow?",
        "What time does the train leave?",
        "What's the date of Easter?",
        "What day is it tomorrow?",
        "Do you have time?",
        "Set the time to noon",
        "Tell me",
        "Quelle heure est-il ?",
        "?",
    ],
)
async def test_does_not_answer_a_different_question(text: str) -> None:
    assert await PhraseRouter(PHRASES).route(context(text)) == RouteDecision("no_match")


async def test_time_request_through_the_real_harness() -> None:
    store = InMemoryConversationStore()
    skill = skill_at(2026, 12, 26, 13, 5)
    engine = AgentEngine(PhraseRouter(PHRASES), SkillRegistry([skill]), store)
    request = RunRequest(store.create(), ClientId("test"), "What time is it?")
    async with engine.open_run(request) as stream:
        events = [event async for event in stream]
    assert [event.type for event in events] == [
        "run_started",
        "skill_started",
        "skill_finished",
        "run_completed",
    ]
    completed = events[-1]
    assert isinstance(completed, RunCompleted)
    assert completed.response.text == "It is 14:05."


def test_registry_rejects_duplicate_names() -> None:
    skill = skill_at(2026, 1, 1)
    with pytest.raises(ValueError, match="already registered: datetime"):
        SkillRegistry([skill, skill])
