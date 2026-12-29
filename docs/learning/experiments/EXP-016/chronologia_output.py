"""EXP-016: what chronologia really says, in the languages of Nexus and some others.

Runs apart from Nexus, in an environment that uv creates for it. From the root:

    uv run --no-project --python 3.12 --with chronologia==0.92.3a1 \
        python docs/learning/experiments/EXP-016/chronologia_output.py

Needs a prerelease; version 0.2.9 has no writer. Prints Markdown and judges nothing.
"""

import time
from collections.abc import Callable
from datetime import date, timedelta
from importlib.metadata import version

began = time.perf_counter()
from chronologia.spoken import spoken_date, spoken_time, writes

IMPORTED = time.perf_counter() - began

TAGS = ["en-US", "en-GB", "it", "es-ES", "es-MX", "fr", "pt-PT", "pt-BR", "de", "lb"]
TIMES = [
    "00:00", "00:05", "00:30", "00:45", "01:00", "01:01", "01:30", "08:00", "11:45", "12:00",
    "12:05", "12:30", "12:45", "13:40", "14:05", "14:07", "14:15", "14:21", "14:35", "14:37",
    "14:45", "14:59", "20:00", "21:21", "23:45",
]  # fmt: skip
DATES = [date(2027, 1, 1), date(2026, 3, 8), date(2026, 8, 21), date(2026, 12, 29)]
STYLES: dict[str, dict[str, object]] = {
    "conversational": {"clock": "12h", "style": "phrase"},
    "conversational, part of the day": {"clock": "12h", "style": "phrase", "period": True},
    "24 hours": {"clock": "24h", "style": "digits"},
}


def attempt(call: Callable[..., str], *arguments: object, **options: object) -> str:
    try:
        return call(*arguments, **options)
    except Exception as err:  # noqa: BLE001  Failures are results too.
        return f"**{type(err).__name__}: {err}**"


def table(rows: dict[str, list[str]]) -> None:
    print(f"\n| | {' | '.join(TAGS)} |\n|{'---|' * (len(TAGS) + 1)}")
    for name, cells in rows.items():
        print(f"| {name} | {' | '.join(cells)} |")


def say(tag: str, text: str, options: dict[str, object]) -> str:
    hour, minute = map(int, text.split(":"))
    return attempt(spoken_time, tag, hour, minute, standalone=True, **options)


def say_date(tag: str, day: date, **options: object) -> str:
    parts = {"day": day.day, "month": day.month, "weekday": day.weekday()}
    return attempt(spoken_date, tag, standalone=True, **parts, **options)


def main() -> None:
    print(f"chronologia {version('chronologia')}, imported in {IMPORTED:.2f} s")
    print(f"\nWriters: {', '.join(f'{tag} {writes(tag)}' for tag in TAGS)}")
    for style, options in STYLES.items():
        print(f"\n## Times, {style}")
        table({text: [say(tag, text, options) for tag in TAGS] for text in TIMES})
    print("\n## Dates without the year")
    table({str(day): [say_date(tag, day) for tag in TAGS] for day in DATES})
    print("\n## Dates with the year")
    table({str(day): [say_date(tag, day, year=day.year) for tag in TAGS] for day in DATES})

    print("\n## All minutes of a day, and all days of 2028\n")
    minutes = [f"{hour:02}:{minute:02}" for hour in range(24) for minute in range(60)]
    for tag in TAGS:
        said: dict[str, list[str]] = {}
        for text in minutes:
            said.setdefault(say(tag, text, STYLES["conversational"]), []).append(text)
        days = [say_date(tag, date(2028, 1, 1) + timedelta(n)) for n in range(366)]
        failed = sum(len(t) for answer, t in said.items() if answer.startswith("**"))
        failed += sum(day.startswith("**") for day in days)
        digits = sum(any(c.isdigit() for c in text) for text in [*said, *days])
        shared = [(a, t) for a, t in said.items() if len(t) > 2]
        print(f"- {tag}: {failed} failures, {digits} with digits, {len(shared)} ambiguous")


if __name__ == "__main__":
    main()
