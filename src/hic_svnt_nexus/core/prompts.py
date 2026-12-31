"""Puts together the instructions for conversations and for routing.

The texts are in ``hic_svnt_nexus/prompts``. Changing one changes its fingerprint in the
records, and what was measured with the earlier one no longer applies. The descriptions of
skills belong to the skills.
"""

from hic_svnt_nexus.harness.routing_prompt import NoSkill, RoutingPolicy
from hic_svnt_nexus.prompts import load_prompt

_LANGUAGES = {"en": "English", "it": "Italian", "es": "Spanish"}

# Keep it in every prompt that answers a conversation. Without it, the model invented times and
# dates (EXP-019). It must be true for the runs that get it.
ABILITIES = load_prompt("conversation/abilities")
CHAT = f"{load_prompt('conversation/system')} {ABILITIES}"
# An answer is heard and not read, and each character takes time to be spoken.
VOICE = f"{load_prompt('conversation/voice-system')} {ABILITIES}"
# Otherwise, a model may stay with the language of earlier turns.
_VOICE_LANGUAGE = load_prompt("conversation/voice-language")
VOICE_LANGUAGES = {code: _VOICE_LANGUAGE.format(language=name) for code, name in _LANGUAGES.items()}

ROUTING = RoutingPolicy(
    instruction=load_prompt("routing/system"),
    # In this order. The descriptions name no examples: each could be something that a later
    # skill does (EXP-021).
    no_skill={
        "general_question": NoSkill("no_match", load_prompt("routing/labels/general_question")),
        "unsupported_action": NoSkill(
            "unsupported", load_prompt("routing/labels/unsupported_action")
        ),
        "ambiguous": NoSkill("ambiguous", load_prompt("routing/labels/ambiguous")),
        "uncertain": NoSkill("uncertain", load_prompt("routing/labels/uncertain")),
    },
    language_question=load_prompt("routing/request-language"),
    languages=_LANGUAGES,
)
