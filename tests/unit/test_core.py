import asyncio

import pytest
from fixtures.satellite import eventually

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
