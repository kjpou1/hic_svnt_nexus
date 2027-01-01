"""Check the exports of the Lab in ``page/`` and compute the figures of EXP-022.

It contacts nobody. From the root of the repository:

    uv run --frozen python docs/learning/experiments/EXP-022/summarize.py
"""

import hashlib
import json
from pathlib import Path
from statistics import mean, median
from typing import Any

FOLDER = Path(__file__).parent / "page"
NAMES = ("connect", "compare", "call", "total", "answer_size")
START = {
    "experiment",
    "device_id",
    "device_version",
    "nexus_version",
    "settings",
    "started_at",
    "type",
}


def read(file: Path) -> dict[str, float]:
    """Return the measurements, after checking that nothing else is in the file."""
    events: list[dict[str, Any]] = [json.loads(line) for line in file.read_text().splitlines()]
    start, *measured, answered, check, end = events
    settings = start["settings"]
    assert start.keys() == START
    assert settings.keys() == {"server", "tool", "fingerprint"}
    assert (settings["server"], settings["tool"]) == ("tavily", "tavily_search")
    assert file.stem.endswith(start["started_at"][:19].replace(":", "-"))
    assert tuple(event["name"] for event in measured) == NAMES
    assert all(event.keys() == {"name", "value", "unit", "type"} for event in measured)
    assert answered == {"type": "tool_answered", "truncated": False}
    assert check == {
        "name": "tool_succeeded",
        "passed": True,
        "observed": "no error was reported",
        "type": "check",
    }
    assert end.keys() == {"outcome", "error", "offset_seconds", "type"}
    assert (end["outcome"], end["error"]) == ("passed", None)
    print(f"{start['started_at'][11:19]}  " + "  ".join(f"{e['value']:>9}" for e in measured))
    print(
        f"          {settings['fingerprint']}  file {hashlib.sha256(file.read_bytes()).hexdigest()}"
    )
    return {event["name"]: event["value"] for event in measured}


def summarize(title: str, runs: list[dict[str, float]]) -> None:
    print(f"\n{title}\n{'':12}{'mean':>10}{'median':>10}{'min':>10}{'max':>10}")
    for name in NAMES:
        values = [run[name] for run in runs]
        figures = (mean(values), median(values), min(values), max(values))
        print(f"{name:12}" + "".join(f"{figure:>10.3f}" for figure in figures))
    share = sum(run["connect"] + run["compare"] for run in runs) / sum(run["total"] for run in runs)
    print(f"connect and compare: {share:.1%} of the total")


def main() -> None:
    print("start     " + "  ".join(f"{name:>9}" for name in NAMES))
    runs = [read(file) for file in sorted(FOLDER.glob("*.jsonl"))]
    assert len(runs) == 10
    summarize("Runs 0 to 9", runs)
    summarize("Runs 1 to 9", runs[1:])
    summarize("Runs 1 to 5: arguments not recorded", runs[1:6])
    summarize("Runs 6 to 9: one query, five results, one depth each", runs[6:])


if __name__ == "__main__":
    main()
