"""EXP-016: the building blocks in the six other languages of Qwen3-TTS.

    uv run --no-project --python 3.12 --with num2words==0.5.14 --with babel==2.19.0 \
        --with chronologia==0.92.3a1 \
        python docs/learning/experiments/EXP-016/other_languages_output.py
"""

from datetime import date

from babel.dates import format_date
from chronologia.spoken import spoken_date, spoken_time
from num2words import num2words


def attempt(call, *arguments, **options) -> str:
    try:
        return call(*arguments, **options)
    except (NotImplementedError, ValueError) as err:
        return f"**{type(err).__name__}**"


print(
    "| | num2words: 1, 2, 21 | num2words: 29th | Babel: month | chronologia: 02:45 | and the date |"
)
print("|---|---|---|---|---|---|")
day = date(2026, 12, 29)
for language in ("de", "pt", "ru", "ja", "ko", "zh"):
    cells = [
        ", ".join(attempt(num2words, n, lang=language) for n in (1, 2, 21)),
        attempt(num2words, 29, lang=language, to="ordinal"),
        format_date(day, "MMMM", locale=language),
        attempt(spoken_time, language, 2, 45, clock="12h", style="phrase", standalone=True),
        attempt(spoken_date, language, day=29, month=12, weekday=day.weekday(), standalone=True),
    ]
    print(f"| {language} | {' | '.join(cells)} |")
