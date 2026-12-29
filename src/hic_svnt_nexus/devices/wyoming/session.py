"""Persistent session with one Wyoming satellite."""

import asyncio
import time
from collections.abc import Awaitable
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from wyoming.audio import AudioChunk
from wyoming.event import Event
from wyoming.info import Describe, Info
from wyoming.ping import Ping, Pong
from wyoming.pipeline import RunPipeline
from wyoming.snd import Played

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
    DeviceBusyError,
    DeviceCapabilities,
    DeviceConnectionError,
    DeviceError,
    DeviceProtocolError,
    DeviceState,
    DeviceStatus,
    DeviceUnavailableError,
    LoanEnd,
    PlaybackOutOfStepError,
    VoiceRequestHandler,
)
from hic_svnt_nexus.devices.wyoming import adapter
from hic_svnt_nexus.devices.wyoming.client import WyomingClient
from hic_svnt_nexus.devices.wyoming.loan import Loan
from hic_svnt_nexus.devices.wyoming.voice import Renewal, VoiceLink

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
        return self.bytes / self.format.bytes_per_second


class WyomingSession:
    """Keeps a single connection to a satellite and tracks its state.

    While connected, one task reads all incoming events and another sends
    heartbeats. Status queries never touch the network.

    With ``on_voice_request``, requests are handed over instead of being ended after
    ``capture_limit``. While the device is borrowed, the borrower gets them.
    """

    def __init__(
        self,
        config: DeviceConfig,
        events: EventBus,
        on_voice_request: VoiceRequestHandler | None = None,
    ) -> None:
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
        self._on_voice_request = on_voice_request
        self._voice: VoiceLink | None = None
        # Whether no audio or acknowledgement of an earlier connection can be left.
        # Without voice, nothing was played, and nobody waits for an acknowledgement.
        self._settled = on_voice_request is None
        # Whether the current connection could be used.
        self._was_connected = False
        self._loan: Loan | None = None
        self._loan_deadline: asyncio.TimerHandle | None = None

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
            borrowed=self._loan is not None,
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
                except Renewal:
                    delay = policy.initial_delay
                    self._set_state(DeviceState.RECONNECTING)
                    continue
                except DeviceError as err:
                    if self._was_connected:
                        delay = policy.initial_delay
                    self._fail(err)  # Again, if a connection failed that was in use.
                await asyncio.sleep(delay)
                delay = policy.next_delay(delay)
        except Exception as err:
            self._fail(err)
            raise
        except asyncio.CancelledError:
            self._set_state(DeviceState.DISCONNECTED)
            raise
        finally:
            self._end_loan("device_stopped")

    def borrow(self, seconds: float) -> Loan:
        """Lend the device, and renew the connection for the borrower."""
        if self._loan is not None:
            raise DeviceBusyError("the device is already borrowed")
        if self._state is not DeviceState.CONNECTED:
            raise DeviceUnavailableError(f"the device is {self._state}")
        if self._capture is not None or (self._voice is not None and self._voice.busy):
            raise DeviceBusyError("the device is serving a voice request")
        version = self._capabilities.version if self._capabilities else None
        self._loan = loan = Loan(self.device_id, version, self._finish_loan, self._renew)
        # Here and not in the borrower, which may be suspended or gone by then.
        self._loan_deadline = asyncio.get_running_loop().call_later(
            seconds, self._finish_loan, loan, "timeout"
        )
        self._renew()
        return loan

    def _finish_loan(self, loan: Loan, reason: LoanEnd) -> None:
        if self._loan is loan:
            self._end_loan(reason)
            self._renew()

    def _end_loan(self, reason: LoanEnd) -> None:
        """Take the device back. It stays unavailable until a connection is ready."""
        loan, self._loan = self._loan, None
        if loan is None:
            return
        if self._loan_deadline is not None:
            self._loan_deadline.cancel()
        loan.end(reason)
        self._require_recovery()

    def _renew(self) -> None:
        """Replace the connection by one that begins in a known state."""
        self._require_recovery()
        if self._voice is not None:
            self._voice.renew()

    def _require_recovery(self) -> None:
        """Refuse the device to everyone until the next connection is ready."""
        self._settled = False
        if self._state is DeviceState.CONNECTED:
            self._set_state(DeviceState.RECONNECTING)

    def _fail_loan(self, error: DeviceError) -> None:
        out_of_step = isinstance(error, PlaybackOutOfStepError)
        self._end_loan("out_of_step" if out_of_step else "connection_lost")

    def _fail_voice(self, error: DeviceError) -> None:
        self._fail_loan(error)
        self._fail(error)

    async def _run_connection(self) -> None:
        """Serve one connection; always ends by raising."""
        self._was_connected = False
        loan = self._loan
        client = WyomingClient(
            self._config.host,
            self._config.port,
            self._config.connect_timeout,
            loan.observe if loan is not None else None,
        )
        self._voice = voice = VoiceLink(
            self.device_id,
            client,
            loan.offer if loan is not None else self._on_voice_request,
            lambda: self._end_capture("listening ended"),
            self._fail_voice,
            settled=self._settled,
        )
        try:
            await client.connect()
            await self._identify(client)
            await self._serve(client, voice, loan)
        except Renewal:
            raise
        except DeviceError as err:
            # Before the link is closed, so that the borrower learns of the cause first.
            self._fail_loan(err)
            raise
        finally:
            self._end_capture("disconnected")
            self._voice = None
            voice.close()
            # A loan that has ended meanwhile demands the opposite.
            self._settled = voice.settled and self._loan is loan
            await client.close()

    async def _identify(self, client: WyomingClient) -> None:
        """Ask the satellite what it is."""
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

    async def _serve(self, client: WyomingClient, voice: VoiceLink, loan: Loan | None) -> None:
        def connected() -> None:
            if any(task.done() for task in tasks):
                return  # Another one has just failed, and the end of this one follows.
            self._was_connected = True
            self._set_state(DeviceState.CONNECTED)
            if loan is not None:
                loan.attach(voice)

        tasks = [
            asyncio.create_task(self._refuse_after(work), name=f"{self.device_id}:{name}")
            for name, work in (
                ("reader", self._read_events(client)),
                ("heartbeat", self._heartbeat(client)),
                ("voice", voice.run(connected)),
                ("watch", voice.watch()),
            )
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except asyncio.CancelledError:
            self._set_state(DeviceState.DISCONNECTED)
            raise
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _refuse_after(self, work: Awaitable[None]) -> None:
        """Make the device unavailable in the same step in which its connection fails.

        Everything after that waits: for the other tasks, and for the connection to close.
        Meanwhile, nobody may borrow the device.
        """
        try:
            await work
        except Renewal:
            raise  # Whoever renews a connection has made the device unavailable.
        except Exception as err:
            self._fail(err)
            raise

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
                if self._voice is not None:
                    self._voice.close_request()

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
            request = adapter.parse_pipeline_request(event)
            if self._voice is not None and self._voice.wants_requests:
                self._voice.begin(request.wake_word_name)
            self._begin_capture(request)
        else:
            self._events.publish(DeviceControlEvent(self.device_id, event.type))
            if self._voice is not None and Played.is_type(event.type):
                self._voice.acknowledge()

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
        voice = self._voice if self._voice is not None and self._voice.wants_requests else None
        if voice is not None and not audio:
            return  # No activity either, or a request could stay open without any audio.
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
        if voice is not None:
            await voice.add_audio(audio_format, audio)
        elif capture.seconds >= self._config.capture_limit:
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

    def _fail(self, err: Exception) -> None:
        message = str(err) if isinstance(err, DeviceError) else f"internal error: {err!r}"
        self._last_error = message
        self._last_error_at = datetime.now(UTC)
        unreachable = isinstance(err, DeviceError) and not isinstance(err, DeviceProtocolError)
        self._set_state(DeviceState.RECONNECTING if unreachable else DeviceState.ERROR, message)

    def _set_state(self, state: DeviceState, error: str | None = None) -> None:
        if state is self._state:
            return
        self._state = state
        self._events.publish(DeviceStateChanged(self.device_id, state, error))
