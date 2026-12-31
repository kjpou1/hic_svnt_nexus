import logging
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from hic_svnt_nexus.__main__ import main

EXAMPLE = "nexus.example.toml"


@pytest.fixture(autouse=True)
def _private_working_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's own .env and mcp.toml, which lies beside the configuration, out."""
    original = Path(__file__).parents[2] / "config" / EXAMPLE
    (tmp_path / EXAMPLE).write_bytes(original.read_bytes())
    monkeypatch.chdir(tmp_path)


def test_without_command_shows_identity(capsys: pytest.CaptureFixture[str]) -> None:
    main([])
    output = capsys.readouterr().out
    assert "Hic Svnt Nexus 0." in output
    assert "Same body. New brain. My rules." in output


@pytest.mark.parametrize(
    ("arguments", "host", "port"),
    [([], "127.0.0.1", 8000), (["--lan", "--port", "9000"], "0.0.0.0", 9000)],
)
def test_serve_binds_to_loopback_unless_lan_is_requested(
    monkeypatch: pytest.MonkeyPatch, arguments: list[str], host: str, port: int
) -> None:
    options: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda _app, **kwargs: options.update(kwargs))
    main(["serve", "--config", EXAMPLE, *arguments])
    assert (options["host"], options["port"], options["workers"]) == (host, port, 1)
    assert options["timeout_graceful_shutdown"] == 5


def test_serve_reports_missing_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        main(["serve", "--config", str(tmp_path / "absent.toml")])
    assert "configuration file not found" in capsys.readouterr().err


def test_serve_reads_dotenv_from_the_working_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    options: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda _app, **kwargs: options.update(kwargs))
    monkeypatch.delenv("NEXUS_BACKEND__PORT", raising=False)
    Path(".env").write_text("NEXUS_BACKEND__PORT=9123")
    main(["serve", "--config", EXAMPLE])
    assert options["port"] == 9123
    main(["serve", "--config", EXAMPLE, "--port", "9124"])
    assert options["port"] == 9124


def test_serve_reports_invalid_configuration_without_its_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    Path("nexus.toml").write_text('[inference.profiles.a]\napi_key = "synthetic-secret"')
    with pytest.raises(SystemExit):
        main(["serve", "--config", "nexus.toml"])
    error = capsys.readouterr().err
    assert "invalid configuration: inference.profiles.<name>.provider: missing" in error
    assert "synthetic-secret" not in error


def test_serve_refuses_settings_debugging(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("PYDANTIC_SETTINGS_DEBUG", "1")
    caplog.set_level(logging.DEBUG)
    Path("nexus.toml").write_text('[inference.profiles.a]\napi_key = "synthetic-secret"')
    with pytest.raises(SystemExit):
        main(["serve", "--config", "nexus.toml"])
    error = capsys.readouterr().err
    assert "unset PYDANTIC_SETTINGS_DEBUG" in error
    assert "synthetic-secret" not in error + caplog.text


@pytest.fixture
def _enabled_inference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_INFERENCE__ENABLED", "true")
    monkeypatch.setenv("NEXUS_INFERENCE__PROFILES__OLLAMA__MODEL", "any")


@pytest.mark.usefixtures("_enabled_inference")
def test_serve_starts_with_local_inference(monkeypatch: pytest.MonkeyPatch) -> None:
    options: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda _app, **kwargs: options.update(kwargs))
    main(["serve", "--config", EXAMPLE])
    assert options["host"] == "127.0.0.1"


@pytest.mark.usefixtures("_enabled_inference")
@pytest.mark.parametrize(("arguments", "host"), [(["--lan"], None), ([], "192.168.1.2")])
def test_serve_refuses_inference_while_reachable_from_the_network(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    host: str | None,
) -> None:
    monkeypatch.setattr(uvicorn, "run", lambda *_, **__: pytest.fail("the server started"))
    if host is not None:
        monkeypatch.setenv("NEXUS_BACKEND__HOST", host)
    with pytest.raises(SystemExit):
        main(["serve", "--config", EXAMPLE, *arguments])
    assert "reachable from the network" in capsys.readouterr().err
