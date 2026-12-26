import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fixtures.satellite import SATELLITE_VERSION, device_config, eventually, running_satellite
from wyoming.event import Event
from wyoming.ping import Ping

from hic_svnt_nexus.core.config import DeviceConfig, Settings
from hic_svnt_nexus.core.events import (
    AudioCaptureEnded,
    AudioCaptureStarted,
    DeviceControlEvent,
    DeviceEvent,
    DeviceStateChanged,
    PipelineRequested,
)
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.devices.base import AudioFormat, DeviceState, DeviceStatus


@asynccontextmanager
async def running_runtime(*devices: DeviceConfig) -> AsyncGenerator[NexusRuntime]:
    runtime = NexusRuntime(Settings(devices=devices))
    await runtime.start()
    try:
        yield runtime
    finally:
        await runtime.stop()


def status(runtime: NexusRuntime, device_id: str = "test") -> DeviceStatus:
    result = runtime.devices.status(device_id)
    assert result is not None
    return result


async def reaches(runtime: NexusRuntime, state: DeviceState, device_id: str = "test") -> None:
    await eventually(lambda: status(runtime, device_id).state is state)


async def test_connects_and_reports_capabilities() -> None:
    async with (
        running_satellite() as satellite,
        running_runtime(device_config(satellite.port)) as runtime,
    ):
        assert status(runtime).capabilities is None
        await reaches(runtime, DeviceState.CONNECTED)
        current = status(runtime)
        assert current.capabilities is not None
        assert current.capabilities.version == SATELLITE_VERSION
        assert current.last_communication is not None
        assert current.last_error is None
        assert current.audio.pipeline_requests == 0
        await eventually(lambda: satellite.count("run-satellite") == 1)


async def test_heartbeat_keeps_one_connection_and_updates_last_communication() -> None:
    async with (
        running_satellite() as satellite,
        running_runtime(device_config(satellite.port)) as runtime,
    ):
        await reaches(runtime, DeviceState.CONNECTED)
        first = status(runtime).last_communication
        await eventually(lambda: satellite.count("ping") >= 3)
        last = status(runtime).last_communication
        assert first is not None and last is not None and last > first
        assert satellite.connections == 1


async def test_answers_ping_from_satellite() -> None:
    async with (
        running_satellite() as satellite,
        running_runtime(device_config(satellite.port)) as runtime,
    ):
        await reaches(runtime, DeviceState.CONNECTED)
        await satellite.send(Ping(text="hello").event())
        await eventually(lambda: satellite.count("pong") == 1)
        [pong] = [event for event in satellite.received if event.type == "pong"]
        assert pong.data == {"text": "hello"}


async def test_missing_pong_drops_the_connection_and_recovers() -> None:
    async with running_satellite() as satellite:
        satellite.answer_ping = False
        config = device_config(satellite.port, connect_timeout=0.1)
        async with running_runtime(config) as runtime:
            await eventually(lambda: "no reply to ping" in (status(runtime).last_error or ""))
            satellite.answer_ping = True
            await reaches(runtime, DeviceState.CONNECTED)


async def test_open_socket_without_info_is_not_connected() -> None:
    async with running_satellite() as satellite:
        satellite.answer_describe = False
        config = device_config(satellite.port, connect_timeout=0.05)
        async with running_runtime(config) as runtime:
            await reaches(runtime, DeviceState.ERROR)
            assert "no reply to describe" in (status(runtime).last_error or "")
            satellite.answer_describe = True
            await reaches(runtime, DeviceState.CONNECTED)


async def test_malformed_event_only_costs_the_connection() -> None:
    async with (
        running_satellite() as satellite,
        running_runtime(device_config(satellite.port)) as runtime,
    ):
        for garbage in (b"not json\n", b"[]\n", b"{}\n"):
            await reaches(runtime, DeviceState.CONNECTED)
            before = satellite.connections
            await satellite.send_raw(garbage)
            await eventually(lambda before=before: satellite.connections > before)
        await reaches(runtime, DeviceState.CONNECTED)


async def test_reconnects_after_device_restart() -> None:
    async with (
        running_satellite() as satellite,
        running_runtime(device_config(satellite.port)) as runtime,
    ):
        await reaches(runtime, DeviceState.CONNECTED)
        await satellite.stop()
        await reaches(runtime, DeviceState.RECONNECTING)
        assert status(runtime).last_error
        assert status(runtime).capabilities is not None
        await satellite.start()
        await reaches(runtime, DeviceState.CONNECTED)
        assert satellite.connections == 2


async def test_failed_device_does_not_affect_healthy_devices() -> None:
    async with running_satellite() as one, running_satellite() as two:
        async with running_satellite() as gone:
            pass
        configs = (
            device_config(one.port, "one"),
            device_config(gone.port, "gone"),
            device_config(two.port, "two"),
        )
        async with running_runtime(*configs) as runtime:
            await reaches(runtime, DeviceState.CONNECTED, "one")
            await reaches(runtime, DeviceState.CONNECTED, "two")
            await reaches(runtime, DeviceState.RECONNECTING, "gone")
            await one.stop()
            await reaches(runtime, DeviceState.RECONNECTING, "one")
            pings = two.count("ping")
            await eventually(lambda: two.count("ping") >= pings + 2)
            assert status(runtime, "two").state is DeviceState.CONNECTED
            assert two.connections == 1


async def test_shutdown_closes_connections_and_leaves_no_tasks() -> None:
    async with running_satellite() as satellite, running_satellite() as silent:
        silent.answer_describe = False
        before = asyncio.all_tasks()
        configs = (device_config(satellite.port), device_config(silent.port, "silent"))
        async with running_runtime(*configs) as runtime:
            await reaches(runtime, DeviceState.CONNECTED)
        assert {s.state for s in runtime.devices.statuses()} == {DeviceState.DISCONNECTED}
        await eventually(lambda: satellite.open_connections + silent.open_connections == 0)
        await eventually(lambda: asyncio.all_tasks() <= before)


async def test_bounded_capture_reports_metadata_and_ends_the_request() -> None:
    events: list[DeviceEvent] = []
    async with (
        running_satellite() as satellite,
        running_runtime(device_config(satellite.port)) as runtime,
    ):
        await reaches(runtime, DeviceState.CONNECTED)
        with runtime.events.subscribe() as queue:
            await satellite.request_pipeline()
            await eventually(lambda: status(runtime).audio.capturing)
            for _ in range(3):  # The last chunk arrives after the limit.
                await satellite.send_audio(0.5)
            await eventually(lambda: satellite.count("error") == 1)
            await satellite.send(Event("played"))
            while not events or events[-1] != DeviceControlEvent("test", "played"):
                events.append(await asyncio.wait_for(queue.get(), 1))
        audio = status(runtime).audio

    assert events[:-1] == [
        PipelineRequested("test", "asr", "alexa"),
        AudioCaptureStarted("test", AudioFormat(16000, 2, 1)),
        AudioCaptureEnded("test", 2, 32000, 1.0, "limit reached"),
    ]
    assert not audio.capturing
    assert (audio.pipeline_requests, audio.captures_with_audio) == (1, 1)
    assert audio.last_capture_seconds == 1.0


async def test_disconnect_ends_capture() -> None:
    async with (
        running_satellite() as satellite,
        running_runtime(device_config(satellite.port)) as runtime,
    ):
        await reaches(runtime, DeviceState.CONNECTED)
        with runtime.events.subscribe() as queue:
            await satellite.request_pipeline()
            await eventually(lambda: status(runtime).audio.capturing)
            satellite.drop()
            await eventually(lambda: not status(runtime).audio.capturing)
            received = [queue.get_nowait() for _ in range(queue.qsize())]
        assert AudioCaptureEnded("test", 0, 0, 0.0, "disconnected") in received
        await reaches(runtime, DeviceState.CONNECTED)
        assert not any(
            isinstance(e, DeviceStateChanged) and e.state is DeviceState.ERROR for e in received
        )
