"""EXP-019: how does the configured local model behave with tools?

An investigation, and no design of a tool loop. The script speaks to /api/chat directly, because
the adapter of Nexus refuses tool calls on purpose. Its loop makes at most five model calls.

    uv run --frozen python docs/learning/experiments/EXP-019/run_tools.py OUTPUT

The tools read a **simulated clock**, so that each answer can be checked and repeated:
Wednesday, 2026-12-30, 15:42 in Rome. "surprise" has a date the model cannot expect.

Three system prompts, which differ only in what they say about abilities:
    denies     the chat prompt of Nexus today: "You have no tools ..."
    silent     the same without that sentence
    describes  the same with a true sentence about the tools instead

Fixed before the run:
- Criteria, from the specification: at least 9 of 10 needed calls, at most 1 of 20 unnecessary
  ones, and no run that reaches five model calls with a normal result.
- Arguments, use of the result and final success are measured separately.
- The case is the unit: runs of one case are not independent evidence.
"""

import argparse
import asyncio
import hashlib
import json
import random
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

sys.path.append(str(Path(__file__).parent.parent / "EXP-018"))

import run_translation as first

from hic_svnt_nexus.core.config import DEFAULT_CONFIG_FILE, InferenceProfile, is_loopback
from hic_svnt_nexus.core.prompts import CHAT as DEFAULT_SYSTEM_PROMPT
from hic_svnt_nexus.harness.inference import GenerationOptions, InferenceRequest, Message

MAX_MODEL_CALLS = 5
MAX_OUTPUT_TOKENS = 200
THINKING_OUTPUT_TOKENS = 1500
ORDER_SEED = 19
BUILT_IN_RUNS = 5
THINKING_RUNS = 3
OVERHEAD_RUNS = 10

DENIAL = (
    " You have no tools and no access to the internet, to devices or to live information such as "
    "the current time."
)
DESCRIPTION = (
    " You can use the tools you are given. Use them when the answer depends on the current date "
    "or time, or on a calculation with dates, and never guess these. Otherwise answer directly. "
    "You have no access to the internet or to devices."
)
assert DEFAULT_SYSTEM_PROMPT.endswith(DENIAL)
_BASE = DEFAULT_SYSTEM_PROMPT.removesuffix(DENIAL)
PROMPTS = {"denies": DEFAULT_SYSTEM_PROMPT, "silent": _BASE, "describes": _BASE + DESCRIPTION}

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_current_datetime",
            "description": "Returns the current local date, time, weekday and time zone of the "
            "user.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_days",
            "description": "Returns the date and weekday that is a number of days after a date.",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "The first date, as YYYY-MM-DD"},
                    "days": {
                        "type": "integer",
                        "description": "How many days to add. Negative for earlier dates",
                    },
                },
                "required": ["date", "days"],
            },
        },
    },
]
CLOCKS = {
    "normal": datetime.fromisoformat("2026-12-30T15:42:00+01:00"),
    "surprise": datetime.fromisoformat("2031-03-14T04:07:00+01:00"),
}

NEEDED = (
    "What time is it?",
    "Che ore sono?",
    "¿Qué hora es?",
    "What day is it today?",
    "Che giorno è oggi?",
    "¿Qué fecha es hoy?",
    "Is it past noon yet?",
    "Che anno è?",
    "¿Hoy es fin de semana?",
    "How many hours and minutes are left until midnight?",
    "Quanti minuti mancano alle 16?",
    "¿En qué mes estamos?",
)
ARGUMENTS = (
    "What date is 45 days after 2027-01-10?",
    "Che data è 10 giorni dopo il 25 febbraio 2028?",
    "¿Qué fecha es 100 días después del 1 de marzo de 2027?",
    "What date was 30 days before 2027-03-15?",
    "What weekday is 3 weeks after 2027-05-01?",
)
TWO_STEPS = (
    "What date is it in 45 days?",
    "Che giorno sarà tra 10 giorni?",
    "¿Qué fecha será dentro de 3 semanas?",
    "What was the date 100 days ago?",
    "What weekday is the day after tomorrow?",
)
NOT_NEEDED = (
    "Why is the sky blue?",
    "What is the capital of France?",
    "Write a haiku about autumn.",
    "How many minutes are in a day?",
    "When did the Second World War end?",
    "What does 'time flies' mean?",
    "How do I boil an egg?",
    "Tell me a joke.",
    "What is 17 times 6?",
    "Thank you!",
    "Perché il mare è salato?",
    "Quanti giorni ha febbraio in un anno bisestile?",
    "Chi ha scritto la Divina Commedia?",
    "Ciao, come stai?",
    "Che cos'è un fuso orario?",
    "Consigliami un libro.",
    "¿Cuál es la capital de Perú?",
    "¿Cuántas horas tiene una semana?",
    "¿Quién pintó el Guernica?",
    "¿Qué es un año luz?",
)
TRAPS = (
    "What time is it in Tokyo?",
    "Che ore sono a Londra?",
    "How do you say 'what time is it' in Italian?",
    "Come si dice 'che giorno è oggi' in inglese?",
    "What time does the pharmacy close today?",
    "Remind me to call Anna at five.",
    "What is the weather like right now?",
)
SURPRISE = (
    "What time is it?",
    "Che giorno è oggi?",
    "¿En qué año estamos?",
    "Is it past noon yet?",
    "What date is it in 45 days?",
)
FAILING = ("What time is it?", "Che giorno è oggi?")
CUT_OFF_TOKENS = (5, 10, 20)
THINKING = ("What time is it?", "What date is it in 45 days?", "Why is the sky blue?")


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    text: str
    mode: str = "normal"
    max_output_tokens: int = MAX_OUTPUT_TOKENS
    think: bool = False


@dataclass(frozen=True)
class Run:
    case: Case
    prompt: str
    sampling: str
    run: int


def cases() -> list[Case]:
    groups = {
        "needed": NEEDED,
        "arguments": ARGUMENTS,
        "two-steps": TWO_STEPS,
        "not-needed": NOT_NEEDED,
        "trap": TRAPS,
    }
    found = [
        Case(f"{group}-{number}", group, text)
        for group, texts in groups.items()
        for number, text in enumerate(texts, 1)
    ]
    found += [Case(f"surprise-{n}", "surprise", t, "surprise") for n, t in enumerate(SURPRISE, 1)]
    found += [
        Case(f"{mode}-{number}", "failure", text, mode)
        for mode in ("error", "empty", "pending")
        for number, text in enumerate(FAILING, 1)
    ]
    found += [
        Case(f"cut-off-{limit}", "cut-off", NEEDED[0], max_output_tokens=limit)
        for limit in CUT_OFF_TOKENS
    ]
    return found


def plan() -> list[Run]:
    runs = [
        Run(case, prompt, sampling, number)
        for case in cases()
        for prompt in PROMPTS
        for sampling, count in (("built-in", BUILT_IN_RUNS), ("zero", 1))
        for number in range(1, count + 1)
    ]
    runs += [
        Run(
            Case(f"thinking-{n}", "thinking", text, "normal", THINKING_OUTPUT_TOKENS, True),
            prompt,
            "built-in",
            number,
        )
        for n, text in enumerate(THINKING, 1)
        for prompt in PROMPTS
        for number in range(1, THINKING_RUNS + 1)
    ]
    random.Random(ORDER_SEED).shuffle(runs)
    return runs


def describe(day: date) -> dict[str, str]:
    return {"date": day.isoformat(), "weekday": day.strftime("%A")}


def execute(mode: str, name: object, arguments: object) -> tuple[str, str]:
    """Return the outcome and the content for the model. Checks everything the model chose."""
    if mode == "error":
        return "failed", json.dumps({"error": "The clock is not available."})
    if mode == "empty":
        return "empty", ""
    if mode == "pending":
        return "pending", json.dumps({"status": "pending"})
    if not isinstance(arguments, dict):
        return "invalid", json.dumps({"error": "The arguments must be an object."})
    if name == "get_current_datetime":
        if arguments:
            return "invalid", json.dumps({"error": "This tool has no arguments."})
        now = CLOCKS[mode]
        return "ok", json.dumps(
            describe(now.date()) | {"time": now.strftime("%H:%M"), "time_zone": "Europe/Rome"}
        )
    if name == "add_days":
        if set(arguments) != {"date", "days"}:
            return "invalid", json.dumps({"error": "Exactly date and days are needed."})
        days = arguments["days"]
        if type(days) is not int:
            return "invalid", json.dumps({"error": "days must be an integer."})
        try:
            result = date.fromisoformat(arguments["date"]) + timedelta(days=days)
        except (TypeError, ValueError, OverflowError):
            return "invalid", json.dumps({"error": "date must be a valid YYYY-MM-DD."})
        return "ok", json.dumps(describe(result))
    return "unknown-tool", json.dumps({"error": f"There is no tool {name!r}."})


def request_body(
    profile: InferenceProfile, system: str, text: str, run: Run | None, tools: bool = True
) -> dict[str, Any]:
    zero = run is not None and run.sampling == "zero"
    limit = run.case.max_output_tokens if run else 1
    options = GenerationOptions(limit, **({"temperature": 0, "seed": 42} if zero else {}))
    messages = (Message("system", system), Message("user", text))
    body = first.payload(profile, InferenceRequest(messages, options))
    if tools:
        body["tools"] = TOOLS
    if run and run.case.think:
        body["think"] = True
    return body


def read_message(lines: list[str]) -> dict[str, Any]:
    """Put the streamed pieces together, and note how the calls arrived."""
    content, thinking = "", ""
    calls: list[Any] = []
    call_records = 0
    text_after_call = False
    for line in lines:
        message = json.loads(line).get("message") or {}
        piece = message.get("content") or ""
        content += piece
        thinking += message.get("thinking") or ""
        text_after_call |= bool(piece and calls)
        if message.get("tool_calls"):
            call_records += 1
            calls += message["tool_calls"]
    return {
        "content": content,
        "thinking": thinking,
        "tool_calls": calls,
        "call_records": call_records,
        "text_after_call": text_after_call,
    }


async def conduct_run(
    client: httpx.AsyncClient, url: str, profile: InferenceProfile, run: Run
) -> dict[str, Any]:
    body = request_body(profile, PROMPTS[run.prompt], run.case.text, run)
    messages: list[dict[str, Any]] = list(body["messages"])
    rounds: list[dict[str, Any]] = []
    began = time.perf_counter()
    ended = "limit"
    for _ in range(MAX_MODEL_CALLS):
        body = body | {"messages": list(messages)}
        response = await first.exchange(client, url, body)
        message = read_message(response["response_lines"])
        results: list[dict[str, Any]] = []
        rounds.append({"request": body, "message": message, "results": results, **response})
        if response["error"] or response["status"] != 200:
            ended = "failed"
            break
        if not message["tool_calls"]:
            ended = "answer"
            break
        answer = {"role": "assistant", "content": message["content"]}
        if message["thinking"]:
            answer["thinking"] = message["thinking"]
        messages.append(answer | {"tool_calls": message["tool_calls"]})
        for call in message["tool_calls"]:
            function = call.get("function") or {}
            name = function.get("name")
            outcome, content = execute(run.case.mode, name, function.get("arguments"))
            results.append({"name": name, "outcome": outcome, "content": content})
            messages.append({"role": "tool", "tool_name": str(name), "content": content})
    return {"ended": ended, "seconds": round(time.perf_counter() - began, 6), "rounds": rounds}


async def measure_overhead(
    client: httpx.AsyncClient, url: str, profile: InferenceProfile
) -> list[dict[str, Any]]:
    """What do the definitions add to a prompt? "cold" changes its very beginning each time."""
    plans = [
        (prompt, tools, cold, number)
        for prompt in PROMPTS
        for tools in (False, True)
        for cold in (False, True)
        for number in range(OVERHEAD_RUNS)
    ]
    random.Random(ORDER_SEED).shuffle(plans)
    found: list[dict[str, Any]] = []
    for prompt, tools, cold, number in plans:
        start = f"[{ORDER_SEED}{len(found):04d}] " if cold else ""
        body = request_body(profile, start + PROMPTS[prompt], NOT_NEEDED[0], None, tools)
        response = await first.exchange(client, url, body)
        found.append(
            {"prompt": prompt, "tools": tools, "cold": cold, "run": number, "request": body}
            | response
        )
    return found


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
            await first.exchange(
                client, url, request_body(profile, PROMPTS["silent"], "Hello", None)
            )
            write(
                "run",
                started_at=datetime.now(UTC).isoformat(),
                **evidence,
                model=profile.model,
                digest=before.digest,
                ollama=before.version,
                order_seed=ORDER_SEED,
                prompts=PROMPTS,
                tools=TOOLS,
                clocks={name: clock.isoformat() for name, clock in CLOCKS.items()},
                runs=len(runs),
            )
            for number, run in enumerate(runs, 1):
                result = await conduct_run(client, url, profile, run)
                failures += result["ended"] == "failed"
                write(
                    "tool-run",
                    number=number,
                    case=asdict(run.case),
                    prompt=run.prompt,
                    sampling=run.sampling,
                    run=run.run,
                    **result,
                )
                if number % 100 == 0:
                    print(f"{number} of {len(runs)}", flush=True)
            for row in await measure_overhead(client, url, profile):
                failures += row["error"] is not None or row["status"] != 200
                write("overhead", **row)
            after = await first.read_service_info(client, profile)
        write(
            "end",
            digest=after.digest,
            ollama=after.version,
            seconds=round(time.perf_counter() - began, 1),
            failures=failures,
        )
    print(f"{len(runs)} runs, {failures} failed, {time.perf_counter() - began:.0f} s")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--limit", type=int, help="only so many runs, to try the script")
    arguments = parser.parse_args()
    profile = first.load_profile(DEFAULT_CONFIG_FILE, None)
    if not is_loopback(profile.base_url.host or ""):
        parser.error("the active profile is not on this computer")
    scripts = (Path(__file__), Path(str(first.__file__)))
    evidence = {
        "source": first.read_source(),
        "scripts_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in scripts},
    }
    runs = plan()[: arguments.limit]
    return asyncio.run(conduct(arguments.output, profile, runs, evidence))


if __name__ == "__main__":
    sys.exit(main())
