from pathlib import Path

import pytest
from pydantic import ValidationError

from hic_svnt_nexus.core.config import (
    AssistantConfig,
    JsonlConfig,
    ReconnectConfig,
    Settings,
    load_settings,
)

EXAMPLE = Path(__file__).parents[2] / "config" / "nexus.example.toml"
DEVICE = {"id": "a", "name": "A", "host": "device-a", "port": 16700}


def test_example_configuration_is_valid() -> None:
    settings = load_settings(EXAMPLE)
    assert settings.backend.host == "127.0.0.1"
    assert settings.assistant == AssistantConfig()
    [device] = settings.devices
    assert (device.id, device.host, device.port) == ("donkey-01", "donkey-01", 16700)


def test_supports_multiple_devices() -> None:
    settings = Settings.model_validate({"devices": [DEVICE, DEVICE | {"id": "b"}]})
    assert [device.id for device in settings.devices] == ["a", "b"]


def test_rejects_duplicate_device_ids() -> None:
    with pytest.raises(ValidationError, match="duplicate device ids"):
        Settings.model_validate({"devices": [DEVICE, DEVICE]})


@pytest.mark.parametrize(
    "override",
    [
        {"id": "Not Valid"},
        {"name": " "},
        {"host": ""},
        {"port": 0},
        {"port": 65536},
        {"protocol": "mqtt"},
        {"connect_timeout": 0},
        {"heartbeat_interval": float("inf")},
        {"reconnect": {"initial_delay": 10, "max_delay": 1}},
        {"reconnect": {"multiplier": 0.5}},
        {"unknown": 1},
    ],
)
def test_rejects_invalid_device(override: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"devices": [DEVICE | override]})


def test_environment_overrides_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_BACKEND__PORT", "9001")
    settings = load_settings(EXAMPLE)
    assert settings.backend.port == 9001
    assert settings.backend.host == "127.0.0.1"


@pytest.mark.parametrize(
    "override",
    [
        {"timezone": "Europe/Atlantis"},
        {"timezone": ""},
        {"step_timeout": 0},
        {"max_message_length": 0},
        {"max_conversations": 0},
        {"max_turns": 0},
    ],
)
def test_rejects_invalid_assistant(override: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"assistant": override})


def test_missing_file_is_reported(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="absent.toml"):
        load_settings(tmp_path / "absent.toml")


def test_backoff_is_bounded() -> None:
    policy = ReconnectConfig(initial_delay=1, max_delay=5, multiplier=2)
    delays = [policy.initial_delay]
    for _ in range(4):
        delays.append(policy.next_delay(delays[-1]))
    assert delays == [1, 2, 4, 5, 5]


def test_storage_of_records_is_optional_and_bounded() -> None:
    assert not Settings().observability.jsonl.enabled
    for limit in ({"max_bytes": 9_999}, {"max_files": 1}, {"max_files": 0}):
        with pytest.raises(ValidationError):
            JsonlConfig.model_validate(limit)


@pytest.mark.parametrize(
    "path",
    ["/tmp/requests.jsonl", "../requests.jsonl", "requests.jsonl", "data/../x.jsonl"]
    + ["data/captures/x.jsonl", "data/requests", "data/storage.json", "data"],
)
def test_records_are_stored_in_the_workspace_only(path: str) -> None:
    with pytest.raises(ValidationError, match="in the workspace"):
        JsonlConfig.model_validate({"path": path})
    assert JsonlConfig.model_validate({"path": "data/mine.jsonl"}).path.name == "mine.jsonl"
