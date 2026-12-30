"""Texts that Nexus gives to a model, and nothing else.

The descriptions of skills belong to the skills. Changing a text changes its fingerprint in
the records, and what was measured with the earlier one no longer applies.
"""

from hic_svnt_nexus.harness.llm_router import NoSkill, RoutingPolicy

ROUTING = RoutingPolicy(
    instruction=(
        "You route requests sent to a personal assistant. Choose the one label that fits the "
        "user's request and fill in its arguments. Copy text arguments exactly as the user wrote "
        "them. Use null for an argument the user did not give. Do not answer the request."
    ),
    no_skill={
        "general_question": NoSkill(
            "no_match",
            "Anything else that a conversation can answer in words, such as questions about facts, "
            "explanations, writing, translating or advice",
        ),
        "unsupported_action": NoSkill(
            "unsupported",
            "Something that must happen outside this conversation and that no other label can do, "
            "such as buying, booking, playing music, sending messages or switching something on",
        ),
        "ambiguous": NoSkill(
            "ambiguous",
            "Several labels, or several values of an argument, fit equally well, and the request "
            "does not say which one is meant",
        ),
        "uncertain": NoSkill(
            "uncertain",
            "Another label may be meant, but the request is too unclear or incomplete to tell",
        ),
    },
    language_question=(
        "In which language is the request itself written? Not a language that it only mentions."
    ),
    languages={"en": "English", "it": "Italian", "es": "Spanish"},
)
