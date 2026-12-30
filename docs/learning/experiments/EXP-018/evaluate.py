"""EXP-018: automated measurements, the form for blind judgments, and their result.

    uv run --frozen python docs/learning/experiments/EXP-018/evaluate.py measure
    uv run --frozen python docs/learning/experiments/EXP-018/evaluate.py form
    uv run --frozen python docs/learning/experiments/EXP-018/evaluate.py score JUDGMENTS...

Contacts no service. ``measure`` never says whether a translation is good, and ``score`` uses
only what people have judged.
"""

import argparse
import hashlib
import json
import random
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
DATASETS = {
    "first": Path("evals/datasets/translation-v1.jsonl"),
    "held-out": Path("evals/datasets/translation-heldout-v1.jsonl"),
}
RESPONSES = (HERE / "responses.jsonl", HERE / "responses-round2.jsonl")
FORM = HERE / "blind-form.html"
KEY = HERE / "blind-key.json"
VARIANTS = ("V0", "V1", "V2", "V3", "V4", "V5", "V6")
VERDICTS = ("right", "odd", "wrong", "unsure")

# Only a hint: short texts may have none of these, or some of two languages.
WORDS = {
    "en": "the a an i i'm is are was were you your he she they to of and at for on with how what "
    "do does don't this that have has would like my only word good luck bank floor",
    "it": "il lo gli della dei di che è e un'altra sono hai ho mi ti con per alle alla dal dalla "
    "sul sui una un stato ore dove dov'è poi casa voglio potresti le del era questo",
    "es": "el los las del de que es y una un está hay he ha me te con por a la al desde qué dónde "
    "hora cuánto muy se su en di hoy llueve cuesta",
}
_WORDS = {language: frozenset(words.split()) for language, words in WORDS.items()}

type Row = dict[str, Any]


def read(path: Path) -> list[Row]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def load() -> tuple[dict[str, Row], list[Row]]:
    """Return the texts, with their set, and the calls of both rounds."""
    items = {i["id"]: i | {"set": name} for name, path in DATASETS.items() for i in read(path)}
    calls: list[Row] = []
    for path in RESPONSES:
        rows = read(path)
        run, end = rows[0], rows[-1]
        if end["kind"] != "end":
            sys.exit(f"the run is not complete: {path.name}")
        calls += [row for row in rows if row["kind"] == "call"]
        print(f"{path.name}: {run['model']} {run['digest'][:12]}, Ollama {run['ollama']}")
        print(f"  same model at the end: {end['digest'] == run['digest']}")
        print(f"  {run['calls']} calls, {end['failures']} failed, {end['seconds']} s")
        print(f"  warm-up {run['warm_up_seconds']} s")
    return items, calls


def answer(call: Row) -> str | None:
    """What Nexus would say; ``None`` if it could not use the response."""
    if call["error"] or call["status"] != 200 or call["done_reason"] != "stop":
        return None
    text = call["text"]
    if call["variant"] == "V3":
        try:
            text = json.loads(text)["translation"]
        except (ValueError, KeyError, TypeError):
            return None
    return text.strip() or None if isinstance(text, str) else None


def guess_language(text: str) -> str | None:
    """The language with the most known words, or ``None`` if that is not clear."""
    words = re.findall(r"[\w'’]+", text.casefold().replace("’", "'"))
    counts = {language: sum(w in known for w in words) for language, known in _WORDS.items()}
    best, second = sorted(counts.values(), reverse=True)[:2]
    if best == second:
        return None
    return max(counts, key=lambda language: counts[language])


def additions(text: str, item: Row) -> list[str]:
    """Signs that the answer holds more than the translation."""
    found: list[str] = []
    longest = max(len(reference) for reference in item["references"])
    if "\n" in text:
        found.append("several lines")
    if re.search(r'["“”«»]', text) and not re.search(r'["“”«»]', " ".join(item["references"])):
        found.append("quotation marks")
    if re.search(r"[*_#`()\[\]]|\s/\s", text):
        found.append("markup or alternatives")
    if len(text) > 2 * longest + 10:
        found.append("too long")
    return found


def normalize(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s']", " ", text.casefold()).split())


def spread(values: list[float]) -> str:
    return f"{statistics.median(values):.2f} ({min(values):.2f} to {max(values):.2f})"


def problems(item: Row, text: str | None) -> list[str]:
    """Everything that a program can object to. It knows nothing about meaning."""
    if text is None:
        return ["unusable"]
    found = additions(text, item)
    found += [f"lost {k}" for k in item["keep"] if not re.search(k, text, re.IGNORECASE)]
    if guess_language(text) not in (item["target"], None):
        found.append("other language")
    return found


def measure() -> None:
    items, calls = load()
    for item in items.values():
        for reference in item["references"]:
            if found := problems(item, reference):
                print("the checks object to a reference:", item["id"], reference, found)
    for name in DATASETS:
        for variant in VARIANTS:
            rows = [
                c
                for c in calls
                if c["variant"] == variant and items.get(c["item"], {}).get("set") == name
            ]
            if rows:
                summarize(f"{name} {variant}", rows, items)
    print("\n== All answers, with the objections of the program")
    for item in items.values():
        print(f"{item['id']}: {item['text']!r}")
        for variant in VARIANTS:
            texts = Counter(
                answer(c) for c in calls if (c["item"], c["variant"]) == (item["id"], variant)
            )
            for text, count in texts.items():
                print(f"   {variant} {count}x {text!r} {problems(item, text) or ''}")
    print("\n== Without a supported target, today's request")
    for call in sorted((c for c in calls if c["item"] not in items), key=lambda c: c["item"]):
        question = call["request"]["messages"][-1]["content"]
        print(f"{question!r} -> {answer(call)!r}")


def summarize(title: str, rows: list[Row], items: dict[str, Row]) -> None:
    by_item: dict[str, set[str | None]] = defaultdict(set)
    kinds: dict[str, list[bool]] = defaultdict(list)
    for call in rows:
        item, text = items[call["item"]], answer(call)
        by_item[call["item"]].add(text)
        kinds[item["kind"]].append(bool(problems(item, text)))
    objections = sum(sum(found) for found in kinds.values())
    changing = sum(len(texts) > 1 for texts in by_item.values())
    print(f"\n== {title}: {len(rows)} calls")
    print(f"   end reasons {dict(Counter(c['done_reason'] for c in rows))}")
    print(f"   program objects to {objections}")
    print("     " + ", ".join(f"{kind} {sum(f)}/{len(f)}" for kind, f in kinds.items()))
    print(f"   answers differ between runs for {changing} of {len(by_item)} texts")
    print(f"   first text s {spread([c['first_text_seconds'] for c in rows])}")
    print(f"   complete s   {spread([c['elapsed_seconds'] for c in rows])}")
    for name in ("prompt_eval_count", "eval_count"):
        print(f"   {name} {spread([c['reported'][name] for c in rows])}")


def form() -> None:
    """Write the form and, separately, which variants gave each answer.

    Only the first run of each variant, so that nobody has to judge hundreds of answers.
    """
    items, calls = load()
    sources: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for call in calls:
        text = answer(call)
        if text and call["item"] in items and call["run"] == 1:
            sources[call["item"]][text].append(call["variant"])
    shuffle = random.Random(2026)
    key: dict[str, Row] = {}
    questions: list[Row] = []
    for name, item in items.items():
        candidates: list[Row] = []
        for text, given in sorted(sources[name].items()):
            identity = hashlib.sha256(f"{name}\0{text}".encode()).hexdigest()[:12]
            key[identity] = {"item": name, "text": text, "given_by": sorted(given)}
            candidates.append({"id": identity, "text": text})
        shuffle.shuffle(candidates)
        # Without the name of the text, which says what it is meant to test.
        shown = {k: item[k] for k in ("source", "target", "text")}
        questions.append(shown | {"candidates": candidates})
    data = json.dumps(questions, ensure_ascii=False).replace("<", "\\u003c")
    template = (HERE / "blind-form.template.html").read_text(encoding="utf-8")
    FORM.write_text(template.replace("/*QUESTIONS*/[]", data), encoding="utf-8")
    KEY.write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(questions)} texts, {len(key)} different answers")
    print(Counter(f"{q['source']}-{q['target']}" for q in questions for _ in q["candidates"]))


def score(files: list[Path]) -> None:
    """Count the judgments of each person for each variant."""
    key: dict[str, Row] = json.loads(KEY.read_text(encoding="utf-8"))
    by_judge: dict[str, dict[str, Row]] = {}
    for file in files:
        content = json.loads(file.read_text(encoding="utf-8"))
        if content["judge"] in by_judge:
            sys.exit("two files have the same judge")
        by_judge[content["judge"]] = content["judgments"]
    for judge, judgments in by_judge.items():
        totals: dict[str, Counter[str]] = defaultdict(Counter)
        for identity, judgment in judgments.items():
            for given in key[identity]["given_by"]:
                totals[given][judgment["verdict"]] += 1
        print(f"\n{judge}: {len(judgments)} of {len(key)} answers judged")
        for variant in VARIANTS:
            counts = totals[variant]
            print(f"  {variant} " + ", ".join(f"{v} {counts[v]}" for v in VERDICTS))
        for identity, judgment in judgments.items():
            if judgment["verdict"] in ("odd", "wrong") or judgment.get("comment"):
                entry = key[identity]
                comment = judgment.get("comment", "")
                print(f"  {judgment['verdict']}: {entry['item']}: {entry['text']!r} {comment}")
    if len(by_judge) == 2:
        first, second = by_judge.values()
        both = first.keys() & second.keys()
        agree = sum(first[i]["verdict"] == second[i]["verdict"] for i in both)
        print(f"\nboth judged {len(both)} answers, and agree about {agree}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("measure")
    commands.add_parser("form")
    commands.add_parser("score").add_argument("files", type=Path, nargs="+")
    arguments = parser.parse_args()
    match arguments.command:
        case "measure":
            measure()
        case "form":
            form()
        case _:
            score(arguments.files)


if __name__ == "__main__":
    main()
