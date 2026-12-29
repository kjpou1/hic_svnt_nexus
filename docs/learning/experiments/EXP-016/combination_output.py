"""EXP-016: are num2words and Babel enough for natural times, with a little of our own?

"Ours" is all between the two marks below. It is an experiment and no design. For each
minute of a day, it is compared with chronologia. From the root:

    uv run --no-project --python 3.12 --with num2words==0.5.14 --with babel==2.19.0 \
        --with chronologia==0.92.3a1 \
        python docs/learning/experiments/EXP-016/combination_output.py
"""

from datetime import date, time

from babel.dates import format_date
from chronologia.spoken import spoken_time
from num2words import num2words


def number(value: int, language: str) -> str:
    return num2words(value, lang={"pt_PT": "pt"}.get(language, language))


def name(day: date, pattern: str, language: str) -> str:
    return format_date(day, pattern, locale=language)


# --- Ours begins


def english(hour: int, minute: int) -> str:
    if minute == 0 and hour % 12 == 0:
        return "It's noon." if hour else "It's midnight."
    after, to = number(hour % 12 or 12, "en"), number((hour + 1) % 12 or 12, "en")
    if minute == 0:
        return f"It's {after} o'clock."
    if minute == 30:
        return f"It's half past {after}."
    if minute % 15 == 0:
        return f"It's a quarter {'past' if minute == 15 else 'to'} {after if minute == 15 else to}."
    if minute % 5 == 0:
        near = f"{number(minute, 'en')} past {after}"
        return f"It's {near if minute < 30 else f'{number(60 - minute, "en")} to {to}'}."
    if minute < 10:
        return f"It's {number(minute, 'en')} minute{'s' * (minute > 1)} past {after}."
    return f"It's {after} {number(minute, 'en')}."


def italian(hour: int, minute: int) -> str:
    back = minute > 30 and minute % 5 == 0
    hour = (hour + back) % 24
    names = {0: "È mezzanotte", 12: "È mezzogiorno", 1: "È l'una", 13: "È l'una"}
    start = names.get(hour, f"Sono le {number(hour % 12, 'it')}")
    minutes = 60 - minute if back else minute
    special = {0: "", 1: " e un minuto", 15: " un quarto", 30: " e mezza"}
    if minutes == 15:
        return f"{start} {'meno' if back else 'e'} un quarto."
    end = f" {'meno' if back else 'e'} {number(minutes, 'it')}"
    return f"{start}{special.get(minutes, end)}."


def spanish(hour: int, minute: int) -> str:
    if minute == 0 and hour % 12 == 0:
        return "Es mediodía." if hour else "Es medianoche."
    back = minute > 30 and minute % 5 == 0
    hour = (hour + back) % 12 or 12
    start = "Es la una" if hour == 1 else f"Son las {number(hour, 'es')}"
    minutes = 60 - minute if back else minute
    words = {1: "un minuto", 15: "cuarto", 30: "media"}.get(minutes, number(minutes, "es"))
    return f"{start}{f' {"menos" if back else "y"} {words}' if minutes else ''}."


def french(hour: int, minute: int) -> str:
    back = minute > 30 and minute % 5 == 0
    hour = (hour + back) % 24
    plain = "une heure" if hour % 12 == 1 else f"{number(hour % 12, 'fr')} heures"
    start = {0: "minuit", 12: "midi"}.get(hour, plain)
    minutes = 60 - minute if back else minute
    half = "demi" if hour % 12 == 0 else "demie"
    # Minutes are feminine: "vingt et une".
    words = number(minutes, "fr") + "e" * (minutes % 10 == 1 and minutes != 11)
    special = {0: "", 15: " moins le quart" if back else " et quart", 30: f" et {half}"}
    return f"Il est {start}{special.get(minutes, f'{" moins" if back else ""} {words}')}."


def portuguese(hour: int, minute: int, language: str) -> str:
    """Portugal says "menos", Brazil "para as"."""
    back = minute > 30 and minute % 5 == 0
    hour = (hour + back) % 24
    feminine = {1: "uma", 2: "duas"}.get(hour % 12) or number(hour % 12, language)
    name_ = {0: "meia-noite", 12: "meio-dia"}.get(hour, feminine)
    be = "É" if hour % 12 in (0, 1) else "São"
    if minute == 0:
        return f"{be} {name_}{'' if hour % 12 == 0 else ' hora' if hour % 12 == 1 else ' horas'}."
    if back and language == "pt_BR":
        article = {0: "a", 12: "o"}.get(hour, "a" if hour % 12 == 1 else "as")
        return f"São {number(60 - minute, language)} para {article} {name_}."
    minutes = 60 - minute if back else minute
    quarter = "um quarto" if language == "pt_PT" else "quinze"
    words = {1: "um minuto", 15: quarter, 30: "meia"}.get(minutes, number(minutes, language))
    return f"{be} {name_} {'menos' if back else 'e'} {words}."


def say_date(day: date, language: str) -> str:
    weekday, month = name(day, "EEEE", language), name(day, "MMMM", language)
    if language == "en":
        return f"Today is {weekday}, the {num2words(day.day, to='ordinal')} of {month}."
    first = {"it": "primo", "fr": "premier", "pt_PT": "primeiro", "pt_BR": "primeiro"}.get(language)
    number_ = first if first and day.day == 1 else number(day.day, language)
    begin = {"it": "Oggi è", "es": "Hoy es", "fr": "Nous sommes le"}.get(language, "Hoje é")
    return f"{begin} {weekday}{', ' if language[:2] in ('es', 'pt') else ' '}{number_}" + (
        f" de {month}." if language[:2] in ("es", "pt") else f" {month}."
    )


# --- Ours ends

LANGUAGES = {
    "en": english,
    "it": italian,
    "es": spanish,
    "fr": french,
    "pt_PT": lambda hour, minute: portuguese(hour, minute, "pt_PT"),
    "pt_BR": lambda hour, minute: portuguese(hour, minute, "pt_BR"),
}
STARTS = ("It's a ", "It's ", "Sono ", "È ", "Son ", "Es ", "Il est ", "É ", "São ")
SHOWN = [
    (0, 0), (0, 5), (0, 30), (1, 0), (1, 1), (11, 45), (12, 0), (12, 30), (12, 45), (13, 40),
    (14, 7), (14, 21), (14, 35), (14, 37), (14, 45), (21, 21), (23, 45),
]  # fmt: skip


def bare(sentence: str) -> str:
    start = next((s for s in STARTS if sentence.startswith(s)), "")
    return sentence.removeprefix(start).removesuffix(".")


def main() -> None:
    print(
        "## Times\n\n| | English | Italian | Spanish | French | Portugal | Brazil |\n|---|---|---|---|---|---|---|"
    )
    for hour, minute in SHOWN:
        cells = [say(hour, minute) for say in LANGUAGES.values()]
        print(f"| {time(hour, minute):%H:%M} | {' | '.join(cells)} |")
    print(
        "\n## Dates\n\n| | English | Italian | Spanish | French | Portugal | Brazil |\n|---|---|---|---|---|---|---|"
    )
    for day in (date(2027, 1, 1), date(2026, 3, 8), date(2026, 8, 21), date(2026, 12, 29)):
        print(f"| {day} | {' | '.join(say_date(day, language) for language in LANGUAGES)} |")

    print("\n## Compared with chronologia, all 1440 minutes")
    for language, say in LANGUAGES.items():
        differences: dict[int, list[str]] = {}
        for hour in range(24):
            for minute in range(60):
                own = bare(say(hour, minute))
                other = spoken_time(
                    language.replace("_", "-"),
                    hour,
                    minute,
                    clock="12h",
                    style="phrase",
                    standalone=True,
                )
                if own != other:
                    text = f"{time(hour, minute):%H:%M} {own} / {other}"
                    differences.setdefault(minute, []).append(text)
        total = sum(map(len, differences.values()))
        print(f"\n**{language}:** {1440 - total} the same, {total} different.")
        for minute, texts in differences.items():
            print(f"- minute {minute}, {len(texts)} times: {texts[len(texts) // 2]}")


if __name__ == "__main__":
    main()
