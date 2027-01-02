"""``config/nexus.example.toml`` has every setting of the schema, no other, and its defaults.

Settings that are left out there are commented, as ``# name = value``. They count here too.
"""

import re
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import BaseModel

from hic_svnt_nexus.core.config import Settings, load_settings

EXAMPLE = Path(__file__).parents[2] / "config" / "nexus.example.toml"
_COMMENTED = re.compile(r"# (\[+[\w.]+\]+(?:\s+#.*)?|\w+ = .+)")
# They have no default, or the file shows something more useful and calls it an example.
_EXAMPLES = {
    "app_version",
    "devices.",
    "inference.active_profile",
    "inference.profiles.*.",
    "inference.system_prompt",
    "skills.*.",
    "voice.stt.base_url",
    "voice.tts.base_url",
    "voice.tts.language_voices.*.reference_",
    "voice.tts.reference_",
    "voice.tts.seed",
    "voice.vad.detector",
}
# Parts of these entries that have a default, and are shown with it.
_LIMITS = ("max_concurrent_generations", "read_timeout", "overall_timeout", "cleanup_timeout")


def uncomment(text: str) -> str:
    """Use every setting, as somebody would who removes each ``# ``."""
    return "\n".join(
        match[1] if (match := _COMMENTED.fullmatch(line)) else line for line in text.splitlines()
    )


def find_model(annotation: Any) -> type[BaseModel] | None:
    """Return the model in ``annotation``, such as in ``Model | None`` or ``dict[str, Model]``."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    return next(filter(None, map(find_model, get_args(annotation))), None)


def list_settings(model: type[BaseModel], prefix: str = "") -> Iterator[tuple[str, Any]]:
    """Yield the name and default of each setting. ``*`` stands for a name that is chosen."""
    for name, field in model.model_fields.items():
        inner = find_model(field.annotation)
        if inner is None:
            default = None if field.is_required() else field.get_default(call_default_factory=True)
            yield prefix + name, default
        else:
            is_named = "dict[" in str(field.annotation)
            yield from list_settings(inner, f"{prefix}{name}.{'*.' if is_named else ''}")


def list_values(content: Mapping[str, Any], known: set[str], prefix: str = "") -> Iterator[Any]:
    """Yield the name and value of each setting in ``content``, named as by ``list_settings``."""
    for name, value in content.items():
        if prefix + name in known:
            yield prefix + name, value
        elif isinstance(value, list):
            for entry in value:  # pyright: ignore[reportUnknownVariableType]
                yield from list_values(entry, known, f"{prefix}{name}.")
        elif isinstance(value, dict):
            is_named = any(key.startswith(f"{prefix}{name}.*.") for key in known)
            entries: list[Any] = list(value.values()) if is_named else [value]  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
            for entry in entries:
                yield from list_values(entry, known, f"{prefix}{name}.{'*.' if is_named else ''}")
        else:
            yield prefix + name, value


@pytest.fixture
def complete(tmp_path: Path) -> Path:
    path = tmp_path / "complete.toml"
    path.write_text(uncomment(EXAMPLE.read_text(encoding="utf-8")), encoding="utf-8")
    return path


def test_every_setting_is_there_and_no_other(complete: Path) -> None:
    known = {name for name, _ in list_settings(Settings)}
    shown = {name for name, _ in list_values(tomllib.loads(complete.read_text()), known)}
    assert known - shown == set(), "missing in config/nexus.example.toml"
    assert shown - known == set(), "obsolete in config/nexus.example.toml"


def test_what_is_commented_would_be_accepted(complete: Path) -> None:
    load_settings(complete)


def test_values_are_the_defaults_unless_called_an_example(complete: Path) -> None:
    defaults = dict(list_settings(Settings))
    compared = 0
    for name, value in list_values(tomllib.loads(complete.read_text()), set(defaults)):
        if name.startswith(tuple(_EXAMPLES)) and not name.endswith(_LIMITS):
            continue
        default = defaults[name]
        expected = list(default) if isinstance(default, tuple) else default  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        same = value == expected or value == str(expected)  # pyright: ignore[reportUnknownArgumentType]
        assert same, f"{name}: {value!r} is shown, and the default is {expected!r}"
        compared += 1
    assert compared > 30


def test_nothing_personal_is_in_the_example() -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    assert not re.search(r"/Users/|/home/|192\.168\.|\b10\.\d+\.\d+\.\d+", text)
    assert not re.search(r"\b(sk|lsv2|tvly)[-_]\w{6}", text)
