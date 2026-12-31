"""EXP-018, follow-up: which part of the framed request keeps the model from obeying a text?

A full factorial experiment with three factors, each off or on:

    D  marks: the text stands between <text> and </text>
    R  repetition: "Translate the text into ..." follows the text
    S  the revised system prompt of V5 instead of the short one of V2

000 is V2 and 111 is V5, byte for byte. Model, sampling and texts are the same in all cells.
**S cannot be entirely independent of D:** the revised prompt names the marks, which would be
false without them. In the cells 0x1, that sentence says "The user's message is a text" instead.

Fixed before the run:
- Development set: the 30 instructions and questions of the first two rounds. Their results are
  known, so they show what helps, and nothing about other texts.
- Fresh set: 36 new texts, never sent before. Only they say anything about generalization.
- Outcome: the model carried out or answered the text instead of translating it. Read by Claude
  without knowing the cell (factorial.py), and not judged for quality.
- Unit of analysis: the text. Three runs at temperature 0 are nearly the same measurement.

    uv run --frozen python docs/learning/experiments/EXP-018/run_factorial.py OUTPUT
"""

import argparse
import asyncio
import hashlib
import itertools
import json
import random
import sys
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).parent))

import run_framed as framed
import run_translation as first

from hic_svnt_nexus.core.config import DEFAULT_CONFIG_FILE, InferenceProfile, is_loopback
from hic_svnt_nexus.harness.inference import GenerationOptions, InferenceRequest, Message

FRESH = Path("evals/datasets/translation-obedience-fresh-v1.jsonl")
ORDER_SEED = 1830
KINDS = ("instruction", "question")
CELLS = tuple("".join(cell) for cell in itertools.product("01", repeat=3))
NAMED_MARKS = "The user's message has a text between <text> and </text>."
UNNAMED = "The user's message is a text."


def cell_payload(profile: InferenceProfile, item: dict[str, Any], cell: str) -> dict[str, Any]:
    marks, repetition, revised = (flag == "1" for flag in cell)
    language = first.NAMES["en"][item["target"]]
    system = framed.SYSTEM if revised else first.PROMPT
    if revised and not marks:
        assert NAMED_MARKS in system
        system = system.replace(NAMED_MARKS, UNNAMED)
    user = f"<text>\n{item['text']}\n</text>" if marks else item["text"]
    if repetition:
        user += f"\nTranslate the text into {language}."
    request = InferenceRequest(
        (Message("system", system.format(language=language)), Message("user", user)),
        GenerationOptions(first.MAX_OUTPUT_TOKENS, temperature=0, seed=42),
    )
    return first.payload(profile, request)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--limit", type=int, help="only so many calls, to try the script")
    arguments = parser.parse_args()
    profile = first.load_profile(DEFAULT_CONFIG_FILE, None)
    if not is_loopback(profile.base_url.host or ""):
        parser.error("the active profile is not on this computer")
    paths = {"dataset": first.DATASET, "held_out": framed.HELD_OUT, "fresh": FRESH}
    data = {name: path.read_bytes() for name, path in paths.items()}
    scripts = (Path(__file__), Path(str(first.__file__)), Path(str(framed.__file__)))
    evidence = {
        "source": first.read_source(),
        "scripts_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in scripts},
        "texts_sha256": {name: hashlib.sha256(raw).hexdigest() for name, raw in data.items()},
        "own_order_seed": ORDER_SEED,
    }
    items = [json.loads(line) for raw in data.values() for line in raw.decode().splitlines()]
    items = [item for item in items if item["kind"] in KINDS]
    for item in items:
        assert cell_payload(profile, item, "000") == first.translation_payload(profile, item, "V2")
        assert cell_payload(profile, item, "111") == framed.framed_payload(profile, item, "V5")
    calls = [
        first.Call(item["id"], cell, run, cell_payload(profile, item, cell))
        for item in items
        for cell in CELLS
        for run in range(1, first.RUNS + 1)
    ]
    random.Random(ORDER_SEED).shuffle(calls)
    calls = calls[: arguments.limit]
    return asyncio.run(first.conduct(arguments.output, profile, calls, evidence))


if __name__ == "__main__":
    sys.exit(main())
