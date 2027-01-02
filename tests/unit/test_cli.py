import logging
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI

from hic_svnt_nexus import __main__ as entry
from hic_svnt_nexus.__main__ import main
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.core.workspace import (
    claim_workspace,
    find_owner,
    find_workspace,
    open_workspace,
)

EXAMPLE = "nexus.example.toml"


@pytest.fixture(autouse=True)
def _private_working_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's own .env and mcp.toml, which lies beside the configuration, out."""
    original = Path(__file__).parents[2] / "config" / EXAMPLE
    (tmp_path / EXAMPLE).write_bytes(original.read_bytes())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NEXUS_WORKSPACE__ROOT", str(tmp_path / "workspaces"))


@pytest.fixture(autouse=True)
def backup_checks(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Path, bool]]:
    """Do not ask the Time Machine of a developer. The check has tests of its own."""
    checks: list[tuple[Path, bool]] = []

    def start(folder: Path, *, is_storing: bool) -> None:
        checks.append((folder, is_storing))

    monkeypatch.setattr(entry, "start_backup_check", start)
    return checks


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


def _refuse_to_serve(*_: object, **__: object) -> None:
    pytest.fail("the server started")


def test_serve_owns_its_workspace_while_it_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    owners: list[object] = []

    def serve(app: FastAPI, **_: object) -> None:
        workspace = find_workspace(tmp_path, tmp_path / "workspaces")
        assert workspace
        runtime: NexusRuntime = app.state.runtime
        assert runtime.workspace and runtime.workspace.workspace == workspace
        assert runtime.start_id == runtime.workspace.start_id
        owners.append(find_owner(workspace))

    monkeypatch.setattr(uvicorn, "run", serve)
    main(["serve", "--config", EXAMPLE])
    main(["serve", "--config", EXAMPLE])
    assert len(owners) == 2 and all(owners)
    [folder] = (tmp_path / "workspaces").iterdir()
    workspace = find_workspace(tmp_path, tmp_path / "workspaces")
    assert workspace and workspace.path == folder and find_owner(workspace) is None


def test_serve_refuses_a_workspace_in_use_before_it_creates_a_runtime(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(entry, "create_app", _refuse_to_serve)
    workspace = open_workspace(tmp_path, tmp_path / "workspaces")
    with claim_workspace(workspace), pytest.raises(SystemExit) as stop:
        main(["serve", "--config", EXAMPLE])
    assert stop.value.code == 2
    error = capsys.readouterr().err
    assert f"in use by process {os.getpid()}" in error and "Stop that Nexus first" in error


@pytest.mark.usefixtures("_enabled_inference")
def test_a_failed_start_releases_the_workspace(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["serve", "--config", EXAMPLE, "--lan"])
    workspace = find_workspace(tmp_path, tmp_path / "workspaces")
    assert workspace and find_owner(workspace) is None


def test_workspace_is_shown_without_creating_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["workspace", "--config", EXAMPLE])
    assert "no workspace yet" in capsys.readouterr().out
    assert not (tmp_path / "workspaces").exists()
    workspace = open_workspace(tmp_path, tmp_path / "workspaces")
    with claim_workspace(workspace):
        main(["workspace", "--config", EXAMPLE])
    output = capsys.readouterr().out
    assert workspace.id in output and f"yes, by process {os.getpid()}" in output


def test_workspace_can_be_attached_to_a_moved_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    workspace = open_workspace(old, tmp_path / "workspaces")
    old.rename(new)
    monkeypatch.chdir(new)
    with pytest.raises(SystemExit):
        main(["serve", "--config", f"../{EXAMPLE}"])
    assert f"nexus workspace --attach {workspace.id}" in capsys.readouterr().err
    main(["workspace", "--config", f"../{EXAMPLE}", "--attach", workspace.id])
    assert str(new.resolve()) in capsys.readouterr().out


def test_data_is_migrated_and_the_originals_deleted_on_request_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    used: list[Path] = []

    def serve(app: FastAPI, **_: object) -> None:
        used.append(app.state.runtime.workspace.storage)

    monkeypatch.setattr(uvicorn, "run", serve)
    with socket.create_server(("127.0.0.1", 0)) as free:
        monkeypatch.setenv("NEXUS_BACKEND__PORT", str(free.getsockname()[1]))
    original = tmp_path / "data/requests.jsonl"
    original.parent.mkdir()
    original.write_bytes(b"{}\n")
    (tmp_path / "data/captures").mkdir()

    main(["serve", "--config", EXAMPLE])
    assert "nexus workspace --migrate" in caplog.text
    main(["workspace", "--config", EXAMPLE, "--migrate"])
    output = capsys.readouterr().out
    assert "Copied and compared 1 file(s)" in output and "--delete-originals" in output
    main(["serve", "--config", EXAMPLE])
    assert original.exists()
    main(["workspace", "--config", EXAMPLE, "--delete-originals"])
    assert "Changed since, and kept: 0 file(s)" in capsys.readouterr().out
    assert not original.exists() and (tmp_path / "data/captures").exists()

    workspace = find_workspace(tmp_path, tmp_path / "workspaces")
    assert workspace and used == [workspace.old_data, workspace.data]
    assert (workspace.data / "requests.jsonl").read_bytes() == b"{}\n"


@pytest.mark.parametrize("action", ["--migrate", "--delete-originals"])
def test_nothing_is_migrated_while_something_answers_at_the_port(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    action: str,
) -> None:
    """An older Nexus knows no lock."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setenv("NEXUS_BACKEND__PORT", str(server.getsockname()[1]))
        with pytest.raises(SystemExit) as stop:
            main(["workspace", "--config", EXAMPLE, action])
    assert stop.value.code == 2
    assert "Stop it first" in capsys.readouterr().err
    assert not (tmp_path / "workspaces").exists()


def test_backups_are_checked_where_the_diagnostics_really_are(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, backup_checks: list[tuple[Path, bool]]
) -> None:
    """In a workspace below a root of one's own, and before in the folder of the checkout."""
    monkeypatch.setattr(uvicorn, "run", lambda *_, **__: None)
    with socket.create_server(("127.0.0.1", 0)) as free:
        monkeypatch.setenv("NEXUS_BACKEND__PORT", str(free.getsockname()[1]))
    monkeypatch.setenv("NEXUS_WORKSPACE__ROOT", str(tmp_path / "elsewhere"))
    old = tmp_path / "data/voice-diagnostics"
    old.mkdir(parents=True)
    (old / "2027-01-01T10.jsonl").write_bytes(b"{}\n")
    main(["serve", "--config", EXAMPLE])
    main(["workspace", "--config", EXAMPLE, "--migrate"])
    monkeypatch.setenv("NEXUS_VOICE__DIAGNOSTICS__ENABLED", "true")
    main(["serve", "--config", EXAMPLE])
    workspace = find_workspace(tmp_path, tmp_path / "elsewhere")
    assert workspace
    assert backup_checks == [(old, False), (workspace.data / "voice-diagnostics", True)]


def test_the_command_also_shows_where_backups_matter(tmp_path: Path) -> None:
    """In a process of its own, because pytest would show the log in any case."""
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = str(free.getsockname()[1])
    (tmp_path / "data").mkdir()
    (tmp_path / "data/requests.jsonl").write_bytes(b"{}\n")
    command = [sys.executable, "-m", "hic_svnt_nexus", "workspace", "--config", EXAMPLE]
    environment = os.environ | {"NEXUS_BACKEND__PORT": port}

    def run(*arguments: str) -> str:
        return subprocess.run(
            [*command, *arguments], env=environment, capture_output=True, text=True, check=True
        ).stderr

    workspace = str(tmp_path / "workspaces")
    created = run("--migrate")
    assert "exclude this folder from your backups" in created and workspace in created
    assert "backups" not in run()
