"""EXP-016: what num2words and Babel really give, in four languages.

Runs apart from Nexus, in an environment that uv creates for it. From the root:

    uv run --no-project --python 3.12 --with num2words==0.5.14 --with babel==2.19.0 \
        python docs/learning/experiments/EXP-016/numbers_and_babel_output.py

Prints Markdown. Nothing is judged here; every line is the output of a library.
"""

from datetime import date, datetime, time
from importlib.metadata import version

from babel.dates import format_date, format_time
from num2words import num2words

LANGUAGES = {"English": "en", "Italian": "it", "Spanish": "es", "French": "fr"}
LOCALES = ["en_US", "en_GB", "it_IT", "es_ES", "es_MX", "fr_FR"]
DATES = [date(2026, 1, 1), date(2026, 3, 8), date(2026, 8, 21), date(2026, 12, 29)]


def table(columns: list[str], rows: dict[str, list[str]]) -> None:
    print(f"\n| | {' | '.join(columns)} |\n|{'---|' * (len(columns) + 1)}")
    for name, cells in rows.items():
        print(f"| {name} | {' | '.join(cells)} |")


def periods(locale: str) -> str:
    """Return each part of the day with the time from which it is used."""
    parts: list[str] = []
    before = None
    for minute in range(24 * 60):
        moment = time(minute // 60, minute % 60)
        name = format_time(moment, "B", locale=locale)
        if name != before:
            parts.append(f"{moment:%H:%M} {name}")
        before = name
    return ", ".join(parts)


def main() -> None:
    codes = list(LANGUAGES.values())
    print(f"num2words {version('num2words')}, Babel {version('babel')}")

    print("\n## num2words: numbers of hours, minutes and days")
    numbers = {str(n): [num2words(n, lang=code) for code in codes] for n in range(60)}
    table(list(LANGUAGES), numbers)

    print("\n## num2words: ordinal numbers and years")
    rows = {
        f"{n}, ordinal": [num2words(n, lang=c, to="ordinal") for c in codes] for n in (1, 21, 29)
    }
    rows |= {f"{y}, year": [num2words(y, lang=c, to="year") for c in codes] for y in (2026, 2030)}
    table(list(LANGUAGES), rows)

    print("\n## Babel: times")
    styles = {"short": "short", "h:mm B": "h:mm B", "B": "B"}
    for name, style in styles.items():
        print(f"\nPattern `{name}`")
        times = [time(0, 0), time(0, 30), time(1, 0), time(12, 0), time(12, 30), time(14, 40)]
        times += [time(20, 0), time(23, 45)]
        rows = {f"{t:%H:%M}": [format_time(t, style, locale=x) for x in LOCALES] for t in times}
        table(LOCALES, rows)

    print("\n## Babel: from when each part of the day is used\n")
    for locale in LOCALES:
        print(f"- `{locale}`: {periods(locale)}")

    print("\n## Babel: dates")
    rows = {str(d): [format_date(d, "full", locale=x) for x in LOCALES] for d in DATES}
    table(LOCALES, rows)

    moment = datetime(2026, 12, 29, 14, 40)
    digits = [x for x in LOCALES if any(c.isdigit() for c in format_time(moment, "full", locale=x))]
    print(f"\nLocales whose times have digits: {len(digits)} of {len(LOCALES)}")


if __name__ == "__main__":
    main()
