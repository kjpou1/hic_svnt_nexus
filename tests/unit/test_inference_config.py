import logging
import os
import subprocess
import traceback
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError
from pydantic_settings import DotEnvSettingsSource

from hic_svnt_nexus.core import config
from hic_svnt_nexus.core.config import (
    ConfigurationError,
    InferenceConfig,
    InferenceProfile,
    Settings,
    load_settings,
    resolve_api_key,
)

ROOT = Path(__file__).parents[2]
# Synthetic. Also valid as a profile name, and in upper case as a variable name.
SECRET = "skmarker5ecret"
OLLAMA = {
    "provider": "ollama",
    "adapter": "ollama_native",
    "base_url": "http://localhost:11434",
}
CLOUD = {
    "provider": "openrouter",
    "adapter": "openai_compatible",
    "base_url": "https://openrouter.ai/api/v1",
    "api_key_env": "OPENROUTER_API_KEY",
}
CLOUD_PROFILE = InferenceProfile.model_validate(CLOUD)
OLLAMA_TOML = """
[inference.profiles.ollama]
provider = "ollama"
adapter = "ollama_native"
base_url = "http://toml:1"
"""
BASE_URL_VARIABLE = "NEXUS_INFERENCE__PROFILES__OLLAMA__BASE_URL"


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if (
            name.upper().startswith(("NEXUS_", "PYDANTIC_SETTINGS_"))
            or name == "OPENROUTER_API_KEY"
        ):
            monkeypatch.delenv(name)


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    """An empty configuration file and the path of an absent dotenv file."""
    config_file = tmp_path / "nexus.toml"
    config_file.touch()
    return config_file, tmp_path / ".env"


# Compatibility and schema


def test_inference_is_disabled_without_its_section(files: tuple[Path, Path]) -> None:
    settings = load_settings(*files)
    assert settings.inference == InferenceConfig()
    assert settings.inference.enabled is False


def test_example_profiles_need_no_key_or_model() -> None:
    inference = load_settings(ROOT / "config" / "nexus.example.toml").inference
    assert inference.enabled is False
    assert set(inference.profiles) == {"ollama", "openrouter"}
    assert all(profile.model is None for profile in inference.profiles.values())


def test_profiles_may_share_provider_and_adapter() -> None:
    inference = InferenceConfig.model_validate(
        {"profiles": {"small": CLOUD | {"model": "a"}, "large": CLOUD | {"model": "b"}}}
    )
    assert [profile.model for profile in inference.profiles.values()] == ["a", "b"]


@pytest.mark.parametrize(
    "override",
    [
        {"adapter": "unknown"},
        {"provider": "Open Router"},
        {"model": " "},
        {"api_key_env": "lower_case"},
        {"api_key_env": "NEXUS_OPENROUTER_API_KEY"},
        {"api_key_env": "NEXUS_INFERENCE__ENABLED"},
        {"api_key": "x"},
        {"base_url": "not a url"},
        {"base_url": "ftp://localhost"},
        {"base_url": "https://user@example.com"},
        {"base_url": "https://:password@example.com"},
        {"base_url": "https://example.com/?key=x"},
        {"base_url": "https://example.com/?"},
        {"base_url": "https://example.com/#x"},
    ],
)
def test_rejects_invalid_profile(override: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        InferenceProfile.model_validate(CLOUD | override)


@pytest.mark.parametrize("name", ["", "Upper", "two__underscores", "a-b", "_a", "a_", "1a"])
def test_rejects_profile_names_that_variables_cannot_address(name: str) -> None:
    with pytest.raises(ValidationError):
        InferenceConfig.model_validate({"profiles": {name: OLLAMA}})


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"enabled": True}, "active_profile is required"),
        ({"active_profile": "absent"}, "must name a configured profile"),
        (
            {"enabled": True, "active_profile": "ollama", "profiles": {"ollama": OLLAMA}},
            "needs a model",
        ),
    ],
)
def test_rejects_unusable_active_profile(config: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        InferenceConfig.model_validate(config)


# Limits of invocations


def test_limits_have_conservative_defaults() -> None:
    profile = InferenceProfile.model_validate(OLLAMA)
    assert profile.max_concurrent_generations == 1
    assert profile.read_timeout == 30
    assert profile.overall_timeout == 120
    assert profile.cleanup_timeout == 5


def test_limits_come_from_the_usual_sources(files: tuple[Path, Path]) -> None:
    config_file, env_file = files
    config_file.write_text(OLLAMA_TOML + "read_timeout = 10\ncleanup_timeout = 0.5\n")
    prefix = "NEXUS_INFERENCE__PROFILES__OLLAMA__"
    env_file.write_text(f"{prefix}MAX_CONCURRENT_GENERATIONS=4\n{prefix}READ_TIMEOUT=60\n")
    profile = load_settings(*files).inference.profiles["ollama"]
    assert profile.max_concurrent_generations == 4
    assert profile.read_timeout == 60
    assert profile.overall_timeout == 120
    assert profile.cleanup_timeout == 0.5


@pytest.mark.parametrize("value", [0, -1, "", "many", None])
@pytest.mark.parametrize(
    "name", ["max_concurrent_generations", "read_timeout", "overall_timeout", "cleanup_timeout"]
)
def test_rejects_invalid_limits(name: str, value: object) -> None:
    with pytest.raises(ValidationError):
        InferenceProfile.model_validate(OLLAMA | {name: value})


@pytest.mark.parametrize("name", ["read_timeout", "overall_timeout", "cleanup_timeout"])
@pytest.mark.parametrize("value", [float("inf"), float("nan")])
def test_rejects_endless_timeouts(name: str, value: float) -> None:
    with pytest.raises(ValidationError):
        InferenceProfile.model_validate(OLLAMA | {name: value})


# Plain HTTP

LOOPBACK = ["localhost", "127.0.0.1", "127.8.8.8", "[::1]"]
LOCAL_FORM = ["192.168.1.2", "10.0.0.1", "[fd00::1]", "mac", "mac.local", "mac.home.arpa"]
PUBLIC_FORM = ["openrouter.ai", "8.8.8.8", "[2001:4860:4860::8888]", "local.example.com"]


@pytest.mark.parametrize("host", LOOPBACK + LOCAL_FORM)
def test_allows_http_without_key_for_local_forms(host: str) -> None:
    InferenceProfile.model_validate(OLLAMA | {"base_url": f"http://{host}:11434"})


@pytest.mark.parametrize("host", PUBLIC_FORM + ["localhost.example.com", "127.0.0.1.example.com"])
def test_requires_https_for_other_hosts(host: str) -> None:
    with pytest.raises(ValidationError, match="must use https"):
        InferenceProfile.model_validate(OLLAMA | {"base_url": f"http://{host}"})
    InferenceProfile.model_validate(OLLAMA | {"base_url": f"https://{host}"})


@pytest.mark.parametrize("host", LOOPBACK)
def test_allows_http_with_key_on_loopback(host: str) -> None:
    InferenceProfile.model_validate(CLOUD | {"base_url": f"http://{host}:8080"})


@pytest.mark.parametrize("host", LOCAL_FORM + PUBLIC_FORM)
def test_requires_https_with_key_elsewhere(host: str) -> None:
    with pytest.raises(ValidationError, match="must use https"):
        InferenceProfile.model_validate(CLOUD | {"base_url": f"http://{host}"})


@pytest.mark.parametrize("provider", ["openai", "ollama"])
def test_http_depends_on_the_endpoint_not_the_provider(provider: str) -> None:
    profile = OLLAMA | {"provider": provider, "adapter": "openai_compatible"}
    InferenceProfile.model_validate(profile | {"base_url": "http://192.168.1.2:8080"})
    with pytest.raises(ValidationError, match="must use https"):
        InferenceProfile.model_validate(profile | {"base_url": "http://example.com"})


# Source precedence


def base_url(files: tuple[Path, Path]) -> str:
    return str(load_settings(*files).inference.profiles["ollama"].base_url)


def test_settings_precedence(files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    config_file, env_file = files
    config_file.write_text(OLLAMA_TOML)
    assert base_url(files) == "http://toml:1/"
    env_file.write_text(f"{BASE_URL_VARIABLE}=http://dotenv:2")
    assert base_url(files) == "http://dotenv:2/"
    monkeypatch.setenv(BASE_URL_VARIABLE, "http://process:3")
    assert base_url(files) == "http://process:3/"
    # The other fields still come from the file.
    assert load_settings(*files).inference.profiles["ollama"].adapter == "ollama_native"


def test_explicit_settings_override_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_APP_NAME", "process")
    assert Settings().app_name == "process"
    assert Settings(app_name="explicit").app_name == "explicit"


def test_override_is_validated_together_with_the_file(files: tuple[Path, Path]) -> None:
    config_file, env_file = files
    config_file.write_text(OLLAMA_TOML)
    env_file.write_text(f"{BASE_URL_VARIABLE}=http://example.com")
    with pytest.raises(ConfigurationError, match="must use https"):
        load_settings(*files)


def test_conventional_endpoint_variables_are_not_read(
    files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file, env_file = files
    config_file.write_text(OLLAMA_TOML)
    env_file.write_text("OLLAMA_BASE_URL=http://dotenv:2")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://process:3")
    assert base_url(files) == "http://toml:1/"


def test_dotenv_supplies_top_level_json_and_any_case(files: tuple[Path, Path]) -> None:
    files[1].write_text(
        "nexus_app_name=lower\n"
        """NEXUS_DEVICES='[{"id": "a", "name": "A", "host": "h", "port": 1}]'\n"""
    )
    settings = load_settings(*files)
    assert settings.app_name == "lower"
    assert [device.id for device in settings.devices] == ["a"]


@pytest.mark.parametrize("name", ["NEXUS_BAKEND__PORT", "NEXUS_APP_NAM", "NEXUS_BACKEND__PRT"])
def test_unknown_nexus_names_in_dotenv_are_rejected(files: tuple[Path, Path], name: str) -> None:
    files[1].write_text(f"{name}=1")
    with pytest.raises(ConfigurationError, match="extra_forbidden"):
        load_settings(*files)


def test_dotenv_is_literal_and_leaves_the_process_environment_alone(
    files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXPANDED", "wrong")
    before = dict(os.environ)
    files[1].write_text(
        "NEXUS_APP_NAME=${EXPANDED}\nOPENROUTER_API_KEY=a${EXPANDED}$(id)\nUNRELATED=1\n"
    )
    assert load_settings(*files).app_name == "${EXPANDED}"
    key = resolve_api_key(CLOUD_PROFILE, files[1])
    assert key is not None
    assert key.get_secret_value() == "a${EXPANDED}$(id)"
    assert dict(os.environ) == before


# Credential resolution


def test_key_precedence(files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    files[1].write_text("OPENROUTER_API_KEY=dotenv")
    assert resolve_api_key(CLOUD_PROFILE, files[1]) == SecretStr("dotenv")
    monkeypatch.setenv("OPENROUTER_API_KEY", "process")
    assert resolve_api_key(CLOUD_PROFILE, files[1]) == SecretStr("process")
    # An empty value deliberately blocks the one in the file.
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    with pytest.raises(ConfigurationError, match="missing or empty"):
        resolve_api_key(CLOUD_PROFILE, files[1])


@pytest.mark.parametrize("content", [None, "", "OPENROUTER_API_KEY=", "OPENROUTER_API_KEY"])
def test_missing_key_is_reported(files: tuple[Path, Path], content: str | None) -> None:
    if content is not None:
        files[1].write_text(content)
    with pytest.raises(ConfigurationError, match="missing or empty"):
        resolve_api_key(CLOUD_PROFILE, files[1])


def test_profile_without_key_reads_nothing(tmp_path: Path) -> None:
    unreadable = tmp_path / ".env"
    unreadable.write_bytes(b"\xff")
    assert resolve_api_key(InferenceProfile.model_validate(OLLAMA), unreadable) is None


# Secrets


def assert_hidden(error: BaseException, caplog: pytest.LogCaptureFixture) -> None:
    """Check every way in which ``error`` is likely to be shown."""
    caplog.clear()
    logging.getLogger("test").error("failed: %s %r", error, error, exc_info=error)
    # Local variables of our frames, which some tools include; the first frame is the test's.
    assert error.__traceback__ is not None
    frames = [repr(frame.f_locals) for frame, _ in traceback.walk_tb(error.__traceback__.tb_next)]
    shown = f"{error} {error!r} {error.args} {caplog.text} {frames}".lower()
    assert SECRET not in shown
    assert error.__cause__ is None
    assert error.__context__ is None


@pytest.mark.parametrize(
    "content",
    [
        # As a value.
        f'[inference.profiles.a]\napi_key = "{SECRET}"',
        f'[inference.profiles.a]\napi_key_env = "{SECRET}"',
        f'[inference.profiles.a]\nbase_url = "https://{SECRET}@example.com"',
        f'[inference.profiles.a]\nadapter = "{SECRET}"',
        f'[assistant]\ntimezone = "{SECRET}"',
        f'[inference]\nactive_profile = "{SECRET}"',
        f'inference = "{SECRET}"',
        # As a name.
        f"{SECRET} = 1",
        f"[inference]\n{SECRET} = 1",
        f"[inference.profiles.{SECRET}]\nmodel = 1",
        f'[inference.profiles."{SECRET} "]\nmodel = "x"',
        # As a duplicated device id.
        f'[[devices]]\nid="{SECRET}"\nname="a"\nhost="a"\nport=1\n' * 2,
        # In malformed TOML, some of which the parser quotes.
        f'key = "{SECRET}',
        f"[{SECRET}]\n[{SECRET}]",
        f"a = {{{SECRET} = 1, {SECRET} = 2}}",
    ],
)
def test_file_errors_hide_values_and_names(
    files: tuple[Path, Path], caplog: pytest.LogCaptureFixture, content: str
) -> None:
    files[0].write_text(content)
    with pytest.raises(ConfigurationError) as caught:
        load_settings(*files)
    assert_hidden(caught.value, caplog)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("NEXUS_INFERENCE", f'{{"{SECRET}'),
        ("NEXUS_INFERENCE__PROFILES", SECRET),
        ("NEXUS_INFERENCE__PROFILES__A__API_KEY", SECRET),
        (f"NEXUS_INFERENCE__PROFILES__{SECRET.upper()}__MODEL", "x"),
        (f"NEXUS_INFERENCE__{SECRET.upper()}", "x"),
        ("NEXUS_BACKEND__PORT", SECRET),
    ],
)
@pytest.mark.parametrize("source", ["process", "dotenv"])
def test_variable_errors_hide_values_and_names(
    files: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    source: str,
    name: str,
    value: str,
) -> None:
    if source == "process":
        monkeypatch.setenv(name, value)
    else:
        files[1].write_text(f"{name}='{value}'")
    with pytest.raises(ConfigurationError) as caught:
        load_settings(*files)
    assert_hidden(caught.value, caplog)


@pytest.mark.parametrize("index", [0, 1])
def test_undecodable_files_are_reported_without_content(
    files: tuple[Path, Path], caplog: pytest.LogCaptureFixture, index: int
) -> None:
    files[index].write_bytes(f"A={SECRET}\xff".encode("latin-1"))
    with pytest.raises(ConfigurationError, match="UTF-8") as caught:
        load_settings(*files)
    assert_hidden(caught.value, caplog)


@pytest.mark.parametrize("value", [f"{SECRET}\nx", f"{SECRET} x", f"{SECRET}\u00e9"])
def test_malformed_key_is_not_shown(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, value: str
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", value)
    with pytest.raises(ConfigurationError, match="printable ASCII") as caught:
        resolve_api_key(CLOUD_PROFILE, None)
    assert_hidden(caught.value, caplog)


def test_missing_key_error_does_not_show_the_variable_name(
    caplog: pytest.LogCaptureFixture,
) -> None:
    profile = InferenceProfile.model_validate(CLOUD | {"api_key_env": SECRET.upper()})
    with pytest.raises(ConfigurationError) as caught:
        resolve_api_key(profile, None)
    logging.getLogger("test").error("%r", caught.value, exc_info=caught.value)
    assert SECRET not in f"{caught.value} {caplog.text}".lower()


def test_errors_locate_the_problem(files: tuple[Path, Path]) -> None:
    files[0].write_text('[backend]\nport = 0\n[inference.profiles.mine]\nadapter = "x"')
    with pytest.raises(ConfigurationError) as caught:
        load_settings(*files)
    message = str(caught.value)
    assert "backend.port: greater_than_equal" in message
    assert "inference.profiles.<name>.adapter: literal_error" in message

    files[0].write_text("[backend]\nport = = 1")
    with pytest.raises(ConfigurationError, match="invalid TOML at line 2, column 8"):
        load_settings(*files)


def test_reserved_key_name_is_rejected_without_showing_it(
    files: tuple[Path, Path], caplog: pytest.LogCaptureFixture
) -> None:
    files[0].write_text(
        '[inference.profiles.a]\nprovider = "a"\nadapter = "openai_compatible"\n'
        f'base_url = "https://example.com"\napi_key_env = "NEXUS_{SECRET.upper()}"'
    )
    with pytest.raises(ConfigurationError) as caught:
        load_settings(*files)
    assert str(caught.value) == (
        "inference.profiles.<name>.api_key_env: "
        "NEXUS_* variables are reserved for settings, not keys"
    )
    assert_hidden(caught.value, caplog)


# Where a key might be entered by mistake: configuration file, dotenv file, process variables.
MISPLACED_KEYS = [
    (f'[inference.profiles.a]\napi_key = "{SECRET}"', "", {}),
    (f'[inference.profiles.{SECRET}]\nmodel = "x"', "", {}),
    ("", f"NEXUS_INFERENCE__PROFILES__A__API_KEY={SECRET}", {}),
    ("", f"NEXUS_INFERENCE__PROFILES__{SECRET.upper()}__MODEL=x", {}),
    ("", "", {"NEXUS_INFERENCE__PROFILES__A__API_KEY": SECRET}),
    ("", "", {f"NEXUS_INFERENCE__PROFILES__{SECRET.upper()}__MODEL": "x"}),
]


@pytest.mark.parametrize(("toml", "dotenv", "process"), MISPLACED_KEYS)
@pytest.mark.parametrize("guarded", [False, True])
def test_settings_debugging_is_refused_before_it_logs(
    files: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    toml: str,
    dotenv: str,
    process: dict[str, str],
    guarded: bool,
) -> None:
    """Without the guard, Pydantic logs the key. If that ever stops, the guard can go."""
    files[0].write_text(toml)
    files[1].write_text(dotenv)
    for name, value in process.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PYDANTIC_SETTINGS_DEBUG", "1")
    caplog.set_level(logging.DEBUG)
    if not guarded:
        monkeypatch.setattr(config, "_refuse_settings_debugging", lambda: None)
    with pytest.raises(ConfigurationError) as caught:
        load_settings(*files)
    assert (SECRET in caplog.text.lower()) is not guarded
    if guarded:
        assert "unset PYDANTIC_SETTINGS_DEBUG" in str(caught.value)
        assert_hidden(caught.value, caplog)


def test_settings_debugging_is_refused_when_constructing_settings(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("PYDANTIC_SETTINGS_DEBUG", "1")
    monkeypatch.setenv("NEXUS_APP_NAME", SECRET)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ConfigurationError, match="unset PYDANTIC_SETTINGS_DEBUG"):
        Settings()
    assert SECRET not in caplog.text


@pytest.mark.parametrize(("value", "refused"), [("true", True), ("0", True), ("", False)])
def test_any_settings_debugging_value_is_refused(
    files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, value: str, refused: bool
) -> None:
    monkeypatch.setenv("PYDANTIC_SETTINGS_DEBUG", value)
    if refused:
        with pytest.raises(ConfigurationError, match="unset PYDANTIC_SETTINGS_DEBUG"):
            load_settings(*files)
    else:
        load_settings(*files)


def test_settings_debugging_in_dotenv_has_no_effect(
    files: tuple[Path, Path], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    files[1].write_text(f"PYDANTIC_SETTINGS_DEBUG=1\nNEXUS_APP_NAME={SECRET}")
    load_settings(*files)
    assert SECRET not in caplog.text


def test_settings_never_hold_keys(
    files: tuple[Path, Path], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    files[1].write_text(f"OPENROUTER_API_KEY={SECRET}\nUNRELATED={SECRET}\nmalformed '{SECRET}")
    settings = load_settings(*files)
    logging.getLogger("test").info("%s %r", settings, settings)
    shown = caplog.text + settings.model_dump_json() + repr(settings.model_dump())
    assert SECRET not in shown


def test_pydantic_is_not_given_provider_keys(
    files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    received: list[str] = []

    class Spy(DotEnvSettingsSource):
        def __call__(self) -> dict[str, Any]:
            received.extend(self.env_vars)
            return super().__call__()

    monkeypatch.setattr(config, "DotEnvSettingsSource", Spy)
    files[1].write_text(f"OPENROUTER_API_KEY={SECRET}\nNEXUS_APP_NAME=x")
    load_settings(*files)
    assert received == ["nexus_app_name"]


def test_resolved_key_is_masked(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)
    key = resolve_api_key(CLOUD_PROFILE, None)
    assert key is not None
    assert key.get_secret_value() == SECRET
    logging.getLogger("test").error("%s %r", key, key)
    assert SECRET not in caplog.text


# Files in the repository


def test_dotenv_template_has_no_keys(files: tuple[Path, Path]) -> None:
    template = ROOT / ".env.example"
    assert load_settings(files[0], template).model_dump() == load_settings(files[0]).model_dump()
    with pytest.raises(ConfigurationError, match="missing or empty"):
        resolve_api_key(CLOUD_PROFILE, template)


@pytest.mark.parametrize(
    ("path", "ignored"),
    [
        (".env", True),
        (".env.local", True),
        ("config/nexus.toml", True),
        ("config/mcp.toml", True),
        ("config/mcp.toml.bak", True),
        ("config/mcp.example.toml", False),
        (".env.example", False),
    ],
)
def test_private_files_are_ignored_by_git(path: str, ignored: bool) -> None:
    if not (ROOT / ".git").exists():
        pytest.skip("not a Git checkout")
    command = ["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "--no-index", "-q", path]
    assert subprocess.run(command, cwd=ROOT, check=False).returncode == (0 if ignored else 1)


def test_generation_limits_have_defaults() -> None:
    inference = InferenceConfig()
    assert "Nexus" in inference.system_prompt
    assert (inference.max_output_tokens, inference.max_history_characters) == (1024, 4000)
    assert Settings().backend.send_timeout == 10


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("system_prompt", " "),
        ("max_output_tokens", 0),
        ("max_output_tokens", -1),
        ("max_history_characters", -1),
    ],
)
def test_invalid_generation_limits_are_refused(name: str, value: object) -> None:
    with pytest.raises(ValidationError):
        InferenceConfig.model_validate({name: value})


def test_history_can_be_turned_off() -> None:
    assert InferenceConfig(max_history_characters=0).max_history_characters == 0
