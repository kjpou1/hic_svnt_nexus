"""Properties of the texts that Nexus gives to a model. Whether they work is an evaluation."""

import ast
from dataclasses import replace
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from hic_svnt_nexus.core import prompts
from hic_svnt_nexus.core.config import InferenceConfig
from hic_svnt_nexus.core.runtime import _generation_policy, _voice_policy
from hic_svnt_nexus.harness.routing_prompt import RoutingPrompt
from hic_svnt_nexus.prompts import load_prompt
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.translation.prompt import build_prompt
from hic_svnt_nexus.skills.translation.skill import TranslationSkill

PACKAGE = Path(__file__).parents[2] / "src/hic_svnt_nexus"
FILES = PACKAGE / "prompts"


def test_every_prompt_is_the_one_that_was_tried() -> None:
    """Another wording is another prompt. Change a value only together with a decision."""
    skills = [DateTimeSkill(ZoneInfo("UTC")), TranslationSkill()]
    identities = [
        _generation_policy(InferenceConfig()).identity,
        _voice_policy(InferenceConfig()).identity,
        RoutingPrompt.build(skills, prompts.ROUTING).identity,
        build_prompt("x", "it").identity,
    ]
    assert {identity.name: identity.fingerprint for identity in identities} == {
        "conversation.chat": "ddd27b447c04",
        "conversation.voice": "c7ccd2a0aed7",
        "routing": "eb26efe1d83f",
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
