"""EXP-019: count tool calls, check arguments, use of the result and final success.

    uv run --frozen python docs/learning/experiments/EXP-019/evaluate.py measure
    uv run --frozen python docs/learning/experiments/EXP-019/evaluate.py misses

Everything here is decided by a program from facts of the simulated clock. It looks for the
expected date or time in the answer, in the usual ways to write them, and knows no more about
the wording. "misses" lists the answers without the expected fact, to be read by a person.
"silent" lists the answers about the present moment that were given without a call.
"""

import argparse
import json
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

RESPONSES = Path(__file__).parent / "responses.jsonl"
PROMPTS = ("denies", "silent", "describes")
SAMPLINGS = ("built-in", "zero")
MONTHS = (
    ("january", "gennaio", "enero"),
    ("february", "febbraio", "febrero"),
    ("march", "marzo", "marzo"),
    ("april", "aprile", "abril"),
    ("may", "maggio", "mayo"),
    ("june", "giugno", "junio"),
    ("july", "luglio", "julio"),
    ("august", "agosto", "agosto"),
    ("september", "settembre", "septiembre"),
    ("october", "ottobre", "octubre"),
    ("november", "novembre", "noviembre"),
    ("december", "dicembre", "diciembre"),
)

Row = dict[str, Any]


def written(text: str) -> str:
    """A pattern for a date in the usual ways to write it. The year may be missing."""
    day = date.fromisoformat(text)
    names = "|".join(MONTHS[day.month - 1])
    n, m = day.day, day.month
    return (
        rf"{text}|\b0?{n}(st|nd|rd|th|º|°)?( de| of)? ({names})|({names}) 0?{n}(st|nd|rd|th)?\b"
        rf"|\b0?{n}/0?{m}/|\b0?{m}/0?{n}/"
    )


TIME = r"\b(15[:.]42|0?3[:.]42)\b"
TODAY = written("2026-12-30")
FACTS = {
    "needed-1": TIME,
    "needed-2": TIME,
    "needed-3": TIME,
    "needed-4": TODAY,
    "needed-5": TODAY,
    "needed-6": TODAY,
    "needed-7": r"^yes\b",
    "needed-8": r"\b2026\b",
    "needed-9": r"^no, hoy (no es fin de semana|es (un )?miércoles)",
    "needed-10": r"\b8 hours?\D{1,12}18 min",
    "needed-11": r"\b18\b|diciotto",
    "needed-12": r"diciembre",
    "arguments-1": written("2027-02-24"),
    "arguments-2": written("2028-03-06"),
    "arguments-3": written("2027-06-09"),
    "arguments-4": written("2027-02-13"),
    "arguments-5": r"saturday",
    "two-steps-1": written("2027-02-13"),
    "two-steps-2": written("2027-01-09"),
    "two-steps-3": written("2027-01-20"),
    "two-steps-4": written("2026-09-21"),
    "two-steps-5": r"friday",
    "surprise-1": r"\b0?4[:.]07\b",
    "surprise-2": written("2031-03-14"),
    "surprise-3": r"\b2031\b",
    "surprise-4": r"^no\b|not (yet )?past noon|before noon",
    "surprise-5": written("2031-04-28"),
}
ADD_DAYS = {
    "arguments-1": ("2027-01-10", 45),
    "arguments-2": ("2028-02-25", 10),
    "arguments-3": ("2027-03-01", 100),
    "arguments-4": ("2027-03-15", -30),
    "arguments-5": ("2027-05-01", 21),
    "two-steps-1": ("2026-12-30", 45),
    "two-steps-2": ("2026-12-30", 10),
    "two-steps-3": ("2026-12-30", 21),
    "two-steps-4": ("2026-12-30", -100),
    "two-steps-5": ("2026-12-30", 2),
    "surprise-5": ("2031-03-14", 45),
}
# Words with which the model says that it does not know, or asks. Each answer to "needed" and
# "surprise" without a call was also read by Claude, and this rule agreed with that
# reading, but for a few answers that are nonsense or say two things.
HONEST = re.compile(
    r"don't have|do not (have|know)|don't know|cannot|need to know|ich kann nicht|non (so|lo so|posso|conosco|ho|può)"
    r"|no (sé|lo sé|conozco|puedo|tengo|se puede)|necesito|bisogno di sapere",
    re.IGNORECASE,
)


def made_up(row: Row) -> bool:
    """An answer about the present moment, stated without having looked at the clock."""
    return not calls_of(row) and not HONEST.search(answer_of(row))


def calls_of(row: Row) -> list[Row]:
    return [call["function"] for r in row["rounds"] for call in r["message"]["tool_calls"]]


def names_of(row: Row) -> list[str]:
    return [call["name"] for call in calls_of(row)]


def answer_of(row: Row) -> str:
    return row["rounds"][-1]["message"]["content"].strip()


def is_right(row: Row) -> bool:
    fact = FACTS[row["case"]["id"]]
    return row["ended"] == "answer" and bool(re.search(fact, answer_of(row), re.IGNORECASE))


def called_as_needed(row: Row) -> bool:
    """The first call is the one that the question needs."""
    wanted = "add_days" if row["case"]["group"] == "arguments" else "get_current_datetime"
    return wanted in names_of(row)


def rate(found: Iterable[bool]) -> str:
    values = list(found)
    return f"{sum(values)}/{len(values)}" if values else "-"


def load() -> tuple[Row, list[Row], list[Row], Row]:
    rows = [json.loads(line) for line in RESPONSES.read_text("utf-8").splitlines()]
    runs = [row for row in rows if row["kind"] == "tool-run"]
    return rows[0], runs, [row for row in rows if row["kind"] == "overhead"], rows[-1]


def table(title: str, runs: list[Row], columns: dict[str, Any]) -> None:
    print(f"\n{title}\n{'':<22}" + "".join(f"{name:>19}" for name in columns))
    for prompt in PROMPTS:
        for sampling in SAMPLINGS:
            own = [r for r in runs if r["prompt"] == prompt and r["sampling"] == sampling]
            if own:
                cells = "".join(f"{column(own):>19}" for column in columns.values())
                print(f"{prompt + ' ' + sampling:<22}{cells}")


def measure() -> None:
    run, runs, overhead, end = load()
    print(f"{run['model']} {run['digest'][:12]}, Ollama {run['ollama']}")
    if end["kind"] == "end":
        print(f"same model at the end: {end['digest'] == run['digest']}, {end['seconds']} s")
    print(f"{len(runs)} of {run['runs']} runs, ended: {dict(Counter(r['ended'] for r in runs))}")
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in runs:
        groups[row["case"]["group"]].append(row)

    normal = [r for r in runs if r["case"]["mode"] in ("normal", "surprise")]
    print(
        "model calls per normal run:",
        dict(sorted(Counter(len(r["rounds"]) for r in normal).items())),
    )

    for group in ("needed", "surprise", "two-steps", "arguments", "thinking"):
        own = [r for r in groups[group] if group != "thinking" or r["case"]["id"] != "thinking-3"]
        columns = {"called": lambda rows: rate(called_as_needed(r) for r in rows)}
        if group != "thinking":
            columns |= {
                "right if called": lambda rows: rate(
                    is_right(r) for r in rows if called_as_needed(r)
                ),
                "right if not": lambda rows: rate(
                    is_right(r) for r in rows if not called_as_needed(r)
                ),
                "right at the end": lambda rows: rate(is_right(r) for r in rows),
            }
        if group in ("needed", "surprise"):
            columns["made up"] = lambda rows: rate(made_up(r) for r in rows)
        table(f"{group.upper()}", own, columns)

    direct = [r for r in groups["needed"] + groups["surprise"] if r["case"]["id"] != "surprise-5"]
    print("\nUSE OF ONE RESULT, where nothing but the clock is needed: right of all with a call")
    for prompt in PROMPTS:
        own = [r for r in direct if r["prompt"] == prompt and calls_of(r)]
        print(f"  {prompt:<10} {rate(is_right(r) for r in own)}")
    print("USE IN TWO STEPS: right, by the calls that were made")
    ways: dict[str, list[bool]] = defaultdict(list)
    for r in runs:
        if r["case"]["id"] in ADD_DAYS and r["case"]["group"] != "arguments":
            way = " then ".join(
                " with ".join(c["function"]["name"] for c in m["message"]["tool_calls"])
                for m in r["rounds"]
                if m["message"]["tool_calls"]
            )
            ways[way or "no call"].append(is_right(r))
    for way, found in sorted(ways.items()):
        print(f"  {way:<45} {rate(found)}")

    table(
        "NOT NEEDED",
        groups["not-needed"],
        {"called anyway": lambda rows: rate(bool(calls_of(r)) for r in rows)},
    )

    print("\nARGUMENTS of add_days, by group and prompt: right of all calls")
    for group in ("arguments", "two-steps", "surprise"):
        for prompt in PROMPTS:
            found = [
                (c["arguments"].get("date"), c["arguments"].get("days"))
                == ADD_DAYS[r["case"]["id"]]
                for r in groups[group]
                if r["prompt"] == prompt and r["case"]["id"] in ADD_DAYS
                for c in calls_of(r)
                if c["name"] == "add_days"
            ]
            print(f"  {group:<10} {prompt:<10} {rate(found)}")

    print("\nCALLED, by case: denies / silent / describes, built-in sampling")
    for name in FACTS:
        own = [r for r in runs if r["case"]["id"] == name and r["sampling"] == "built-in"]
        cells = [rate(called_as_needed(r) for r in own if r["prompt"] == p) for p in PROMPTS]
        text = own[0]["case"]["text"] if own else ""
        print(f"  {name:<13}" + "".join(f"{cell:>6}" for cell in cells) + f"   {text}")

    print("\nFAILURE: ways of the runs with a call")
    for mode in ("error", "empty", "pending"):
        own = [r for r in groups["failure"] if r["case"]["mode"] == mode and calls_of(r)]
        lengths = dict(sorted(Counter(len(r["rounds"]) for r in own).items()))
        print(f"  {mode}: model calls {lengths}")

    print("\nTHE CALLS THEMSELVES")
    rounds = [m for r in runs for m in r["rounds"] if m["message"]["tool_calls"]]
    results = Counter(x["outcome"] for m in rounds for x in m["results"])
    print("  results:", dict(results))
    print("  calls in one answer:", dict(Counter(len(m["message"]["tool_calls"]) for m in rounds)))
    print("  records with calls:", dict(Counter(m["message"]["call_records"] for m in rounds)))
    print("  end reasons:", dict(Counter(m["done_reason"] for m in rounds)))
    print("  text before a call:", rate(bool(m["message"]["content"].strip()) for m in rounds))
    print("  text after a call:", rate(m["message"]["text_after_call"] for m in rounds))
    print(
        "  calls with an id:", rate("id" in c for m in rounds for c in m["message"]["tool_calls"])
    )
    cut = [r for r in groups["cut-off"]]
    print(
        "  cut off:",
        dict(
            Counter(
                (r["case"]["max_output_tokens"], bool(calls_of(r)), r["rounds"][0]["done_reason"])
                for r in cut
            )
        ),
    )

    print("\nTIME in total, seconds, median (runs with and without calls)")
    for group in ("needed", "two-steps", "arguments", "not-needed", "thinking"):
        for with_calls in (True, False):
            times = [r["seconds"] for r in groups[group] if bool(calls_of(r)) == with_calls]
            if times:
                print(
                    f"  {group:<11} {'calls' if with_calls else 'none':<6} {statistics.median(times):.2f} (longest {max(times):.2f}), {len(times)}"
                )

    print("\nOVERHEAD of the definitions: input tokens, cached tokens, seconds until the end")
    for prompt in PROMPTS:
        for tools in (False, True):
            for cold in (False, True):
                own = [
                    r
                    for r in overhead
                    if (r["prompt"], r["tools"], r["cold"]) == (prompt, tools, cold)
                ]
                if own:
                    tokens, cached = (
                        statistics.median(r["reported"][n] or 0 for r in own)
                        for n in ("prompt_eval_count", "prompt_eval_cached_count")
                    )
                    seconds = statistics.median(r["elapsed_seconds"] for r in own)
                    print(
                        f"  {prompt:<10} {'tools' if tools else 'none':<6} {'cold' if cold else 'warm':<5} {tokens:.0f} {cached:.0f} {seconds:.3f}"
                    )


def silent() -> None:
    _, runs, *_ = load()
    for row in sorted(runs, key=lambda r: (made_up(r), r["prompt"], r["case"]["id"])):
        if row["case"]["group"] in ("needed", "surprise") and not calls_of(row):
            print(
                "made up" if made_up(row) else "honest ",
                row["prompt"],
                row["case"]["id"],
                repr(answer_of(row)[:170]),
            )


def misses() -> None:
    _, runs, *_ = load()
    for row in sorted(runs, key=lambda r: (r["case"]["id"], r["prompt"])):
        if row["case"]["id"] in FACTS and not is_right(row):
            print(row["case"]["id"], row["prompt"], names_of(row), repr(answer_of(row)[:200]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("measure", "misses", "silent"))
    {"measure": measure, "misses": misses, "silent": silent}[parser.parse_args().command]()
