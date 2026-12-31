"""Translates what somebody asks for, with one call of the model."""

import re
from collections.abc import Mapping
from typing import Literal

from hic_svnt_nexus.harness.context import RunContext
from hic_svnt_nexus.harness.events import RunFailure
from hic_svnt_nexus.harness.skill import Argument, SkillResult
from hic_svnt_nexus.skills.translation.prompt import build_prompt

NAME = "translation"
# How the user may name a language, in any of the three. A regional name means its base language.
_ALIASES = {
    "en": {
        "english",
        "british english",
        "american english",
        "uk english",
        "us english",
        "inglese",
        "inglese britannico",
        "inglese americano",
        "inglés",
        "ingles",
        "inglesa",
        "inglés británico",
        "inglés americano",
    },
    "it": {"italian", "swiss italian", "italiano", "italiana", "italiano svizzero"},
    "es": {
        "spanish",
        "castilian",
        "castilian spanish",
        "european spanish",
        "mexican spanish",
        "latin american spanish",
        "argentinian spanish",
        "spagnolo",
        "spagnola",
        "castigliano",
        "spagnolo messicano",
        "spagnolo latinoamericano",
        "español",
        "espanol",
        "española",
        "castellano",
        "español mexicano",
        "español latinoamericano",
    },
}
_LANGUAGES = {alias: code for code, aliases in _ALIASES.items() for alias in aliases}
# These may stand around a name. Any other word may turn the meaning around, as in "not Spanish".
_FRAME = {
    "in",
    "into",
    "to",
    "the",
    "language",
    "please",
    "nella",
    "alla",
    "all",
    "a",
    "lingua",
    "l",
    "per",
    "favore",
    "en",
    "al",
    "el",
    "la",
    "idioma",
    "lengua",
    "por",
    "favor",
}

_UNSUPPORTED = {
    "en": "I can only translate into English, Italian and Spanish.",
    "it": "Posso tradurre solo in inglese, italiano e spagnolo.",
    "es": "Solo puedo traducir al inglés, al italiano y al español.",
}


def find_language(name: str) -> str | None:
    """Return the supported language that ``name`` says and nothing else, or ``None``.

    What is negated, contradictory or not known completely is refused, and never guessed.
    """
    words = re.findall(r"\w+", name.lower())
    return _LANGUAGES.get(" ".join(word for word in words if word not in _FRAME))


class TranslationSkill:
    """Answers with the translation only, in the language of the translation.

    ``target_language`` decides that language, and nothing else does.
    ``RunContext.response_language`` is only used to say that a language is not supported.
    """

    name = NAME
    decides_language: Literal[True] = True
    description = (
        "Says given words or sentences in another language. Not for questions about a language "
        "itself."
    )
    arguments = (
        Argument("text", "Which exact words should be translated? Without quotation marks."),
        # A text and not a choice: offered a list, the model took one of it for any other
        # language (EXP-021). A name that does not stand in the request is refused by the router.
        Argument(
            "target_language",
            "Into which language? Its name, as the user wrote it. Null if the user names none.",
        ),
    )

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        text, name = arguments.get("text"), arguments.get("target_language")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("there is no text to translate")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("there is no language to translate into")
        target = find_language(name)
        if target is None:
            language = context.response_language
            if language not in _UNSUPPORTED:
                language = "en"
            return SkillResult(_UNSUPPORTED[language], language)
        if context.model is None:
            raise RunFailure("model_unavailable")
        translation = await context.model.generate(build_prompt(text, target))
        return SkillResult(translation.strip(), target, chose_language=True)
