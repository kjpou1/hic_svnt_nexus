import asyncio
from contextlib import suppress

import pytest
from fixtures.satellite import eventually

from hic_svnt_nexus.core import supervisor as supervisors
from hic_svnt_nexus.core.events import DeviceControlEvent, EventBus
from hic_svnt_nexus.core.supervisor import TaskSupervisor


async def test_supervisor_restarts_crashed_task_without_affecting_others() -> None:
    supervisor = TaskSupervisor(restart_delay=0.01)
    attempts = 0
    healthy_cancelled = False

    async def crashing() -> None:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("defect")

    async def healthy() -> None:
        nonlocal healthy_cancelled
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            healthy_cancelled = True
            raise

    supervisor.start("crashing", crashing)
    supervisor.start("healthy", healthy)
    await eventually(lambda: attempts >= 3)
    assert not healthy_cancelled

    await supervisor.stop()
    assert healthy_cancelled
    assert not supervisor.running


@pytest.mark.parametrize("ending", ["returns", "crashes"])
async def test_stubborn_task_is_not_restarted_after_the_shutdown(
    ending: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """It ignores its cancellation, and ends only after the deadline of the shutdown."""
    monkeypatch.setattr(supervisors, "_STOP_TIMEOUT", 0.01)
    supervisor = TaskSupervisor(restart_delay=0)
    permission = asyncio.Event()
    starts = 0

    async def stubborn() -> None:
        nonlocal starts
        starts += 1
        while not permission.is_set():
            with suppress(asyncio.CancelledError):
                await permission.wait()
        if ending == "crashes":
            raise RuntimeError("late defect")

    supervisor.start("stubborn", stubborn)
    await eventually(lambda: starts)
    assert not await supervisor.stop()
    assert supervisor.running == {"stubborn"}  # Still owned, and not forgotten.
    task = supervisor._tasks["stubborn"]

    permission.set()  # Nothing cancels it again: it has to end by itself.
    done, _ = await asyncio.wait([task], timeout=1)
    assert done
    assert starts == 1
    await eventually(lambda: not supervisor.running)
    assert ("late defect" in caplog.text) == (ending == "crashes")
    assert await supervisor.stop()


async def test_task_that_crashes_when_cancelled_is_not_restarted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    supervisor = TaskSupervisor(restart_delay=0)
    starts = 0

    async def crashes() -> None:
        nonlocal starts
        starts += 1
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise RuntimeError("while stopping") from None

    supervisor.start("crashes", crashes)
    await eventually(lambda: starts)
    assert await supervisor.stop()
    assert starts == 1
    assert "while stopping" in caplog.text


async def test_supervisor_starts_nothing_once_the_shutdown_has_begun() -> None:
    supervisor = TaskSupervisor()
    await supervisor.stop()
    with pytest.raises(RuntimeError, match="stopping"):
        supervisor.start("task", asyncio.Event().wait)  # type: ignore[arg-type]
    assert not supervisor.running


async def test_supervisor_rejects_duplicate_names() -> None:
    supervisor = TaskSupervisor()
    supervisor.start("task", asyncio.Event().wait)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="already supervised"):
        supervisor.start("task", asyncio.Event().wait)  # type: ignore[arg-type]
    await supervisor.stop()


async def test_event_bus_drops_oldest_for_slow_subscriber() -> None:
    bus = EventBus(queue_size=2)
    with bus.subscribe() as queue:
        for number in range(3):
            bus.publish(DeviceControlEvent("test", str(number)))
        received = [queue.get_nowait() for _ in range(queue.qsize())]
    assert received == [DeviceControlEvent("test", "1"), DeviceControlEvent("test", "2")]
