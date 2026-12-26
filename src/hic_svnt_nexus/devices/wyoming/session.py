"""Persistent session with one Wyoming satellite."""

import asyncio
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from wyoming.audio import AudioChunk
from wyoming.event import Event
from wyoming.info import Describe, Info
from wyoming.ping import Ping, Pong
from wyoming.pipeline import RunPipeline
from wyoming.satellite import RunSatellite

from hic_svnt_nexus.core.config import DeviceConfig
from hic_svnt_nexus.core.events import (
    AudioCaptureEnded,
    AudioCaptureStarted,
    DeviceControlEvent,
    DeviceStateChanged,
    EventBus,
    PipelineRequested,
)
from hic_svnt_nexus.devices.base import (
    AudioFormat,
    AudioStatus,
    DeviceCapabilities,
    DeviceConnectionError,
    DeviceError,
    DeviceProtocolError,
    DeviceState,
    DeviceStatus,
)
from hic_svnt_nexus.devices.wyoming import adapter
from hic_svnt_nexus.devices.wyoming.client import WyomingClient

_CAPTURE_IDLE_SECONDS = 2.0


@dataclass(slots=True)
class _Capture:
    """Running totals of a capture. Audio is measured and discarded."""

    format: AudioFormat | None = None
    chunks: int = 0
    bytes: int = 0
    last_activity: float = 0.0

    @property
    def seconds(self) -> float:
        if self.format is None:
            return 0.0
        return self.bytes / (self.format.rate * self.format.width * self.format.channels)


class WyomingSession:
    """Keeps a single connection to a satellite and tracks its state.

    While connected, one task reads all incoming events and another sends
    heartbeats. Status queries never touch the network.
    """

    def __init__(self, config: DeviceConfig, events: EventBus) -> None:
        self._config = config
        self._events = events
        self._state = DeviceState.DISCONNECTED
        self._capabilities: DeviceCapabilities | None = None
        self._last_communication: datetime | None = None
        self._last_error: str | None = None
        self._last_error_at: datetime | None = None
        self._audio = AudioStatus()
        self._capture: _Capture | None = None
        self._pong = asyncio.Event()

    @property
    def device_id(self) -> str:
        return self._config.id

    def status(self) -> DeviceStatus:
        return DeviceStatus(
            config=self._config,
            state=self._state,
            capabilities=self._capabilities,
            last_communication=self._last_communication,
            last_error=self._last_error,
            last_error_at=self._last_error_at,
            audio=self._audio,
        )

    async def run(self) -> None:
        """Connect, and reconnect with bounded backoff, until cancelled."""
        policy = self._config.reconnect
        delay = policy.initial_delay
        self._set_state(DeviceState.CONNECTING)
        try:
            while True:
                try:
                    await self._run_connection()
                except DeviceError as err:
                    if self._state is DeviceState.CONNECTED:
                        delay = policy.initial_delay
                    self._fail(err)
                await asyncio.sleep(delay)
                delay = policy.next_delay(delay)
        except Exception as err:
            self._record_error(f"internal error: {err!r}")
            self._set_state(DeviceState.ERROR, self._last_error)
            raise
        except asyncio.CancelledError:
            self._set_state(DeviceState.DISCONNECTED)
            raise

    async def _run_connection(self) -> None:
        """Serve one connection; always ends by raising."""
        client = WyomingClient(self._config.host, self._config.port, self._config.connect_timeout)
        try:
            await client.connect()
            await self._handshake(client)
            await self._serve(client)
        finally:
            self._end_capture("disconnected")
            await client.close()

    async def _handshake(self, client: WyomingClient) -> None:
        """Identify the satellite, then allow it to request pipelines."""
        await client.send(Describe().event())
        try:
            async with asyncio.timeout(self._config.connect_timeout):
                while not Info.is_type((event := await client.read()).type):
                    self._touch()
        except TimeoutError as err:
            # Satellites may serve one client at a time while the kernel still
            # accepts further connections, so an open socket proves nothing.
            raise DeviceProtocolError(
                "connected, but no reply to describe; the satellite may be serving another client"
            ) from err
        self._touch()
        self._capabilities = adapter.parse_capabilities(event)
        await client.send(RunSatellite().event())
        self._set_state(DeviceState.CONNECTED)

    async def _serve(self, client: WyomingClient) -> None:
        tasks = [
            asyncio.create_task(self._read_events(client), name=f"{self.device_id}:reader"),
            asyncio.create_task(self._heartbeat(client), name=f"{self.device_id}:heartbeat"),
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _read_events(self, client: WyomingClient) -> None:
        while True:
            event = await client.read()
            self._touch()
            await self._handle(client, event)

    async def _heartbeat(self, client: WyomingClient) -> None:
        while True:
            await asyncio.sleep(self._config.heartbeat_interval)
            self._pong.clear()
            await client.send(Ping().event())
            try:
                async with asyncio.timeout(self._config.connect_timeout):
                    await self._pong.wait()
            except TimeoutError as err:
                raise DeviceConnectionError(
                    f"no reply to ping within {self._config.connect_timeout:g}s"
                ) from err
            if self._capture and time.monotonic() - self._capture.last_activity > (
                _CAPTURE_IDLE_SECONDS
            ):
                # Satellites may stop streaming (e.g. muted) without saying so.
                self._end_capture("idle")

    async def _handle(self, client: WyomingClient, event: Event) -> None:
        if AudioChunk.is_type(event.type):
            await self._handle_audio(client, event)
        elif Pong.is_type(event.type):
            self._pong.set()
        elif Ping.is_type(event.type):
            await client.send(Pong(text=Ping.from_event(event).text).event())
        elif Info.is_type(event.type):
            self._capabilities = adapter.parse_capabilities(event)
        elif RunPipeline.is_type(event.type):
            self._begin_capture(adapter.parse_pipeline_request(event))
        else:
            self._events.publish(DeviceControlEvent(self.device_id, event.type))

    def _begin_capture(self, request: RunPipeline) -> None:
        self._end_capture("superseded")
        self._capture = _Capture(last_activity=time.monotonic())
        self._audio = replace(
            self._audio,
            capturing=True,
            pipeline_requests=self._audio.pipeline_requests + 1,
            last_pipeline_request=datetime.now(UTC),
        )
        self._events.publish(
            PipelineRequested(self.device_id, request.start_stage.value, request.wake_word_name)
        )

    async def _handle_audio(self, client: WyomingClient, event: Event) -> None:
        capture = self._capture
        if capture is None:
            return  # Still in flight after the request was ended.
        audio_format, audio = adapter.parse_audio_chunk(event)
        if capture.format is None:
            capture.format = audio_format
            self._audio = replace(
                self._audio,
                captures_with_audio=self._audio.captures_with_audio + 1,
                last_format=audio_format,
            )
            self._events.publish(AudioCaptureStarted(self.device_id, audio_format))
        elif capture.format != audio_format:
            raise DeviceProtocolError("audio format changed during capture")
        capture.chunks += 1
        capture.bytes += len(audio)
        capture.last_activity = time.monotonic()
        if capture.seconds >= self._config.capture_limit:
            self._end_capture("limit reached")
            await client.send(adapter.end_of_request())

    def _end_capture(self, reason: str) -> None:
        capture, self._capture = self._capture, None
        if capture is None:
            return
        seconds = round(capture.seconds, 3)
        self._audio = replace(self._audio, capturing=False, last_capture_seconds=seconds)
        self._events.publish(
            AudioCaptureEnded(self.device_id, capture.chunks, capture.bytes, seconds, reason)
        )

    def _touch(self) -> None:
        self._last_communication = datetime.now(UTC)

    def _fail(self, err: DeviceError) -> None:
        self._record_error(str(err))
        reached = isinstance(err, DeviceProtocolError)
        self._set_state(DeviceState.ERROR if reached else DeviceState.RECONNECTING, str(err))

    def _record_error(self, message: str) -> None:
        self._last_error = message
        self._last_error_at = datetime.now(UTC)

    def _set_state(self, state: DeviceState, error: str | None = None) -> None:
        if state is self._state:
            return
        self._state = state
        self._events.publish(DeviceStateChanged(self.device_id, state, error))
