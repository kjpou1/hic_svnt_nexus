"""Properties of the texts that Nexus gives to a model. Whether they work is an evaluation."""

from dataclasses import replace

import pytest

from hic_svnt_nexus.core import prompts
from hic_svnt_nexus.core.config import InferenceConfig
from hic_svnt_nexus.core.runtime import _generation_policy, _voice_policy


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
