"""Simulated Wyoming satellite and helpers, modelled on Echo Dot Assist."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager, suppress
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
        # Playback, as in the firmware: one queue, which outlives connections.
        self.plays = False
        self.running = False
        self.speaking = False
        self.sounds: list[float] = []
        self._cut = asyncio.Event()
        self._wake_after_cut = False
        self._queue: asyncio.Queue[tuple[str, float]] = asyncio.Queue()
        self._player: asyncio.Task[None] | None = None

    @property
    def open_connections(self) -> int:
        return len(self._writers)

    def count(self, event_type: str) -> int:
        return sum(event.type == event_type for event in self.received)

    async def start(self) -> None:
        """Listen on the same port as before, if any."""
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        if self._player is None:
            self._player = asyncio.create_task(self._play())

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            self._server = None
        self.drop()
        await eventually(lambda: not self._writers)

    async def close(self) -> None:
        await self.stop()
        if self._player:
            self._player.cancel()
            await asyncio.gather(self._player, return_exceptions=True)

    async def wake(self) -> None:
        """Hear the wake word: cut a reply, or begin a request."""
        if self.speaking:
            self._wake_after_cut = True
            self._cut.set()
        else:
            await eventually(lambda: self.running)
            await self.request_pipeline()

    async def _play(self) -> None:
        while True:
            kind, seconds = await self._queue.get()
            if kind == "audio-start":
                self.speaking = True
                self.sounds.append(0.0)
            elif kind == "audio-chunk" and not self._cut.is_set():
                try:
                    async with asyncio.timeout(seconds):
                        await self._cut.wait()
                except TimeoutError:
                    self.sounds[-1] += seconds
            elif kind == "audio-stop":
                self._cut.clear()
                with suppress(OSError):  # The connection may be closing.
                    await self.send(Event("played"))
                self.speaking = False
                if self._wake_after_cut and self.running:
                    await self.request_pipeline()
                self._wake_after_cut = False

    def drop(self) -> None:
        for writer in self._writers:
            writer.close()

    async def send(self, event: Event) -> None:
        for writer in tuple(self._writers):
            if not writer.is_closing():
                await async_write_event(event, writer)

    async def send_raw(self, data: bytes) -> None:
        for writer in tuple(self._writers):
            writer.write(data)
            await writer.drain()

    async def request_pipeline(self) -> None:
        await self.send(
            RunPipeline(PipelineStage.ASR, PipelineStage.TTS, wake_word_name="alexa").event()
        )

    async def send_audio(self, seconds: float, rate: int = 16000, sample: bytes = b"\0\0") -> None:
        await self.send(AudioChunk(rate, 2, 1, sample * int(rate * seconds)).event())

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        self.running = False
        self._writers.add(writer)
        try:
            while event := await async_read_event(reader):
                self.received.append(event)
                if event.type == "describe" and self.answer_describe:
                    await async_write_event(satellite_info(), writer)
                elif event.type == "ping" and self.answer_ping:
                    await async_write_event(Event("pong"), writer)
                elif event.type == "run-satellite":
                    self.running = True
                elif self.plays and event.type.startswith("audio-"):
                    size = len(event.payload or b"")
                    seconds = AudioChunk.from_event(event).seconds if size else 0.0
                    self._queue.put_nowait((event.type, seconds))
        except (OSError, EOFError):
            pass
        finally:
            self._writers.discard(writer)
            self.running = self.running and bool(self._writers)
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
        await satellite.close()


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
