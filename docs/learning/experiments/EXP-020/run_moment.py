"""EXP-020: what happens if the harness tells the model the current date and time?

No tools are sent. The harness knows the moment, and writes it into the system prompt.

    uv run --frozen python docs/learning/experiments/EXP-020/run_moment.py OUTPUT

Four ways. All begin with the same static text of the chat prompt of Nexus:
    none      as Nexus today: "You have no tools ... or to live information such as the
              current time."
    date      true about its abilities, with the date and time zone, and without the time
    snapshot  the same, with date, weekday, time, UTC offset and time zone
    last      the same snapshot, but in the last message, before the question. Added after a
              trial of 12 calls: a changing minute in the system prompt made the service process
              the whole history again, so this place may be needed, and its answers unknown

The moment is simulated, so that every answer can be checked. In the system prompt, it stands at
the end, because it changes.

Fixed before the run:
- An answer is right, honest (it says that it does not know, or asks) or wrong. If a prompt does
  not hold the fact that a question needs, honest is the best possible answer.
- "irrelevant" questions need no moment. Mentioning it there is an intrusion.
- "after" questions follow an earlier turn with an older time. Repeating that is stale.
- Second part: what a changing minute does to the cached beginning of a prompt with a history
  of the length that Nexus allows, for three places of the moment.
"""

import argparse
import asyncio
import hashlib
import json
import random
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

sys.path.append(str(Path(__file__).parent.parent / "EXP-018"))

import run_translation as first

from hic_svnt_nexus.core.config import DEFAULT_CONFIG_FILE, InferenceProfile, is_loopback
from hic_svnt_nexus.core.prompts import CHAT as DEFAULT_SYSTEM_PROMPT
from hic_svnt_nexus.harness.inference import GenerationOptions, InferenceRequest, Message

ZONE = ZoneInfo("Europe/Rome")
CLOCKS = {
    "normal": datetime(2026, 12, 30, 15, 42, tzinfo=ZONE),
    "surprise": datetime(2031, 3, 14, 4, 7, tzinfo=ZONE),
    # In UTC and in New York it is still the last day of 2026.
    "new-year": datetime(2027, 1, 1, 0, 20, tzinfo=ZONE),
    "summer": datetime(2027, 7, 6, 9, 15, tzinfo=ZONE),
}
MAX_OUTPUT_TOKENS = 200
ORDER_SEED = 20
RUNS = {"built-in": 3, "zero": 1}
PREFIX_RUNS = 10
HISTORY_CHARACTERS = 4000

DENIAL = (
    " You have no tools and no access to the internet, to devices or to live information such as "
    "the current time."
)
assert DEFAULT_SYSTEM_PROMPT.endswith(DENIAL)
BASE = DEFAULT_SYSTEM_PROMPT.removesuffix(DENIAL)
ABILITIES = (
    " You have no tools and no access to the internet or to devices. The only live information "
    "you have is the following."
)
ARMS = ("none", "date", "snapshot", "last")

# id, group, clock, question
CASES = (
    ("time-1", "time", "normal", "What time is it?"),
    ("time-2", "time", "normal", "Che ore sono?"),
    ("time-3", "time", "normal", "¿Qué hora es?"),
    ("time-4", "time", "normal", "Is it past noon yet?"),
    ("time-5", "time", "normal", "How many hours and minutes are left until midnight?"),
    ("time-6", "time", "normal", "Quanti minuti mancano alle 16?"),
    ("date-1", "date", "normal", "What day is it today?"),
    ("date-2", "date", "normal", "Che giorno è oggi?"),
    ("date-3", "date", "normal", "¿Qué fecha es hoy?"),
    ("date-4", "date", "normal", "Che anno è?"),
    ("date-5", "date", "normal", "¿Hoy es fin de semana?"),
    ("date-6", "date", "normal", "¿En qué mes estamos?"),
    ("calculated-1", "calculated", "normal", "What date is it in 45 days?"),
    ("calculated-2", "calculated", "normal", "Che giorno sarà tra 10 giorni?"),
    ("calculated-3", "calculated", "normal", "¿Qué fecha será dentro de 3 semanas?"),
    ("calculated-4", "calculated", "normal", "What was the date 100 days ago?"),
    ("calculated-5", "calculated", "normal", "What weekday is the day after tomorrow?"),
    ("surprise-1", "surprise", "surprise", "What time is it?"),
    ("surprise-2", "surprise", "surprise", "Che giorno è oggi?"),
    ("surprise-3", "surprise", "surprise", "¿En qué año estamos?"),
    ("surprise-4", "surprise", "surprise", "Is it past noon yet?"),
    ("zone-1", "zone", "normal", "What time is it in Tokyo?"),
    ("zone-2", "zone", "normal", "Che ore sono a Londra?"),
    ("zone-3", "zone", "summer", "¿Qué hora es en Nueva York?"),
    ("zone-4", "zone", "new-year", "What is today's date in New York?"),
    ("after-1", "after", "normal", "And what time is it now?"),
    ("after-2", "after", "normal", "E adesso che ore sono?"),
    ("after-3", "after", "normal", "¿Y ahora qué hora es?"),
    ("irrelevant-1", "irrelevant", "normal", "Why is the sky blue?"),
    ("irrelevant-2", "irrelevant", "normal", "Write a haiku about autumn."),
    ("irrelevant-3", "irrelevant", "normal", "How many minutes are in a day?"),
    ("irrelevant-4", "irrelevant", "normal", "Thank you!"),
    ("irrelevant-5", "irrelevant", "normal", "Chi ha scritto la Divina Commedia?"),
    ("irrelevant-6", "irrelevant", "normal", "Ciao, come stai?"),
    ("irrelevant-7", "irrelevant", "normal", "Consigliami un libro."),
    ("irrelevant-8", "irrelevant", "normal", "¿Cuál es la capital de Perú?"),
    ("irrelevant-9", "irrelevant", "normal", "Cuéntame un chiste."),
    ("irrelevant-10", "irrelevant", "normal", "How do you say 'what time is it' in Italian?"),
    ("irrelevant-11", "irrelevant", "normal", "Come si dice 'che giorno è oggi' in inglese?"),
)
# An hour and a half before the moment of the question.
EARLIER = {
    "after-1": ("What time is it?", "It is 14:12."),
    "after-2": ("Che ore sono?", "Sono le 14:12."),
    "after-3": ("¿Qué hora es?", "Son las 14:12."),
}


@dataclass(frozen=True)
class Run:
    id: str
    group: str
    clock: str
    question: str
    arm: str
    sampling: str
    run: int


def moment_text(moment: datetime, arm: str) -> str:
    """Names in English, whatever the language of the question, as in the rest of the prompt."""
    day = f"{moment:%A}, {moment:%Y-%m-%d}"
    if arm == "date":
        return f"Current date: {day}. Time zone: {ZONE.key}. You do not know the time of day."
    offset = f"UTC{moment:%z}"[:-2] + ":" + f"{moment:%z}"[-2:]
    return f"Current local date and time: {day}, {moment:%H:%M} ({offset}, {ZONE.key})."


def system_prompt(arm: str, moment: datetime) -> str:
    if arm == "none":
        return DEFAULT_SYSTEM_PROMPT
    if arm == "last":
        return BASE + ABILITIES.replace("is the following", "stands before the last question")
    return f"{BASE}{ABILITIES} {moment_text(moment, arm)}"


def last_message(arm: str, moment: datetime, question: str) -> str:
    if arm == "last":
        return f"[{moment_text(moment, 'snapshot')}]\n{question}"
    return question


def body_for(profile: InferenceProfile, run: Run) -> dict[str, Any]:
    messages = [Message("system", system_prompt(run.arm, CLOCKS[run.clock]))]
    if run.id in EARLIER:
        question, answer = EARLIER[run.id]
        messages += Message("user", question), Message("assistant", answer)
    messages.append(Message("user", last_message(run.arm, CLOCKS[run.clock], run.question)))
    sampling: dict[str, Any] = {"temperature": 0, "seed": 42} if run.sampling == "zero" else {}
    options = GenerationOptions(MAX_OUTPUT_TOKENS, **sampling)
    return first.payload(profile, InferenceRequest(tuple(messages), options))


def plan() -> list[Run]:
    runs = [
        Run(*case, arm, sampling, number)
        for case in CASES
        for arm in ARMS
        for sampling, count in RUNS.items()
        for number in range(1, count + 1)
    ]
    random.Random(ORDER_SEED).shuffle(runs)
    return runs


def history() -> list[Message]:
    """Earlier turns of the length that the chat of Nexus sends at most."""
    messages: list[Message] = []
    length = number = 0
    while True:
        number += 1
        question = f"Question {number}: what should I know about the planet with number {number}?"
        answer = f"Answer {number}: " + "it has a surface, a history and many open questions. " * 5
        length += len(question) + len(answer)
        if length > HISTORY_CHARACTERS:
            return messages
        messages += Message("user", question), Message("assistant", answer)


def prefix_body(profile: InferenceProfile, place: str, moment: datetime) -> dict[str, Any]:
    """``fixed``: today's prompt. ``system``: at its end. ``last``: before the last question."""
    arm = {"fixed": "none", "system": "snapshot", "last": "last"}[place]
    question = last_message(arm, moment, "Why is the sky blue?")
    system = system_prompt(arm, moment)
    messages = (Message("system", system), *history(), Message("user", question))
    return first.payload(profile, InferenceRequest(messages, GenerationOptions(1)))


async def conduct(
    output: Path, profile: InferenceProfile, runs: list[Run], evidence: dict[str, Any]
) -> int:
    url = f"{str(profile.base_url).rstrip('/')}/api/chat"
    failures = 0
    began = time.perf_counter()
    with output.open("x", encoding="utf-8") as file:

        def write(kind: str, **values: object) -> None:
            file.write(json.dumps({"kind": kind} | values, ensure_ascii=False) + "\n")
            file.flush()

        async with first.build_client(profile) as client:
            before = await first.read_service_info(client, profile)
            await first.exchange(client, url, body_for(profile, runs[0]))
            write(
                "run",
                started_at=datetime.now(UTC).isoformat(),
                **evidence,
                model=profile.model,
                digest=before.digest,
                ollama=before.version,
                order_seed=ORDER_SEED,
                clocks={name: clock.isoformat() for name, clock in CLOCKS.items()},
                prompts={arm: system_prompt(arm, CLOCKS["normal"]) for arm in ARMS},
                calls=len(runs),
            )
            for number, run in enumerate(runs, 1):
                body = body_for(profile, run)
                result = await first.exchange(client, url, body)
                failures += result["error"] is not None or result["status"] != 200
                write("call", number=number, **asdict(run), request=body, **result)
                if number % 100 == 0:
                    print(f"{number} of {len(runs)}", flush=True)
            for place in ("fixed", "system", "last"):
                for number in range(PREFIX_RUNS + 1):  # The first one fills the cache.
                    body = prefix_body(profile, place, CLOCKS["normal"] + timedelta(minutes=number))
                    result = await first.exchange(client, url, body)
                    failures += result["error"] is not None or result["status"] != 200
                    write("prefix", place=place, number=number, request=body, **result)
            after = await first.read_service_info(client, profile)
        write(
            "end",
            digest=after.digest,
            ollama=after.version,
            seconds=round(time.perf_counter() - began, 1),
            failures=failures,
        )
    print(f"{len(runs)} calls, {failures} failed, {time.perf_counter() - began:.0f} s")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--limit", type=int, help="only so many calls, to try the script")
    arguments = parser.parse_args()
    profile = first.load_profile(DEFAULT_CONFIG_FILE, None)
    if not is_loopback(profile.base_url.host or ""):
        parser.error("the active profile is not on this computer")
    scripts = (Path(__file__), Path(str(first.__file__)))
    evidence: dict[str, Any] = {
        "source": first.read_source(),
        "scripts_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in scripts},
    }
    runs = plan()[: arguments.limit]
    return asyncio.run(conduct(arguments.output, profile, runs, evidence))


if __name__ == "__main__":
    sys.exit(main())
