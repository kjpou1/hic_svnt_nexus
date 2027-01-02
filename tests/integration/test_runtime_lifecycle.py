"""The runtime as a context manager: it starts all of its components, or none."""

import asyncio
import logging
import re
import shutil
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fixtures.satellite import device_config, eventually, running_satellite
from fixtures.tasks import running

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import (
    ConfigurationError,
    InferenceDiagnosticsConfig,
    JsonlConfig,
    ObservabilityConfig,
    Settings,
    VoiceConfig,
    VoiceDiagnosticsConfig,
)
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.core.workspace import (
    OwnedWorkspace,
    WorkspaceError,
    claim_workspace,
    find_owner,
    migrate_data,
    open_workspace,
    temporary_workspace,
)
from hic_svnt_nexus.devices.base import DeviceState
from hic_svnt_nexus.harness.context import ClientId, RunRequest
from hic_svnt_nexus.harness.events import RunCompleted, RunEvent
from hic_svnt_nexus.observability.diagnostics import FOLDER
from hic_svnt_nexus.observability.jsonl import BoundedFile

_EXECUTION = Path(__file__).resolve().parents[2] / "docs/components/execution.md"


class StartError(Exception):
    """Stands for any defect of a component."""


def storing() -> Settings:
    """Settings with every kind of storage, so that the runtime also has threads."""
    return Settings(
        observability=ObservabilityConfig(
            jsonl=JsonlConfig(enabled=True),
            inference_diagnostics=InferenceDiagnosticsConfig(enabled=True),
        )
    )


def threads() -> set[threading.Thread]:
    # Those of asyncio stay, because the loop uses them again.
    return {t for t in threading.enumerate() if not t.name.startswith("asyncio")}


def tasks() -> set[asyncio.Task[object]]:
    return asyncio.all_tasks()


async def ask(runtime: NexusRuntime) -> RunEvent:
    request = RunRequest(runtime.conversations.create(), ClientId("test"), "What time is it?")
    async with runtime.text_engine.open_run(request) as events:
        return [event async for event in events][-1]


def fail_at_the_end_of_the_start(
    monkeypatch: pytest.MonkeyPatch, runtime: NexusRuntime, error: BaseException
) -> None:
    """Let the last component fail, when all others have been started."""

    def start() -> None:
        assert runtime._supervisor.running
        raise error

    monkeypatch.setattr(runtime.devices, "start", start)


async def test_a_program_asks_without_http_or_devices(workspace: OwnedWorkspace) -> None:
    before = tasks(), threads()
    runtime = NexusRuntime(storing(), workspace=workspace)
    async with runtime as entered:
        assert entered is runtime
        assert threads() > before[1]
        assert isinstance(await ask(runtime), RunCompleted)
    assert (tasks(), threads()) == before


async def test_the_devices_belong_to_the_block() -> None:
    async with running_satellite() as satellite:
        async with NexusRuntime(Settings(devices=(device_config(satellite.port),))) as runtime:
            await eventually(lambda: runtime.devices.statuses()[0].state is DeviceState.CONNECTED)
        assert runtime._supervisor.running == frozenset()


@pytest.mark.parametrize("error", [StartError(), asyncio.CancelledError()])
async def test_a_failed_start_leaves_nothing_running(
    workspace: OwnedWorkspace, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    before = tasks(), threads()
    runtime = NexusRuntime(storing(), workspace=workspace)
    fail_at_the_end_of_the_start(monkeypatch, runtime, error)
    with pytest.raises(type(error)) as raised:
        async with runtime:
            pytest.fail("the block must not begin")
    assert raised.value is error
    assert (tasks(), threads()) == before


async def test_a_failed_cleanup_does_not_hide_why_the_start_failed(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    runtime = NexusRuntime(Settings())
    fail_at_the_end_of_the_start(monkeypatch, runtime, StartError())
    stop = runtime.stop

    async def stop_and_fail() -> None:
        await stop()
        raise OSError("the cleanup failed")

    monkeypatch.setattr(runtime, "stop", stop_and_fail)
    with caplog.at_level(logging.ERROR), pytest.raises(StartError):
        async with runtime:
            pytest.fail("the block must not begin")
    assert "The cleanup after a failed start failed" in caplog.text
    assert "the cleanup failed" in caplog.text


async def test_an_error_in_the_block_stops_the_runtime_and_goes_on(
    workspace: OwnedWorkspace,
) -> None:
    before = tasks(), threads()
    with pytest.raises(StartError):
        async with NexusRuntime(storing(), workspace=workspace):
            raise StartError
    assert (tasks(), threads()) == before


async def test_a_cancellation_in_the_block_stops_the_runtime_and_goes_on(
    workspace: OwnedWorkspace,
) -> None:
    before = tasks(), threads()
    entered = asyncio.Event()

    async def use() -> None:
        async with NexusRuntime(storing(), workspace=workspace):
            entered.set()
            await asyncio.Event().wait()

    async with running(use(), entered) as task:
        assert threads() > before[1]
        task.cancel()
        await asyncio.wait([task], timeout=5)
        assert task.cancelled()
    assert (tasks(), threads()) == before


async def test_a_running_runtime_is_neither_entered_again_nor_stopped(
    workspace: OwnedWorkspace,
) -> None:
    async with NexusRuntime(storing(), workspace=workspace) as runtime:
        supervised, alive = runtime._supervisor.running, threads()
        with pytest.raises(RuntimeError, match="already started"):
            async with runtime:
                pytest.fail("the block must not begin")
        assert runtime._supervisor.running == supervised
        assert threads() == alive
        assert isinstance(await ask(runtime), RunCompleted)


async def test_a_stopped_runtime_cannot_be_entered_again(workspace: OwnedWorkspace) -> None:
    before = tasks(), threads()
    runtime = NexusRuntime(storing(), workspace=workspace)
    async with runtime:
        pass
    with pytest.raises(RuntimeError):
        async with runtime:
            pytest.fail("the block must not begin")
    assert (tasks(), threads()) == before


async def test_the_server_cleans_up_after_a_failed_start(
    workspace: OwnedWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = tasks(), threads()
    app = create_app(storing(), workspace=workspace)
    fail_at_the_end_of_the_start(monkeypatch, app.state.runtime, StartError())
    with pytest.raises(StartError):
        async with app.router.lifespan_context(app):
            pytest.fail("the server must not serve")
    assert (tasks(), threads()) == before


async def test_the_server_runs_its_runtime_while_it_serves(workspace: OwnedWorkspace) -> None:
    before = tasks(), threads()
    app = create_app(storing(), workspace=workspace)
    async with app.router.lifespan_context(app):
        assert isinstance(await ask(app.state.runtime), RunCompleted)
    assert (tasks(), threads()) == before


def test_the_documented_example_works_and_leaves_an_installation_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """It runs exactly as published, in the folder of an existing Nexus."""
    example = re.search(r"```python\n(.*?)```", _EXECUTION.read_text(encoding="utf-8"), re.DOTALL)
    assert example is not None
    # Older than the default retention, so that a runtime in this folder would delete it.
    old = tmp_path / "data/voice-diagnostics/2026-01-01T10.jsonl"
    old.parent.mkdir(parents=True)
    old.write_text("{}\n")
    # Alone, it is refused, so an example that reads the environment fails.
    monkeypatch.setenv("NEXUS_VOICE__ENABLED", "true")
    exec(compile(example[1], str(_EXECUTION), "exec"), {"__name__": "__main__"})  # noqa: S102
    assert "RunCompleted" in capsys.readouterr().out
    assert [file for file in tmp_path.rglob("*") if file.is_file()] == [old]


# Issue #14: who may delete stored diagnostics


def plant(folder: Path, hours: int, size: int) -> Path:
    at = datetime.now(UTC) - timedelta(hours=hours)
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / at.strftime("%Y-%m-%dT%H.jsonl")
    file.write_bytes(b"x" * size)
    return file


def plant_all(folder: Path) -> set[Path]:
    """Too old, and too large together, for the default limits of 24 hours and 10 MiB."""
    return {plant(folder, hours, 6 * 1024 * 1024) for hours in (1, 2, 30)}


async def test_a_runtime_without_a_workspace_leaves_stored_data_alone(tmp_path: Path) -> None:
    folder = tmp_path / "data/voice-diagnostics"
    files = plant_all(folder)
    for app in (None, create_app(Settings())):
        runtime = NexusRuntime(Settings()) if app is None else app.state.runtime
        async with runtime:
            assert isinstance(await ask(runtime), RunCompleted)
            assert await runtime.diagnostics.settle()
            # It does not show them either, and clears nothing.
            assert runtime.diagnostics.status().used_bytes == 0
            await runtime.diagnostics.clear()
    assert set(folder.iterdir()) == files


@pytest.mark.parametrize(
    "settings",
    [
        Settings(observability=ObservabilityConfig(jsonl=JsonlConfig(enabled=True))),
        Settings(voice=VoiceConfig(diagnostics=VoiceDiagnosticsConfig(enabled=True))),
        Settings(
            observability=ObservabilityConfig(
                inference_diagnostics=InferenceDiagnosticsConfig(enabled=True)
            )
        ),
    ],
)
def test_storage_without_a_workspace_is_refused(settings: Settings) -> None:
    with pytest.raises(ConfigurationError, match="need a workspace"):
        NexusRuntime(settings)
    with pytest.raises(ConfigurationError, match="need a workspace"):
        create_app(settings)


async def test_the_owner_still_expires_by_age_and_size_while_storage_is_off(
    workspace: OwnedWorkspace,
) -> None:
    folder = workspace.storage / FOLDER
    plant_all(folder)
    async with NexusRuntime(Settings(), workspace=workspace) as runtime:
        assert await runtime.diagnostics.settle()
        # One is too old, and one of the others does not fit any more.
        assert len(list(folder.iterdir())) == 1


async def test_limits_that_were_lost_delete_and_say_so(
    workspace: OwnedWorkspace, caplog: pytest.LogCaptureFixture
) -> None:
    """The same Nexus, after its section was removed from the configuration."""
    caplog.set_level(logging.INFO)
    folder = workspace.storage / FOLDER
    files = plant_all(folder)
    kept = Settings(
        voice=VoiceConfig(diagnostics=VoiceDiagnosticsConfig(retention_hours=168, max_megabytes=50))
    )
    async with NexusRuntime(kept, workspace=workspace) as runtime:
        assert await runtime.diagnostics.settle()
    assert set(folder.iterdir()) == files
    assert "Deleted" not in caplog.text
    async with NexusRuntime(Settings(), workspace=workspace) as runtime:
        assert await runtime.diagnostics.settle()
    assert len(list(folder.iterdir())) == 1
    messages = [text for text in caplog.messages if text.startswith("Deleted")]
    assert len(messages) == 2
    assert all("Deleted 1 file(s) of stored diagnostics" in text for text in messages)
    assert "from before" in messages[0] and "10485760 bytes" in messages[1]


async def test_a_temporary_workspace_stores_apart_and_disappears(tmp_path: Path) -> None:
    folder = tmp_path / "data/voice-diagnostics"
    files = plant_all(folder)
    with temporary_workspace() as workspace:
        settings = Settings(
            observability=ObservabilityConfig(
                inference_diagnostics=InferenceDiagnosticsConfig(enabled=True)
            )
        )
        async with NexusRuntime(settings, workspace=workspace) as runtime:
            assert await runtime.diagnostics.settle()
            assert list((workspace.storage / FOLDER).iterdir())
    assert not workspace.workspace.path.exists()
    assert set(folder.iterdir()) == files


async def test_a_disk_that_answers_late_keeps_the_workspace_locked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runtime does not wait for it, but nobody else may have the files meanwhile."""
    writing, answer = threading.Event(), threading.Event()

    def block(*_: object) -> None:
        writing.set()
        answer.wait(10)

    monkeypatch.setattr(BoundedFile, "append", block)
    workspace = open_workspace(tmp_path, tmp_path / "workspaces")
    try:
        with claim_workspace(workspace) as owned:
            runtime = NexusRuntime(storing(), workspace=owned)
            for writer in runtime._record_writers:
                monkeypatch.setattr(writer, "_stop_timeout", 0.05)
            async with runtime:
                await ask(runtime)
                await eventually(writing.is_set)
        assert find_owner(workspace) is not None
        with pytest.raises(WorkspaceError, match="in use"), claim_workspace(workspace):
            pass
    finally:
        answer.set()
    await eventually(lambda: find_owner(workspace) is None)


async def test_the_next_runtime_waits_for_a_disk_that_answers_late(
    workspace: OwnedWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the same process, where the lock of the workspace stops nobody."""
    writing, answer = threading.Event(), threading.Event()

    def block(*_: object) -> None:
        writing.set()
        answer.wait(10)

    monkeypatch.setattr(BoundedFile, "append", block)
    before = threads()
    try:
        first = NexusRuntime(storing(), workspace=workspace)
        for writer in first._record_writers:
            monkeypatch.setattr(writer, "_stop_timeout", 0.05)
        async with first:
            await ask(first)
            await eventually(writing.is_set)
        assert threads() > before
        with pytest.raises(WorkspaceError, match="still storing"):
            await NexusRuntime(storing(), workspace=workspace).__aenter__()
    finally:
        answer.set()
    await eventually(lambda: threads() <= before)
    async with NexusRuntime(storing(), workspace=workspace):
        pass


async def test_two_runtimes_do_not_share_a_workspace(workspace: OwnedWorkspace) -> None:
    async with NexusRuntime(storing(), workspace=workspace):
        second = NexusRuntime(Settings(), workspace=workspace)
        with pytest.raises(WorkspaceError, match="another runtime"):
            await second.__aenter__()
    async with NexusRuntime(Settings(), workspace=workspace):
        pass


async def test_migrated_records_are_found_and_still_expire(tmp_path: Path) -> None:
    """Records of an older Nexus, with its folder in the checkout."""
    checkout = tmp_path / "checkout"
    old = checkout / "data"
    files = plant_all(old / FOLDER)
    with temporary_workspace() as source:
        async with NexusRuntime(storing(), workspace=source) as runtime:
            await ask(runtime)
        shutil.copy2(source.storage / "requests.jsonl", old)
    workspace = open_workspace(checkout, tmp_path / "workspaces")
    migrate_data(workspace)
    with claim_workspace(workspace) as owned:
        async with NexusRuntime(storing(), workspace=owned) as runtime:
            found = await runtime.activity.query("all", None, None, datetime.now(UTC))
            assert found.storage == "ok"
            assert len(found.requests) == 1
            assert await runtime.diagnostics.settle()
            kept = {file.name for file in (workspace.data / FOLDER).iterdir()}
            assert len(kept & {file.name for file in files}) == 1
    # The originals do not expire by themselves. See ``delete_originals``.
    assert set((old / FOLDER).iterdir()) == files
