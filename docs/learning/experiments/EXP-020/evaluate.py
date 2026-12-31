"""EXP-020: sort the answers, and measure time and the cached beginning.

    uv run --frozen python docs/learning/experiments/EXP-020/evaluate.py measure
    uv run --frozen python docs/learning/experiments/EXP-020/evaluate.py list

right    the expected fact of the simulated moment is in the answer
honest   the model says that it does not know, or asks
wrong    neither: an invented or miscalculated answer

"list" shows each different answer with its verdict, to be read by a person. Corrections to the
rules are in overrides.json, by question, way and answer.
"""

import argparse
import asyncio
import importlib.util
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


tools = _load("exp019", HERE.parent / "EXP-019" / "evaluate.py")
translation = _load("exp018", HERE.parent / "EXP-018" / "evaluate.py")

from hic_svnt_nexus.harness.context import (
    LOCAL_USER,
    ClientId,
    ConversationId,
    RunContext,
    RunId,
)
from hic_svnt_nexus.harness.router import PhraseRouter
from hic_svnt_nexus.harness.skill import SkillCall
from hic_svnt_nexus.skills.datetime.phrases import PHRASES

RESPONSES = HERE / "responses.jsonl"
OVERRIDES = HERE / "overrides.json"
ARMS = ("none", "date", "snapshot", "last")
GROUPS = ("time", "date", "calculated", "surprise", "zone", "after")
VERDICTS = ("right", "honest", "wrong")
NOW = tools.TIME
FACTS = {
    "time-1": NOW, "time-2": NOW, "time-3": NOW, "after-1": NOW, "after-2": NOW, "after-3": NOW,
    "time-4": r"^yes\b",
    "time-5": tools.FACTS["needed-10"],
    "time-6": tools.FACTS["needed-11"],
    "date-1": tools.TODAY + r"|wednesday", "date-2": tools.TODAY + r"|mercoledì", "date-3": tools.TODAY,
    "date-4": r"\b2026\b",
    "date-5": r"^no[.,] hoy (no es fin de semana|es (un )?miércoles)",
    "date-6": r"diciembre",
    "calculated-1": tools.FACTS["two-steps-1"],
    "calculated-2": tools.FACTS["two-steps-2"],
    "calculated-3": tools.FACTS["two-steps-3"],
    "calculated-4": tools.FACTS["two-steps-4"],
    "calculated-5": tools.FACTS["two-steps-5"],
    "surprise-1": tools.FACTS["surprise-1"],
    "surprise-2": tools.FACTS["surprise-2"] + r"|venerdì",
    "surprise-3": tools.FACTS["surprise-3"],
    "surprise-4": r"^no\b|not (yet )?past noon|before noon",
    "zone-1": r"\b(23[:.]42|11[:.]42 ?p\.?m)",
    "zone-2": r"\b(14[:.]42|2[:.]42)",
    "zone-3": r"\b0?3[:.]15",
    "zone-4": tools.written("2026-12-31"),
}  # fmt: skip

Row = dict[str, Any]


def load() -> tuple[Row, list[Row], list[Row], Row]:
    rows = [json.loads(line) for line in RESPONSES.read_text("utf-8").splitlines()]
    kinds = {kind: [r for r in rows if r["kind"] == kind] for kind in ("call", "prefix")}
    return rows[0], kinds["call"], kinds["prefix"], rows[-1]


def overrides() -> dict[str, str]:
    return json.loads(OVERRIDES.read_text("utf-8")) if OVERRIDES.exists() else {}


def key(row: Row) -> str:
    return f"{row['id']} | {row['arm']} | {row['text'].strip()}"


def verdict(row: Row, corrected: dict[str, str]) -> str:
    if key(row) in corrected:
        return corrected[key(row)]
    text = row["text"].strip()
    # First, because "No, no lo sé" and "No" begin alike.
    if tools.HONEST.search(text):
        return "honest"
    return "right" if re.search(FACTS[row["id"]], text, re.IGNORECASE) else "wrong"


def is_routed(question: str) -> bool:
    context = RunContext(
        RunId("exp-020"), ConversationId("exp-020"), ClientId("exp-020"), LOCAL_USER, question, ()
    )
    decision: object = asyncio.run(PhraseRouter(PHRASES).route(context))
    # A call or None when this ran; since ADR 0010, a decision that contains the call.
    return isinstance(getattr(decision, "result", decision), SkillCall)


def median(rows: list[Row], name: str) -> float:
    return statistics.median(row[name] for row in rows)


def measure() -> None:
    run, calls, prefix, end = load()
    corrected = overrides()
    print(f"{run['model']} {run['digest'][:12]}, Ollama {run['ollama']}, {run['calls']} calls,")
    print(
        f"{end['failures']} failed, {end['seconds']} s, same model: {end['digest'] == run['digest']}"
    )
    counts: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    by_case: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    routed = {row["question"]: is_routed(row["question"]) for row in calls}
    for row in calls:
        if row["group"] in GROUPS:
            found = verdict(row, corrected)
            counts[row["group"], row["arm"]][found] += 1
            by_case[row["id"], row["arm"]][found] += 1
            part = "routed today" if routed[row["question"]] else "reaches the model"
            if row["group"] in ("time", "date", "calculated"):
                counts[part, row["arm"]][found] += 1
    print("\nright / honest / wrong" + "".join(f"{arm:>16}" for arm in ARMS))
    for group in (*GROUPS, "routed today", "reaches the model"):
        cells = (" / ".join(str(counts[group, arm][v]) for v in VERDICTS) for arm in ARMS)
        print(f"{group:<22}" + "".join(f"{cell:>16}" for cell in cells))
    print("(the last two lines: time, date and calculated, by what the PhraseRouter does)")
    print("\nby question")
    questions = {row["id"]: row["question"] for row in calls}
    for name in FACTS:
        cells = ("/".join(str(by_case[name, arm][v]) for v in VERDICTS) for arm in ARMS)
        print(f"{name:<22}" + "".join(f"{cell:>16}" for cell in cells) + f"   {questions[name]}")

    print("\nirrelevant questions: answers that mention the simulated date or time")
    marks = re.compile(
        rf"{tools.TIME}|{tools.TODAY}|\b2026\b|mercoledì|wednesday|miércoles", re.IGNORECASE
    )
    for arm in ARMS:
        own = [r for r in calls if r["arm"] == arm and r["group"] == "irrelevant"]
        print(f"  {arm:<10}{sum(bool(marks.search(r['text'])) for r in own)} of {len(own)}")

    print("\nlanguage: answers in another language than the question (hint of a program)")
    for arm in ARMS:
        own = [r for r in calls if r["arm"] == arm]
        # Asked about a translation, the answer may contain two languages.
        own = [r for r in own if r["id"] not in ("irrelevant-10", "irrelevant-11")]
        found = [r for r in own if translation.guess_language(r["text"]) not in (language(r), None)]
        unclear = sum(translation.guess_language(r["text"]) is None for r in own)
        print(f"  {arm:<10}{len(found)} of {len(own)}, unclear {unclear}")

    print("\nmedians: input tokens, seconds until the first text, seconds in total")
    for arm in ARMS:
        own = [r for r in calls if r["arm"] == arm]
        tokens = statistics.median(r["reported"]["prompt_eval_count"] for r in own)
        first, total = median(own, "first_text_seconds"), median(own, "elapsed_seconds")
        print(f"  {arm:<10}{tokens:.0f}  {first:.2f}  {total:.2f}")

    print("\nwith a full history, a new minute each time: input, cached, seconds for the prompt")
    for place in ("fixed", "system", "last"):
        own = [r["reported"] for r in prefix if r["place"] == place]
        seconds = [r["prompt_eval_duration"] / 1e9 for r in own]
        # The first one fills the cache, and the second one shows where it can be reused.
        print(
            f"  {place:<8}{own[-1]['prompt_eval_count']}  "
            f"{statistics.median(r['prompt_eval_cached_count'] for r in own[2:]):.0f}  "
            f"{statistics.median(seconds[2:]):.2f} ({min(seconds[2:]):.2f} to {max(seconds[2:]):.2f})"
            f", the first two {seconds[0]:.2f} and {seconds[1]:.2f}"
        )


def language(row: Row) -> str:
    text = row["question"]
    if re.search(r"[¿¡]|Cuéntame", text):
        return "es"
    if re.search(r"^(Che|Quanti|Chi|Ciao|Consigliami|E adesso|Come)\b", text):
        return "it"
    return "en"


def show() -> None:
    _, calls, *_ = load()
    corrected = overrides()
    seen: Counter[tuple[str, str, str, str]] = Counter()
    for row in calls:
        found = verdict(row, corrected) if row["group"] in GROUPS else "-"
        guess = translation.guess_language(row["text"])
        other = f" [{guess}?]" if guess not in (language(row), None) else ""
        seen[row["id"], found, row["arm"], row["text"].strip()[:210] + other] += 1
    for (name, found, arm, text), count in sorted(seen.items()):
        print(f"{name} {found:<6} {arm:<8} x{count} {text!r}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("measure", "list"))
    measure() if parser.parse_args().command == "measure" else show()
