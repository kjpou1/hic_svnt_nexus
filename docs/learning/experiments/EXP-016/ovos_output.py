"""EXP-016: what ovos-date-parser really says, in four languages.

Runs apart from Nexus, in an environment that uv creates for it. From the root:

    uv run --no-project --python 3.12 --with ovos-date-parser==0.29.0 \
        python docs/learning/experiments/EXP-016/ovos_output.py

Prints Markdown. Nothing is judged here; every line is the output of the library.
"""

import time
from collections.abc import Callable
from datetime import datetime
from importlib.metadata import version

began = time.perf_counter()
from ovos_date_parser import nice_date, nice_date_time, nice_time

IMPORTED = time.perf_counter() - began

LANGUAGES = {"English": "en-us", "Italian": "it-it", "Spanish": "es-es", "French": "fr-fr"}
TIMES = [
    "00:00", "00:05", "00:15", "00:30", "00:45", "01:00", "01:01", "01:15", "03:20", "06:00",
    "08:30", "11:45", "11:55", "12:00", "12:01", "12:15", "12:30", "12:45", "13:00", "13:15",
    "14:05", "14:35", "14:40", "15:45", "17:21", "20:00", "21:00", "21:30", "23:45", "23:59",
]  # fmt: skip
DATES = ["2026-01-01", "2026-03-08", "2026-05-11", "2026-08-21", "2026-12-29", "2027-01-31"]
STYLES = {
    "12 hours": {},
    "12 hours, part of the day": {"use_ampm": True},
    "24 hours": {"use_24hour": True},
}


def attempt(call: Callable[..., str], *arguments: object, **options: object) -> str:
    try:
        return call(*arguments, **options)
    except Exception as err:  # noqa: BLE001  Failures are results too.
        return f"**{type(err).__name__}: {err}**"


def table(rows: list[str], cell: Callable[..., str], **options: bool) -> None:
    print(f"\n| | {' | '.join(LANGUAGES)} |\n|{'---|' * (len(LANGUAGES) + 1)}")
    for row in rows:
        cells = [attempt(cell, row, code, **options) for code in LANGUAGES.values()]
        print(f"| {row} | {' | '.join(cells)} |")


def at(text: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-29T{text}")


def main() -> None:
    print(f"ovos-date-parser {version('ovos-date-parser')}, imported in {IMPORTED:.2f} s")
    for style, options in STYLES.items():
        print(f"\n## Times, {style}")
        table(TIMES, lambda text, code, **chosen: nice_time(at(text), code, **chosen), **options)
    print("\n## Dates")
    table(DATES, lambda text, code: nice_date(datetime.fromisoformat(text), code))
    print("\n## Date and time")
    table(["00:00", "14:35"], lambda text, code: nice_date_time(at(text), code, use_ampm=True))

    print("\n## All 1440 minutes of a day")
    minutes = [f"{hour:02}:{minute:02}" for hour in range(24) for minute in range(60)]
    for name, code in LANGUAGES.items():
        for style, options in STYLES.items():
            said: dict[str, list[str]] = {}
            for text in minutes:
                answer = attempt(nice_time, at(text), code, **options)
                said.setdefault(answer, []).append(text)
            failed = sum(len(times) for answer, times in said.items() if answer.startswith("**"))
            digits = sum(any(c.isdigit() for c in answer) for answer in said)
            limit = 1 if options else 2  # Without the part of the day, each time comes twice.
            shared = [(a, t) for a, t in said.items() if len(t) > limit]
            example = f", such as {shared[0]}" if shared else ""
            print(
                f"- {name}, {style}: {failed} failures, {digits} with digits, "
                f"{len(shared)} ambiguous{example}"
            )


if __name__ == "__main__":
    main()
