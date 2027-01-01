"""Properties of the texts that Nexus gives to a model. Whether they work is an evaluation."""

import ast
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from hic_svnt_nexus.core import prompts
from hic_svnt_nexus.core.config import InferenceConfig, Settings
from hic_svnt_nexus.core.runtime import (
    NexusRuntime,
    _generation_policy,
    _tool_policy,
    _voice_policy,
)
from hic_svnt_nexus.harness.routing_prompt import RoutingPrompt
from hic_svnt_nexus.harness.skill import DescribedSkill
from hic_svnt_nexus.harness.tools.contract import ToolDefinition, ToolResult
from hic_svnt_nexus.prompts import load_prompt
from hic_svnt_nexus.skills.datetime.clock import LocalClock
from hic_svnt_nexus.skills.translation.prompt import build_prompt

OTHER = ToolDefinition("home__lights", "Lists the lights.", {})
CLOCK = LocalClock(ZoneInfo("Europe/Rome"), lambda: datetime(2026, 12, 31, 23, 20, tzinfo=UTC))
SEARCH = ToolDefinition("tavily__tavily_search", "Search the web for current information.", {})


class ScriptedTool:
    def __init__(self, definition: ToolDefinition) -> None:
        self.definition = definition

    async def execute(self, arguments: Mapping[str, object]) -> ToolResult:
        raise AssertionError


PACKAGE = Path(__file__).parents[2] / "src/hic_svnt_nexus"
FILES = PACKAGE / "prompts"


def test_every_prompt_is_the_one_that_was_tried() -> None:
    """Another wording is another prompt. Change a value only together with a decision."""
    skills = [s for s in NexusRuntime(Settings()).skills if isinstance(s, DescribedSkill)]
    identities = [
        _generation_policy(InferenceConfig()).identity,
        _voice_policy(InferenceConfig()).identity,
        _tool_policy(_generation_policy(InferenceConfig()), CLOCK, [ScriptedTool(SEARCH)]).identity,
        _tool_policy(
            _voice_policy(InferenceConfig()), CLOCK, [ScriptedTool(SEARCH)], spoken=True
        ).identity,
        RoutingPrompt.build(skills, prompts.ROUTING).identity,
        build_prompt("x", "it").identity,
    ]
    with_tools = RoutingPrompt.build(skills, prompts.ROUTING_WITH_TOOLS).identity
    assert with_tools.fingerprint == "d23224e97e55"
    # Of every round after the first one.
    later = [
        prompts.AFTER_TOOLS.identify(identities[2]),
        prompts.VOICE_AFTER_TOOLS.identify(identities[3]),
    ]
    assert {identity.name: identity.fingerprint for identity in later} == {
        "conversation.chat.tools.after_tools": "9bbde2627315",
        "conversation.voice.tools.after_tools": "d5234425e9e5",
    }
    assert {identity.name: identity.fingerprint for identity in identities} == {
        "conversation.chat": "ddd27b447c04",
        "conversation.voice": "c7ccd2a0aed7",
        # The short list of EXP-023.
        "conversation.chat.tools": "69dc3997a6fd",
        # How to speak comes last, see EXP-024.
        "conversation.voice.tools": "e61156045b1d",
        "routing": "984a90b2e9a7",
        "translation": "0f7ac7f6e0be",
    }


def loaded_names() -> list[str]:
    """All names that the code passes to ``load_prompt``, which have to be literals."""
    names: list[str] = []
    for file in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "load_prompt":
                [name] = node.args
                assert isinstance(name, ast.Constant), f"{file.name}: not found by a search"
                names.append(str(name.value))
    return names


def test_each_file_is_used_once_and_listed_in_the_readme() -> None:
    texts = [file for file in FILES.rglob("*.md") if file.name != "README.md"]
    names = sorted(file.relative_to(FILES).with_suffix("").as_posix() for file in texts)
    assert sorted(loaded_names()) == names
    readme = (FILES / "README.md").read_text(encoding="utf-8")
    for name in names:
        listed = "routing/labels/" if name.startswith("routing/labels/") else f"{name}.md"
        assert f"]({listed})" in readme, name


def test_folders_of_skills_have_their_names() -> None:
    skills = {folder.name for folder in (PACKAGE / "skills").iterdir() if folder.is_dir()}
    assert {folder.name for folder in (FILES / "skills").iterdir()} <= skills


def test_a_text_is_loaded_as_it_is_and_a_missing_one_is_an_error() -> None:
    raw = (FILES / "skills/translation/user.md").read_text(encoding="utf-8")
    assert load_prompt("skills/translation/user") + "\n" == raw
    assert "\n" in load_prompt("skills/translation/user")
    with pytest.raises(FileNotFoundError):
        load_prompt("skills/translation/missing")


@pytest.mark.parametrize("prompt", [prompts.CHAT, prompts.VOICE])
def test_conversations_are_told_what_nexus_cannot_do(prompt: str) -> None:
    # Without this, the model invented times and dates (EXP-019).
    assert prompt.endswith(prompts.ABILITIES)
    assert "no tools" in prompts.ABILITIES
    assert "current time" in prompts.ABILITIES


def test_every_prompt_has_a_name_of_its_own() -> None:
    chat = _generation_policy(InferenceConfig()).identity
    custom = _generation_policy(InferenceConfig(system_prompt="Mine.")).identity
    voice = _voice_policy(InferenceConfig(system_prompt="Mine.")).identity
    assert [chat.name, custom.name, voice.name] == [
        "conversation.chat",
        "conversation.custom",
        "conversation.voice",
    ]
    assert len({chat.fingerprint, custom.fingerprint, voice.fingerprint}) == 3


def test_replaced_prompt_of_the_chat_does_not_reach_voice() -> None:
    policy = _voice_policy(InferenceConfig(system_prompt="Mine."))
    assert policy.system_prompt == prompts.VOICE


def test_languages_are_a_part_of_the_identity() -> None:
    policy = _voice_policy(InferenceConfig())
    changed = replace(policy, language_instructions={"en": "Answer in English."})
    assert changed.identity != policy.identity


def test_abilities_follow_the_tools_of_the_run() -> None:
    assert prompts.describe_abilities([]) == prompts.ABILITIES
    assert prompts.adapt_to_tools(prompts.CHAT, []) == prompts.CHAT
    other = prompts.describe_abilities([OTHER])
    both = prompts.describe_abilities([OTHER, SEARCH])
    assert "You can use the tools" in other
    # Only if there is one.
    assert "News, weather" not in other
    # One line for each tool, with its name.
    assert (
        f"\n1. Exactly what this tool is described to do, and no other line fits: {OTHER.name}\n2. News, weather"
        in both
    )
    assert f"asks you to search: {SEARCH.name}\nIf no line fits" in both


@pytest.mark.parametrize("prompt", [prompts.CHAT, prompts.VOICE, "You are a pirate."])
def test_runs_with_tools_are_not_told_that_there_are_none(prompt: str) -> None:
    # With the usual sentence, the model called nothing (EXP-019).
    adapted = prompts.adapt_to_tools(prompt, [SEARCH])
    assert "You have no tools" not in adapted
    # Who Nexus is, how it answers and in which language stay as they are.
    assert adapted.startswith(prompt.removesuffix(prompts.ABILITIES).rstrip() + "\n\n")


@pytest.mark.parametrize(
    ("name", "description"),
    [
        ("mail__search", "Searches your mail."),
        ("web__research", "Writes a report from the web."),
        ("web__extract", "Reads pages of the web."),
    ],
)
def test_no_other_tool_is_called_a_web_search(name: str, description: str) -> None:
    text = prompts.describe_abilities([ToolDefinition(name, description, {})])
    assert "News, weather" not in text


def test_the_date_comes_only_with_a_web_search_and_is_no_part_of_the_fingerprint() -> None:
    usual = _generation_policy(InferenceConfig())
    policy = _tool_policy(usual, CLOCK, [ScriptedTool(SEARCH)])
    # In the zone of the user, where it is already the next year.
    assert policy.fact.startswith("Today is Friday, 01 January 2027.")
    assert "You do not know the time of day." in policy.fact
    later = LocalClock(ZoneInfo("Europe/Rome"), lambda: datetime(2027, 5, 1, tzinfo=UTC))
    assert _tool_policy(usual, later, [ScriptedTool(SEARCH)]).identity == policy.identity
    assert replace(policy, fact_wording="It is {date}.").identity != policy.identity
    assert _tool_policy(usual, CLOCK, [ScriptedTool(OTHER)]).fact == ""


def test_only_runs_with_tools_have_a_calm_model() -> None:
    policy = _tool_policy(_generation_policy(InferenceConfig()), CLOCK, [ScriptedTool(SEARCH)])
    assert (policy.temperature, policy.presence_penalty) == (0.2, 0)
    for usual in (_generation_policy(InferenceConfig()), _voice_policy(InferenceConfig())):
        assert (usual.temperature, usual.presence_penalty) == (None, None)


def test_only_one_label_differs_while_tools_are_permitted() -> None:
    usual, with_tools = prompts.ROUTING.no_skill, prompts.ROUTING_WITH_TOOLS.no_skill
    assert list(usual) == list(with_tools)
    assert [name for name in usual if usual[name] != with_tools[name]] == ["general_question"]
    assert with_tools["general_question"].outcome == "no_match"
