"""Puts together the instructions for conversations and for routing.

The texts are in ``hic_svnt_nexus/prompts``. Changing one changes its fingerprint in the
records, and what was measured with the earlier one no longer applies. The descriptions of
skills belong to the skills.
"""

import re
from collections.abc import Iterable
from dataclasses import replace

from hic_svnt_nexus.harness.prompts import AfterTools
from hic_svnt_nexus.harness.routing_prompt import NoSkill, RoutingPolicy
from hic_svnt_nexus.harness.tools.contract import ToolDefinition
from hic_svnt_nexus.prompts import load_prompt

_LANGUAGES = {"en": "English", "it": "Italian", "es": "Spanish"}

# Keep it in every prompt that answers a conversation. Without it, the model invented times and
# dates (EXP-019). It must be true for the runs that get it.
ABILITIES = load_prompt("conversation/abilities")
CHAT = f"{load_prompt('conversation/system')} {ABILITIES}"
# Instead of ABILITIES, for runs that have tools: see ``describe_abilities``.
_TOOLS = load_prompt("conversation/tools")
# Lines of the list in _TOOLS. A short list with the names of the tools works much better than
# rules in sentences (EXP-023).
_WEB_SEARCH = load_prompt("conversation/web-search")
_OTHER_TOOL = load_prompt("conversation/other-tool")
# Otherwise, a model searches for the news of the year in which it was trained.
TODAY = load_prompt("conversation/today")
# An answer is heard and not read, and each character takes time to be spoken.
VOICE = f"{load_prompt('conversation/voice-system')} {ABILITIES}"
# For spoken runs that have tools. With the instructions of VOICE in front, the model answered at
# once instead of searching, so how to speak comes after the list of tools (EXP-024).
_VOICE_TOOLS = load_prompt("conversation/voice-tools-system")
_VOICE_TOOLS_STYLE = load_prompt("conversation/voice-tools-style")
# With the results of the tools: to be read, or to be heard (EXP-018, EXP-024).
AFTER_TOOLS = AfterTools(
    result=load_prompt("conversation/after-tools/result"),
    answer_now=load_prompt("conversation/after-tools/answer-now"),
    question=load_prompt("conversation/after-tools/question"),
    long_question=load_prompt("conversation/after-tools/long-question"),
    today=load_prompt("conversation/after-tools/today"),
    no_date_ahead=load_prompt("conversation/after-tools/no-date-ahead"),
    dates_ahead=load_prompt("conversation/after-tools/dates-ahead"),
    style=load_prompt("conversation/after-tools/written"),
)
VOICE_AFTER_TOOLS = replace(AFTER_TOOLS, style=load_prompt("conversation/after-tools/spoken"))
# Otherwise, a model may stay with the language of earlier turns.
_VOICE_LANGUAGE = load_prompt("conversation/voice-language")
VOICE_LANGUAGES = {code: _VOICE_LANGUAGE.format(language=name) for code, name in _LANGUAGES.items()}

ROUTING = RoutingPolicy(
    instruction=load_prompt("routing/system"),
    # In this order. The descriptions name no examples: each could be something that a later
    # skill does (EXP-021).
    no_skill={
        # Also answered by the conversation. Without a label of its own, "when is Christmas" was
        # taken for a question about today or yesterday (EXP-023).
        "when_question": NoSkill("no_match", load_prompt("routing/labels/when_question")),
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
# While tools are permitted: otherwise, a request to look something up could be
# called an unsupported action, and would never reach them.
ROUTING_WITH_TOOLS = replace(
    ROUTING,
    no_skill={
        **ROUTING.no_skill,
        "general_question": NoSkill(
            "no_match", load_prompt("routing/labels/general_question_with_tools")
        ),
    },
)


def describe_abilities(tools: Iterable[ToolDefinition]) -> str:
    """Say what a model can do in a run with these tools, and nothing that it cannot do."""
    offered = tuple(tools)
    if not offered:
        return ABILITIES
    lines = [
        (_WEB_SEARCH if can_search_web([tool]) else _OTHER_TOOL).format(tool=tool.name)
        for tool in offered
    ]
    checklist = "\n".join(f"{number}. {line}" for number, line in enumerate(lines, 1))
    return _TOOLS.format(checklist=checklist)


def adapt_to_tools(prompt: str, tools: Iterable[ToolDefinition]) -> str:
    """Replace the usual abilities in ``prompt``, which may also be one of the user."""
    offered = tuple(tools)
    if not offered:
        return prompt
    return f"{prompt.removesuffix(ABILITIES).rstrip()}\n\n{describe_abilities(offered)}"


def describe_voice_with_tools(tools: Iterable[ToolDefinition]) -> str:
    """Return the instruction for a spoken run with these tools, of which there is at least one."""
    return f"{_VOICE_TOOLS}\n\n{describe_abilities(tools)}\n\n{_VOICE_TOOLS_STYLE}"


def can_search_web(tools: Iterable[ToolDefinition]) -> bool:
    """Judge by the words of each tool, because none has to say what kind it is.

    It permits nothing. A person has done that, for the voice separately, and a wrong guess gives
    the model other advice. The voice can use no other kind of tool, whatever was approved.
    """
    return any(
        "search" in re.split(r"[^a-z0-9]+", tool.name.lower())
        and re.search(r"\b(web|internet)\b", tool.description.lower())
        for tool in tools
    )
