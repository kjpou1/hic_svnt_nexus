"""Settings that belong to the ``ollama_native`` adapter alone."""

# Makes Pyright fail if a type error that is expected below no longer occurs.
# pyright: reportUnnecessaryTypeIgnoreComment=true

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from hic_svnt_nexus.core.config import (
    ConfigurationError,
    InferenceProfile,
    OllamaOptions,
    load_settings,
)

SECRET = "skmarker5ecret"
PROFILE = {"provider": "ollama", "adapter": "ollama_native", "base_url": "http://localhost:11434"}
TOML = """
[inference.profiles.ollama]
provider = "ollama"
adapter = "ollama_native"
base_url = "http://localhost:11434"
"""
OPTIONS = "[inference.profiles.ollama.ollama_options]\n"
VARIABLE = "NEXUS_INFERENCE__PROFILES__OLLAMA__OLLAMA_OPTIONS__"


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.upper().startswith(("NEXUS_", "PYDANTIC_SETTINGS_")):
            monkeypatch.delenv(name)


def load(tmp_path: Path, options: str) -> OllamaOptions | None:
    file = tmp_path / "nexus.toml"
    file.write_text(TOML + options)
    return load_settings(file).inference.profiles["ollama"].ollama_options


def test_options_are_optional(tmp_path: Path) -> None:
    assert load(tmp_path, "") is None
    assert load(tmp_path, OPTIONS) == OllamaOptions(think=None, num_ctx=None)


def test_options_are_read_from_the_file(tmp_path: Path) -> None:
    options = load(tmp_path, OPTIONS + "think = false\nnum_ctx = 4096")
    assert options is not None
    assert options.think is False
    assert options.num_ctx == 4096


def test_variables_override_single_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Variables hold text, which must become the declared type."""
    monkeypatch.setenv(f"{VARIABLE}THINK", "false")
    assert load(tmp_path, OPTIONS + "think = true\nnum_ctx = 4096") == OllamaOptions(
        think=False, num_ctx=4096
    )
    monkeypatch.setenv(f"{VARIABLE}NUM_CTX", "8192")
    options = load(tmp_path, "")
    assert options is not None
    assert options.think is False
    assert options.num_ctx == 8192


@pytest.mark.parametrize(
    "options",
    [
        {"think": 0},
        {"think": 1},
        {"think": 1.0},
        {"think": "high"},
        {"num_ctx": True},
        {"num_ctx": 4096.0},
        {"num_ctx": 0},
        {"num_ctx": -1},
        {"num_ctx": "many"},
        {"num_predict": 1},
    ],
)
def test_wrong_options_are_refused(options: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        OllamaOptions.model_validate(options)


@pytest.mark.parametrize("adapter", ["openai_compatible", "anthropic_native"])
@pytest.mark.parametrize("options", [{}, {"think": False}])
def test_other_adapters_refuse_the_options(adapter: str, options: dict[str, object]) -> None:
    profile = PROFILE | {"adapter": adapter}
    InferenceProfile.model_validate(profile)
    with pytest.raises(ValidationError, match="needs the ollama_native adapter"):
        InferenceProfile.model_validate(profile | {"ollama_options": options})


def test_options_cannot_be_changed() -> None:
    options = OllamaOptions(think=False)
    with pytest.raises(ValidationError, match="frozen"):
        options.think = True


def test_pyright_rejects_wrong_options() -> None:
    """The comments below fail the type check if Pyright stops reporting the errors."""
    with pytest.raises(ValidationError):
        OllamaOptions(think=1)  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValidationError):
        OllamaOptions(num_ctx=1.5)  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValidationError):
        OllamaOptions(num_predict=1)  # pyright: ignore[reportCallIssue]


def test_errors_locate_the_option_without_its_value(tmp_path: Path) -> None:
    for line, expected in [
        ("think = 1", "ollama_options.think: think must be true or false"),
        ("num_ctx = true", "ollama_options.num_ctx: num_ctx must be a positive integer"),
        (f'think = "{SECRET}"', "ollama_options.think: bool_parsing"),
        (f"{SECRET} = 1", "ollama_options.<name>: extra_forbidden"),
    ]:
        with pytest.raises(ConfigurationError) as caught:
            load(tmp_path, OPTIONS + line)
        assert str(caught.value) == f"inference.profiles.<name>.{expected}"
