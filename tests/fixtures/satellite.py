"""Simulated Wyoming satellite and helpers, modelled on Echo Dot Assist."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Any

from wyoming.audio import AudioChunk
from wyoming.event import Event, async_read_event, async_write_event
from wyoming.info import Attribution, Info, Satellite
from wyoming.pipeline import PipelineStage, RunPipeline

from hic_svnt_nexus.core.config import DeviceConfig

SATELLITE_VERSION = "1.2.3"


class SimulatedSatellite:
    """TCP server that answers like the firmware, with switchable faults."""

    def __init__(self) -> None:
        self.port = 0
        self.answer_describe = True
        self.answer_ping = True
        self.connections = 0
        self.received: list[Event] = []
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    @property
    def open_connections(self) -> int:
        return len(self._writers)

    def count(self, event_type: str) -> int:
        return sum(event.type == event_type for event in self.received)

    async def start(self) -> None:
        """Listen on the same port as before, if any."""
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            self._server = None
        self.drop()
        await eventually(lambda: not self._writers)

    def drop(self) -> None:
        for writer in self._writers:
            writer.close()

    async def send(self, event: Event) -> None:
        for writer in tuple(self._writers):
            await async_write_event(event, writer)

    async def send_raw(self, data: bytes) -> None:
        for writer in tuple(self._writers):
            writer.write(data)
            await writer.drain()

    async def request_pipeline(self) -> None:
        await self.send(
            RunPipeline(PipelineStage.ASR, PipelineStage.TTS, wake_word_name="alexa").event()
        )

    async def send_audio(self, seconds: float, rate: int = 16000) -> None:
        await self.send(AudioChunk(rate, 2, 1, bytes(int(rate * seconds) * 2)).event())

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        self._writers.add(writer)
        try:
            while event := await async_read_event(reader):
                self.received.append(event)
                if event.type == "describe" and self.answer_describe:
                    await async_write_event(satellite_info(), writer)
                elif event.type == "ping" and self.answer_ping:
                    await async_write_event(Event("pong"), writer)
        except (OSError, EOFError):
            pass
        finally:
            self._writers.discard(writer)
            writer.close()


def satellite_info() -> Event:
    return Info(
        satellite=Satellite(
            name="simulated",
            attribution=Attribution("test", ""),
            installed=True,
            description="Simulated satellite",
            version=SATELLITE_VERSION,
            has_vad=False,
            active_wake_words=["alexa"],
            max_active_wake_words=1,
            supports_trigger=True,
        )
    ).event()


@asynccontextmanager
async def running_satellite() -> AsyncGenerator[SimulatedSatellite]:
    satellite = SimulatedSatellite()
    await satellite.start()
    try:
        yield satellite
    finally:
        await satellite.stop()


def device_config(port: int, device_id: str = "test", **overrides: Any) -> DeviceConfig:
    """Device configuration with timings suited to tests."""
    values: dict[str, Any] = {
        "id": device_id,
        "name": device_id.title(),
        "host": "127.0.0.1",
        "port": port,
        "connect_timeout": 0.3,
        "heartbeat_interval": 0.05,
        "capture_limit": 1.0,
        "reconnect": {"initial_delay": 0.02, "max_delay": 0.05},
    }
    return DeviceConfig.model_validate(values | overrides)


async def eventually(condition: Callable[[], object], limit: float = 3.0) -> None:
    """Wait until ``condition`` holds."""
    async with asyncio.timeout(limit):
        while not condition():  # noqa: ASYNC110 - polls arbitrary state
            await asyncio.sleep(0.005)
