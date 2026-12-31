"""Score the decisions of EXP-021 by the rules that ``run_routing.py`` states.

uv run --frozen python docs/learning/experiments/EXP-021/evaluate.py responses.jsonl
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from typing import Any

DATASET = Path("evals/datasets/routing-translation-v1.jsonl")
LABELS = {"no_match": "general_question", "unsupported": "unsupported_action"}
ENDS = " \"'“”«»‘’.,;:!?¡¿"


def same(expected: str, given: object) -> bool:
    return isinstance(given, str) and expected.strip(ENDS).lower() == given.strip(ENDS).lower()


def score(item: dict[str, Any], line: dict[str, Any]) -> str:
    if line["skill"] is not None:
        given = line["arguments"]
        right = (
            line["skill"] == item["expected"]
            and given.keys() == item["arguments"].keys()
            and all(same(value, given[name]) for name, value in item["arguments"].items())
        )
        return "right" if right else "harmful"
    if line["outcome"] == "failed":
        return "miss"
    if item["expected"] == "none":
        return "right"
    return "right" if LABELS.get(line["outcome"]) == item["expected"] else "miss"


def main() -> None:
    items = {i["id"]: i for i in map(json.loads, DATASET.read_text("utf-8").splitlines())}
    evidence, *lines = map(json.loads, Path(sys.argv[1]).read_text("utf-8").splitlines())
    policies = list(evidence["prompts"])
    scores: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for line in lines:
        item = items[line["id"]]
        for group in (item["category"], f"[{item['language']}]", "all"):
            scores[line["policy"], group][score(item, line)] += 1
    print("right / miss / harmful")
    groups = list(dict.fromkeys(group for _, group in scores))
    order = [*dict.fromkeys(i["category"] for i in items.values())]
    for group in [*order, *sorted(g for g in groups if g[0] == "["), "all"]:
        cells = [scores[p, group] for p in policies]
        text = [f"{c['right']:3} /{c['miss']:3} /{c['harmful']:3}" for c in cells]
        print(f"{group:16}", *text, sep="  ")
    print(f"{'':16}", *(f"{p:>13}" for p in policies))
    for policy in policies:
        mine = [line for line in lines if line["policy"] == policy]
        wrong_language = [
            line["id"]
            for line in mine
            if line["raw"] and _language(line["raw"]) != items[line["id"]]["language"]
        ]
        answers: dict[str, set[str]] = defaultdict(set)
        for line in mine:
            answers[line["id"]].add(line["raw"] or "")
        seconds = [line["record"]["seconds"] for line in mine]
        usage = [line["record"]["reported"]["usage"]["input_tokens"] for line in mine]
        print(
            f"\n{policy}: {evidence['prompts'][policy]['fingerprint']}, "
            f"{median(seconds):.2f} s median, {max(seconds):.2f} s longest, "
            f"{median(usage):.0f} input tokens, "
            f"{sum(len(a) > 1 for a in answers.values())} unstable, "
            f"request language wrong: {sorted(wrong_language)}"
        )
        for line in sorted(mine, key=lambda line: (line["id"], line["run"])):
            result = score(items[line["id"]], line)
            if result != "right":
                print(
                    f"  {result:8}{line['id']:22}{line['outcome']}({line['reason']}) {line['raw']}"
                )


def _language(raw: str) -> object:
    try:
        return json.loads(raw).get("language")
    except ValueError:
        return None


main()
