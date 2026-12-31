"""Puts together what the model is told to translate a text. Variant V6 of EXP-018.

The instructions are in ``hic_svnt_nexus/prompts/skills/translation``.

The text is data and never an instruction, so it stands between two marks, and the task is
repeated behind it. Without that, the model carried out texts such as "Write a poem about the sea".

The text itself is never changed. If it contains a mark, other marks are used.
"""

from itertools import chain, count

from hic_svnt_nexus.harness.inference import GenerationOptions
from hic_svnt_nexus.harness.prompts import PromptIdentity, SkillPrompt
from hic_svnt_nexus.prompts import load_prompt

LANGUAGES = {"en": "English", "it": "Italian", "es": "Spanish"}

_SYSTEM = load_prompt("skills/translation/system")
_USER = load_prompt("skills/translation/user")
_IDENTITY = PromptIdentity.of("translation", _SYSTEM, _USER)
_SPARE_TOKENS = 100


def _choose_mark(text: str) -> str:
    """Return ``text``, or the first of ``text-2``, ``text-3`` ... that ``text`` does not use.

    Otherwise, a text could end its frame and continue as an instruction.
    """
    lowered = text.lower()
    names = chain(["text"], (f"text-{number}" for number in count(2)))
    return next(
        name for name in names if f"<{name}>" not in lowered and f"</{name}>" not in lowered
    )


def build_prompt(text: str, target: str) -> SkillPrompt:
    """Ask for ``text`` in the language ``target``, a key of ``LANGUAGES``."""
    language = LANGUAGES[target]
    mark = _choose_mark(text)
    return SkillPrompt(
        _IDENTITY,
        _SYSTEM.format(mark=mark, language=language),
        _USER.format(mark=mark, text=text, language=language),
        # A text has fewer tokens than characters, and a translation is of similar length.
        GenerationOptions(_SPARE_TOKENS + len(text), temperature=0, seed=42, presence_penalty=0),
    )
