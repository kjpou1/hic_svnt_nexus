"""The runtime as a context manager: it starts all of its components, or none."""

import asyncio
import logging
import re
import threading
from pathlib import Path

import pytest
from fixtures.satellite import device_config, eventually, running_satellite
from fixtures.tasks import running

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import (
    InferenceDiagnosticsConfig,
    JsonlConfig,
    ObservabilityConfig,
    Settings,
)
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.devices.base import DeviceState
from hic_svnt_nexus.harness.context import ClientId, RunRequest
from hic_svnt_nexus.harness.events import RunCompleted, RunEvent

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


async def test_a_program_asks_without_http_or_devices() -> None:
    before = tasks(), threads()
    runtime = NexusRuntime(storing())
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
    monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    before = tasks(), threads()
    runtime = NexusRuntime(storing())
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


async def test_an_error_in_the_block_stops_the_runtime_and_goes_on() -> None:
    before = tasks(), threads()
    with pytest.raises(StartError):
        async with NexusRuntime(storing()):
            raise StartError
    assert (tasks(), threads()) == before


async def test_a_cancellation_in_the_block_stops_the_runtime_and_goes_on() -> None:
    before = tasks(), threads()
    entered = asyncio.Event()

    async def use() -> None:
        async with NexusRuntime(storing()):
            entered.set()
            await asyncio.Event().wait()

    async with running(use(), entered) as task:
        assert threads() > before[1]
        task.cancel()
        await asyncio.wait([task], timeout=5)
        assert task.cancelled()
    assert (tasks(), threads()) == before


async def test_a_running_runtime_is_neither_entered_again_nor_stopped() -> None:
    async with NexusRuntime(storing()) as runtime:
        supervised, alive = runtime._supervisor.running, threads()
        with pytest.raises(RuntimeError, match="already started"):
            async with runtime:
                pytest.fail("the block must not begin")
        assert runtime._supervisor.running == supervised
        assert threads() == alive
        assert isinstance(await ask(runtime), RunCompleted)


async def test_a_stopped_runtime_cannot_be_entered_again() -> None:
    before = tasks(), threads()
    runtime = NexusRuntime(storing())
    async with runtime:
        pass
    with pytest.raises(RuntimeError):
        async with runtime:
            pytest.fail("the block must not begin")
    assert (tasks(), threads()) == before


async def test_the_server_cleans_up_after_a_failed_start(monkeypatch: pytest.MonkeyPatch) -> None:
    before = tasks(), threads()
    app = create_app(storing())
    fail_at_the_end_of_the_start(monkeypatch, app.state.runtime, StartError())
    with pytest.raises(StartError):
        async with app.router.lifespan_context(app):
            pytest.fail("the server must not serve")
    assert (tasks(), threads()) == before


async def test_the_server_runs_its_runtime_while_it_serves() -> None:
    before = tasks(), threads()
    app = create_app(storing())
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
