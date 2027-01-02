"""What the results of an evaluation say about its configuration. No model is asked."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
import translation_evaluation as evaluation
from evaluation_settings import (
    PERMITTED,
    UnexplainedChangeError,
    describe_settings,
    flatten,
    list_overrides,
)
from fixtures.ollama_server import ollama_serving
from test_translation_evaluation import CASE, Model, found, rows, translate, write

from hic_svnt_nexus.core.config import LlmRoutingConfig, RoutingConfig, Settings, load_settings
from hic_svnt_nexus.core.prompts import CHAT
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.prompts import fingerprint

SNAPSHOT = evaluation.RESULTS / "20261231T075621Z-d5f29af.jsonl"
# Every setting that the evaluation sets has another value here, and all else that a person
# may have configured has a word that must never be in a result.
PRIVATE = """
app_name = "secret-app"
[backend]
host = "secret-host.local"
port = 8123
frontend_dir = "/secret/frontend"
send_timeout = 3
[assistant]
timezone = "Pacific/Auckland"
max_conversations = 7
[inference]
enabled = false
active_profile = "secret_profile"
system_prompt = "You are secret-prompt."
max_output_tokens = 321
[inference.profiles.secret_profile]
provider = "ollama"
adapter = "ollama_native"
base_url = "{url}"
model = "scripted"
[inference.profiles.secret_cloud]
provider = "secret_provider"
adapter = "openai_compatible"
base_url = "https://secret-service.example/v1"
api_key_env = "SECRET_KEY"
[[devices]]
id = "secret-device"
name = "Secret Room"
host = "secret-device.local"
port = 10700
[voice]
enabled = true
min_language_probability = 0.5
[voice.listening]
end_silence = 1.5
[voice.diagnostics]
enabled = true
retention_hours = 99
max_megabytes = 3
[voice.vad]
detector = "webrtc"
[voice.stt]
base_url = "http://localhost:9111"
[voice.tts]
base_url = "http://localhost:9222"
reference_audio = "/secret/voice.wav"
reference_text = "/secret/voice.txt"
[skills.datetime]
language_mode = "fixed"
languages = ["it"]
voice_mode = "fixed"
voices = ["secret-voice"]
[observability.jsonl]
enabled = false
path = "data/secret.jsonl"
max_bytes = 12345
max_files = 9
[observability.langsmith]
enabled = true
api_key_env = "SECRET_TRACING_KEY"
agent_id = "secret-agent"
"""
PRIVATE_WORDS = ("secret", "auckland", "localhost", "127.0.0.1")
# Only where there are no times and hashes, which can have the same digits.
PRIVATE_NUMBERS = ("8123", "9111", "9222", "10700")


def private_settings(tmp_path: Path, url: str = "http://localhost:11434") -> Settings:
    return load_settings(write_private(tmp_path, url))


def write_private(tmp_path: Path, url: str) -> Path:
    config = tmp_path / "nexus.toml"
    config.write_text(PRIVATE.replace("{url}", url), encoding="utf-8")
    return config


def by_setting(configuration: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {entry["setting"]: entry for entry in configuration["overrides"]}


def test_overrides_are_calculated_with_their_reasons(tmp_path: Path) -> None:
    configuration = evaluation.describe_configuration(private_settings(tmp_path), 43)
    overrides = by_setting(configuration)
    assert overrides["routing.llm.enabled"] == {
        "setting": "routing.llm.enabled",
        "configured": False,
        "used": True,
        "changed": True,
        "reason": "translations are routed by the model",
    }
    used = {name: (entry["configured"], entry["used"]) for name, entry in overrides.items()}
    assert used["assistant.max_conversations"] == (7, 43)
    assert used["devices"] == ("withheld", "none")
    assert used["backend"] == ("withheld", "defaults")
    assert used["voice.tts"] == ("withheld", "none")
    assert used["skills.datetime.voice_mode"] == ("fixed", "default")
    assert used["skills.datetime.voices"] == ("withheld", "none")
    assert used["observability.jsonl.path"] == ("withheld", "withheld")


def test_each_reason_belongs_to_something_that_the_evaluation_sets(tmp_path: Path) -> None:
    """Otherwise the results would name a setting that was never enforced."""
    overrides = by_setting(evaluation.describe_configuration(private_settings(tmp_path), 43))
    assert [name for name, entry in overrides.items() if not entry["changed"]] == []


def test_a_setting_that_already_agrees_is_listed_as_unchanged(tmp_path: Path) -> None:
    settings = evaluation.prepare_settings(private_settings(tmp_path), 43)
    configuration = evaluation.describe_configuration(settings, 43)
    assert configuration["overrides"]
    for entry in configuration["overrides"]:
        assert (entry["changed"], entry["configured"]) == (False, entry["used"])
    report = evaluation.describe(rows((CASE, "right", found()), **configuration))
    assert "was changed for the evaluation in 0 places" in report
    assert "already so: `routing.llm.enabled`" in report


def test_a_change_without_a_reason_is_refused_without_its_value(tmp_path: Path) -> None:
    settings = private_settings(tmp_path)
    used = evaluation.prepare_settings(settings, 43).model_copy(update={"app_name": "secret-new"})
    with pytest.raises(UnexplainedChangeError) as raised:
        list_overrides(settings, used, evaluation.REASONS)
    assert str(raised.value).endswith("without a reason: app_name")


def test_an_unexplained_change_ends_the_evaluation_before_any_contact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def check_model(profile: object) -> dict[str, Any]:
        pytest.fail("the service must not be asked")

    monkeypatch.setattr(evaluation, "check_model", check_model)
    monkeypatch.delitem(evaluation.REASONS, "routing.llm.enabled")
    config = write_private(tmp_path, "http://localhost:11434")
    output = tmp_path / "results"
    assert evaluation.main(["run", "--config", str(config), "--output", str(output)]) == 2
    assert "without a reason: routing.llm.enabled" in capsys.readouterr().err
    assert not output.exists()


def test_effective_settings_are_those_that_were_used(tmp_path: Path) -> None:
    effective = evaluation.describe_configuration(private_settings(tmp_path), 43)["effective"]
    assert effective["routing.llm.enabled"] is True
    assert effective["inference.max_output_tokens"] == 321
    assert effective["inference.system_prompt"] == f"prompt {fingerprint('You are secret-prompt.')}"
    assert effective["voice.languages"] == ["en", "it", "es"]
    assert effective["skills.datetime.languages"] == ["it"]
    # The same name as in the records of model calls.
    default = evaluation.describe_configuration(Settings(), 43)["effective"]
    assert default["inference.system_prompt"] == f"prompt {fingerprint(CHAT)}"


def test_no_private_value_is_described(tmp_path: Path) -> None:
    settings = private_settings(tmp_path)
    every_setting = tuple(flatten(settings))
    described = [
        evaluation.describe_configuration(settings, 43),
        # Also if somebody lists a setting without thinking about it.
        describe_settings(settings, every_setting),
    ]
    text = json.dumps(described).lower()
    assert [word for word in PRIVATE_WORDS + PRIVATE_NUMBERS if word in text] == []


def test_every_setting_was_considered(tmp_path: Path) -> None:
    """A new setting fails here until somebody decides whether the results have to name it."""
    elsewhere = {
        # In "settings" of the results, as before.
        "inference.active_profile",
        "inference.profiles",
        "routing.llm.timeout",
        "assistant.step_timeout",
        # The commit says more, and the time zone is private and decides about no translation.
        "app_name",
        "app_version",
        "assistant.timezone",
        # A private path, and not used: an evaluation has a temporary workspace.
        "workspace.root",
    }
    named = [name.replace("*", "datetime") for name in (*evaluation.REASONS, *evaluation.EFFECTIVE)]
    forgotten = {
        name
        for name in flatten(private_settings(tmp_path))
        if name not in elsewhere
        and not any(name == other or name.startswith(f"{other}.") for other in named)
    }
    assert forgotten == set()


def test_only_simple_values_are_permitted() -> None:
    """Their types cannot hold a text that somebody has written."""
    schema = Settings.model_json_schema()

    def resolve(node: dict[str, Any]) -> dict[str, Any]:
        while "$ref" in node:
            node = schema["$defs"][node["$ref"].rsplit("/", 1)[1]]
        return node

    for name in PERMITTED:
        node = schema
        for part in name.split("."):
            node = resolve(node)
            if part == "*":
                (node,) = node["patternProperties"].values()
            else:
                node = node["properties"][part]
        node = resolve(node)
        node = resolve(node["items"]) if node.get("type") == "array" else node
        assert node["type"] in ("boolean", "integer", "number") or "enum" in node, name


# Results


async def test_a_result_has_the_configuration_and_nothing_private(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The whole command, with a scripted model."""
    used: list[Settings] = []
    create = NexusRuntime.__init__

    def note(runtime: NexusRuntime, settings: Settings, *args: Any, **options: Any) -> None:
        used.append(settings)
        create(runtime, settings, *args, **options)

    async def check_model(profile: object) -> dict[str, Any]:
        return {"name": "scripted", "digest": "1" * 64, "ollama": "0"}

    monkeypatch.setattr(NexusRuntime, "__init__", note)
    monkeypatch.setattr(evaluation, "check_model", check_model)
    monkeypatch.setattr(evaluation, "load_cases", lambda: [CASE])
    output = tmp_path / "results"
    async with ollama_serving(Model(translate("Italian"))) as model:
        config = write_private(tmp_path, model.url)
        arguments = ["run", "--runs", "2", "--config", str(config), "--output", str(output)]
        # It has loops of its own.
        assert await asyncio.to_thread(evaluation.main, arguments) == 0
    (result,) = output.glob("*.jsonl")
    head, *results, end = evaluation.read_results(result)
    # What is described is what the runtime got.
    assert head["effective"] == describe_settings(used[0], evaluation.EFFECTIVE)
    unchanged = list_overrides(used[0], used[0], evaluation.REASONS)
    assert [e["used"] for e in head["overrides"]] == [e["used"] for e in unchanged]
    assert (head["format"], head["entry_point"]) == (1, "text_engine")
    # What was recorded before is still there.
    assert head["model"] == {"name": "scripted", "digest": "1" * 64, "ollama": "0"}
    assert head["source"].keys() == {"commit", "dirty", "python", "httpx"}
    assert [len(data["sha256"]) for data in head["datasets"]] == [64, 64]
    assert head["settings"]["routing_timeout"] == 10
    assert end["prompts"].keys() == {"routing", "translation"}
    assert [r["verdict"] for r in results] == ["right", "right"]
    report = result.with_suffix(".md").read_text(encoding="utf-8")
    assert "| `routing.llm.enabled` | False | True | translations are routed" in report
    for text in (result.read_text(encoding="utf-8"), report):
        assert [word for word in PRIVATE_WORDS if word in text.lower()] == []


def test_the_snapshot_of_2026_12_31_is_still_readable_and_comparable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = evaluation.read_results(SNAPSHOT)
    assert "were not recorded" in evaluation.describe(old)
    configuration = evaluation.describe_configuration(Settings(), 127)
    new = write(tmp_path / "new.jsonl", [old[0] | configuration, *old[1:]])
    assert evaluation.main(["compare", str(SNAPSHOT), new]) == 0
    report = capsys.readouterr().out
    # One line for each new field, and nothing else differs.
    assert "Differences of the configuration: 3**" in report
    for field in ("entry point", "overrides", "effective"):
        assert f"- {field}: not recorded -> recorded" in report
    assert evaluation.main(["compare", str(SNAPSHOT), str(SNAPSHOT)]) == 0
    assert "Differences of the configuration: 0**" in capsys.readouterr().out


def test_a_comparison_names_settings_that_were_used_differently() -> None:
    right = (CASE, "right", found())
    before = Settings()
    after = Settings(
        assistant=before.assistant.model_copy(update={"max_turns": 3}),
        # Enforced anyway, so it is no difference between the two evaluations.
        routing=RoutingConfig(llm=LlmRoutingConfig(enabled=True)),
    )
    old, new = (
        rows(right, **evaluation.describe_configuration(settings, 43))
        for settings in (before, after)
    )
    assert evaluation.compare(old, new).changes == ["effective assistant.max_turns: 50 -> 3"]
    longer = rows(right, **evaluation.describe_configuration(before, 127))
    assert evaluation.compare(old, longer).changes == ["set assistant.max_conversations: 43 -> 127"]
