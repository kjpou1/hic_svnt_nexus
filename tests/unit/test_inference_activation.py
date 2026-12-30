"""Which configurations may activate inference, in every way of building the application."""

from collections.abc import Callable

import pytest
from fixtures.ollama import PROFILE
from httpx import ASGITransport, AsyncClient
from pydantic import HttpUrl

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core import config
from hic_svnt_nexus.core.config import (
    BackendConfig,
    InferenceConfig,
    InferenceProfile,
    LlmRoutingConfig,
    RoutingConfig,
    Settings,
)
from hic_svnt_nexus.core.runtime import (
    InferenceActivationError,
    NexusRuntime,
    check_activation,
)

CLOUD = InferenceProfile.model_validate(
    {
        "provider": "openrouter",
        "adapter": "openai_compatible",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "any",
        "api_key_env": "OPENROUTER_API_KEY",
    }
)
REMOTE = PROFILE.model_copy(update={"base_url": HttpUrl("http://192.168.1.2:11434")})
MARKER = "marker.local"


def enabled(profile: InferenceProfile = PROFILE, host: str = "127.0.0.1") -> Settings:
    return Settings(
        backend=BackendConfig(host=host),
        inference=InferenceConfig(enabled=True, active_profile="any", profiles={"any": profile}),
    )


@pytest.mark.parametrize("build", [NexusRuntime, create_app])
@pytest.mark.parametrize(
    ("settings", "reason"),
    [
        pytest.param(enabled(CLOUD), "only the ollama_native adapter", id="cloud"),
        pytest.param(
            enabled(PROFILE.model_copy(update={"api_key_env": "OLLAMA_KEY"})),
            "does not support api_key_env",
            id="credential",
        ),
        pytest.param(enabled(REMOTE), "a loopback host", id="another computer"),
        pytest.param(
            enabled(PROFILE.model_copy(update={"base_url": HttpUrl(f"http://{MARKER}")})),
            "a loopback host",
            id="local name",
        ),
        pytest.param(enabled(host="0.0.0.0"), "reachable from the network", id="all interfaces"),
        pytest.param(enabled(host=MARKER), "reachable from the network", id="named interface"),
        # Copying skips validation.
        pytest.param(
            Settings().model_copy(
                update={"inference": InferenceConfig().model_copy(update={"enabled": True})}
            ),
            "needs an active profile",
            id="no profile",
        ),
        pytest.param(
            enabled(PROFILE.model_copy(update={"max_concurrent_generations": 0})),
            "must be a valid InferenceProfile",
            id="invalid copy",
        ),
    ],
)
def test_activation_is_refused_without_reading_keys_or_quoting_values(
    monkeypatch: pytest.MonkeyPatch,
    build: Callable[[Settings], object],
    settings: Settings,
    reason: str,
) -> None:
    monkeypatch.setattr(config, "_read_variable", lambda *_: pytest.fail("a key was read"))
    with pytest.raises(InferenceActivationError, match=reason) as caught:
        build(settings)
    assert MARKER not in str(caught.value)


@pytest.mark.parametrize("build", [NexusRuntime, create_app])
@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_local_inference_is_accepted(build: Callable[[Settings], object], host: str) -> None:
    profile = PROFILE.model_copy(update={"base_url": HttpUrl(f"http://{host}:11434")})
    build(enabled(profile, host=host.strip("[]")))


@pytest.mark.parametrize("build", [NexusRuntime, create_app])
def test_configured_but_disabled_inference_is_accepted(
    build: Callable[[Settings], object],
) -> None:
    settings = enabled(CLOUD, host="0.0.0.0")
    disabled = settings.inference.model_copy(update={"enabled": False})
    build(settings.model_copy(update={"inference": disabled}))


def with_routing(settings: Settings, timeout: float = 10.0) -> Settings:
    llm = LlmRoutingConfig(enabled=True, timeout=timeout)
    return settings.model_copy(update={"routing": RoutingConfig(llm=llm)})


@pytest.mark.parametrize("build", [NexusRuntime, create_app, check_activation])
@pytest.mark.parametrize(
    ("settings", "reason"),
    [
        (with_routing(Settings()), "needs a model"),
        (with_routing(enabled(), timeout=30.0), "shorter than assistant.step_timeout"),
    ],
)
def test_routing_with_a_model_is_refused_if_it_cannot_work(
    build: Callable[[Settings], object], settings: Settings, reason: str
) -> None:
    with pytest.raises(InferenceActivationError, match=reason):
        build(settings)


def test_routing_with_a_model_is_off_unless_chosen() -> None:
    assert not Settings().routing.llm.enabled
    NexusRuntime(with_routing(enabled()))


async def status(settings: Settings, host: str) -> int:
    transport = ASGITransport(create_app(settings))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return (await client.get("/api/health", headers={"Host": host})).status_code


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "127.0.0.1"])
async def test_local_names_are_served_with_inference(host: str) -> None:
    assert await status(enabled(), host) == 200


@pytest.mark.parametrize("host", ["example.com", "localhost.example.com", "192.168.1.2:8000", ""])
async def test_other_host_names_are_refused_with_inference(host: str) -> None:
    assert await status(enabled(), host) == 400


async def test_host_names_are_not_restricted_without_inference() -> None:
    assert await status(Settings(), "nexus.home.arpa") == 200


async def test_stopping_closes_the_client_for_good() -> None:
    runtime = NexusRuntime(enabled())
    client = runtime._inference_client
    assert client is not None
    await runtime.start()
    assert not client.is_closed
    await runtime.stop()
    assert client.is_closed
    with pytest.raises(RuntimeError, match="cannot be started again"):
        await runtime.start()
