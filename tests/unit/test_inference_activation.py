"""Enabled inference is refused by every way of building the application."""

from collections.abc import Callable

import pytest

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core import config
from hic_svnt_nexus.core.config import InferenceConfig, InferenceProfile, Settings
from hic_svnt_nexus.core.runtime import InferenceActivationError, NexusRuntime

PROFILE = InferenceProfile.model_validate(
    {
        "provider": "openrouter",
        "adapter": "openai_compatible",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "any",
        "api_key_env": "OPENROUTER_API_KEY",
    }
)
ENABLED = InferenceConfig(enabled=True, active_profile="cloud", profiles={"cloud": PROFILE})


@pytest.mark.parametrize("build", [NexusRuntime, create_app])
@pytest.mark.parametrize(
    "settings",
    [
        Settings(inference=ENABLED),
        # Copying skips validation.
        Settings().model_copy(update={"inference": ENABLED}),
    ],
)
def test_enabled_inference_is_refused_without_reading_keys(
    monkeypatch: pytest.MonkeyPatch, build: Callable[[Settings], object], settings: Settings
) -> None:
    monkeypatch.setattr(config, "_read_variable", lambda *_: pytest.fail("a key was read"))
    with pytest.raises(InferenceActivationError, match="no inference adapter is implemented"):
        build(settings)


@pytest.mark.parametrize("build", [NexusRuntime, create_app])
def test_configured_but_disabled_inference_is_accepted(
    build: Callable[[Settings], object],
) -> None:
    build(Settings(inference=ENABLED.model_copy(update={"enabled": False})))
