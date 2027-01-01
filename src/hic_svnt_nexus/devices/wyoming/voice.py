"""Voice requests of one connection: audio in, a reply out, and its acknowledgement.

The device acknowledges each ``audio-stop`` with a ``played`` that does not say which
one it means. So at most one playback is open, and anything that contradicts this ends
the connection. The next one waits until nothing old can arrive; see ``_settle``.

A sender may wait for its turn, and lose its right to send meanwhile. So that right is
examined when the event is committed to the connection, and not only before.
"""

import asyncio
import logging
import time
from collections import deque
from collections.abc import AsyncGenerator, Callable
from typing import Literal

from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.event import Event
from wyoming.satellite import RunSatellite

from hic_svnt_nexus.devices.base import (
    MAX_REPLY_SECONDS,
    SPEECH_FORMAT,
    AudioFormat,
    DeviceBusyError,
    DeviceConnectionError,
    DeviceError,
    DeviceProtocolError,
    PlaybackOutOfStepError,
    PlaybackResult,
    VoiceRequestClosedError,
    VoiceRequestHandler,
)
from hic_svnt_nexus.devices.wyoming import adapter
from hic_svnt_nexus.devices.wyoming.client import WyomingClient

_LOGGER = logging.getLogger(__name__)

# How much audio may wait to be read, which is also the longest request.
_MAX_QUEUED_BYTES = 20 * SPEECH_FORMAT.bytes_per_second
# The same for the number of pieces, which may be tiny. A Donkey sends about 50 a second.
_MAX_QUEUED_PIECES = 4000
_PIECES_PER_SECOND = 10
# For a whole reply. Only the network limits it, because the device queues the audio.
_SEND_TIMEOUT = 15.0
# How long after the end of the audio an acknowledgement is awaited.
_ACKNOWLEDGEMENT_GRACE = 5.0
# An acknowledgement earlier than this before the end means that the reply was cut.
_EARLY = 0.5
# Without an acknowledgement for this long, none of an earlier connection is left.
_QUIET = 1.0
_SETTLE_TIMEOUT = MAX_REPLY_SECONDS + _ACKNOWLEDGEMENT_GRACE


class Renewal(DeviceError):
    """Ends a connection that has no fault, so that a new one can take its place."""


class _Playback:
    """A reply, until its acknowledgement.

    Before ``started``, nothing was committed, so it can be given up without a trace.
    From ``stopped`` on, an acknowledgement is possible.
    """

    def __init__(self) -> None:
        self.began = time.monotonic()
        self.seconds = 0.0
        self.started = False
        self.stopped = False
        self.result: asyncio.Future[PlaybackResult] = asyncio.get_running_loop().create_future()
        self.deadline: asyncio.TimerHandle | None = None

    @property
    def remaining(self) -> float:
        return self.began + self.seconds - time.monotonic()

    def close(self, result: PlaybackResult) -> None:
        if self.deadline is not None:
            self.deadline.cancel()
        if not self.result.done():  # Cancelled with the task that awaited it.
            self.result.set_result(result)


class VoiceLink:
    """What voice needs of one connection. Do not reuse it for another.

    The session's reader calls ``begin``, ``add_audio`` and ``acknowledge``. An error
    that these raise ends the connection, like any other of the reader. ``watch`` ends
    it for errors that are noticed elsewhere; ``on_failure`` learns of them at once.

    Without ``on_request``, nobody wants voice requests. The link then only opens the
    connection, after waiting for what an earlier one may have left.
    """

    def __init__(
        self,
        device_id: str,
        client: WyomingClient,
        on_request: VoiceRequestHandler | None,
        on_listening_ended: Callable[[], None],
        on_failure: Callable[[DeviceError], None],
        *,
        settled: bool,
    ) -> None:
        self.settled = settled
        """Whether nothing is open that a later connection would have to wait for."""
        self.on_listening_ended = on_listening_ended
        self._device_id = device_id
        self._client = client
        self._on_request = on_request
        self._on_failure = on_failure
        self._failure: asyncio.Future[DeviceError] = asyncio.get_running_loop().create_future()
        self._request: _Request | None = None
        self._playback: _Playback | None = None
        self._ready = False
        self._closed = False
        self._acknowledged = asyncio.Event()

    @property
    def wants_requests(self) -> bool:
        return self._on_request is not None

    @property
    def busy(self) -> bool:
        """Whether a request or a playback is open."""
        return self._request is not None or self._playback is not None

    def renew(self) -> None:
        """End the connection. The next one must not rely on what this one left."""
        self.settled = False
        self._revoke(Renewal("the connection is renewed"))

    def _revoke(self, reason: DeviceError) -> None:
        """From now on, no request or playback can commit anything to this connection."""
        if not self._failure.done():
            self._failure.set_result(reason)
        self.close_request()

    async def watch(self) -> None:
        """Raise the first failure that the reader does not raise itself."""
        raise await asyncio.shield(self._failure)

    async def run(self, on_connected: Callable[[], None]) -> None:
        """Allow the device to make requests; ends only by raising."""
        if not self.settled:
            await self._settle()
        self._ready = True
        await self._client.send(RunSatellite().event())
        if not self._failure.done():  # It may have been renewed meanwhile.
            on_connected()
        await self.watch()

    async def _settle(self) -> None:
        """Wait until nothing of an earlier connection can arrive.

        Its audio may still be playing, or being discarded after an interruption. The
        device handles audio in order, so it answers this ``audio-stop`` last.
        """
        _LOGGER.info("%s: waiting until earlier audio has ended", self._device_id)
        await self._client.send(AudioStop().event())
        try:
            async with asyncio.timeout(_SETTLE_TIMEOUT):
                await self._acknowledged.wait()
                while await self._acknowledged_again():
                    pass
        except TimeoutError as err:
            raise DeviceProtocolError(
                f"earlier audio did not end within {_SETTLE_TIMEOUT:g}s"
            ) from err
        self.settled = True

    async def _acknowledged_again(self) -> bool:
        self._acknowledged.clear()
        try:
            async with asyncio.timeout(_QUIET):
                return await self._acknowledged.wait()
        except TimeoutError:
            return False

    def begin(self, wake_word: str | None) -> None:
        """Replace the current request by a new one."""
        if not self._ready:
            raise self._contradiction("a request before it was allowed")
        if self._playback is not None:
            if self._playback.started:
                raise self._contradiction("a new request without acknowledging the last reply")
            self._playback = None  # The device knows nothing of it, and never will.
        assert self._on_request is not None
        self.close_request()
        self._request = _Request(self, self._device_id, wake_word)
        self._on_request(self._request)

    async def add_audio(self, audio_format: AudioFormat, data: bytes) -> None:
        """Pass on audio of the current request, without waiting for its consumer."""
        if audio_format != SPEECH_FORMAT:
            raise DeviceProtocolError("voice needs audio with 16 kHz, 16 bits and one channel")
        request = self._request
        if request is not None and not request.add_audio(data):
            _LOGGER.warning("%s: a request was dropped, because nobody read it", self._device_id)
            self.on_listening_ended()
            self.close_request()
            await self._client.send(adapter.request_failed())

    def acknowledge(self) -> None:
        """Match a ``played`` with the open playback."""
        if not self._ready:
            self._acknowledged.set()
            return
        if not self.wants_requests:
            return
        playback = self._playback
        if playback is None or not playback.stopped:
            raise self._contradiction("an acknowledgement without a reply")
        early = playback.remaining > _EARLY
        self._playback = None
        self.settled = True
        playback.close(PlaybackResult.CUT if early else PlaybackResult.PLAYED)

    def close_request(self) -> None:
        if self._request is not None:
            self._request.close()

    def forget(self, request: "_Request") -> None:
        if self._request is request:
            self._request = None

    def close(self) -> None:
        """Give up what is open, because the connection has ended."""
        self._closed = True
        self.close_request()
        if self._playback is not None:
            self._playback.close(PlaybackResult.UNCONFIRMED)
            self._playback = None

    async def send(self, event: Event, commit: Callable[[], None]) -> None:
        """Send for a request or playback. A failure ends the connection too.

        ``commit`` raises ``VoiceRequestClosedError`` if the sender has become obsolete.
        """

        def commit_if_allowed() -> None:
            if self._closed or self._failure.done():
                raise VoiceRequestClosedError("the connection was given up")
            commit()

        try:
            await self._client.send(event, commit_if_allowed)
        except VoiceRequestClosedError:
            raise  # Nothing was sent, and nothing is wrong with the connection.
        except DeviceError as err:
            self._fail(err)
            raise VoiceRequestClosedError("the connection was lost") from err

    async def play_unrequested(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
        if self.busy:
            raise DeviceBusyError("a voice request is open")
        check_reply(pcm, audio_format)
        return await self.play(pcm, audio_format)

    async def play(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
        self._playback = playback = _Playback()
        try:
            try:
                await self._send_audio(playback, pcm, audio_format)
            except asyncio.CancelledError:
                if playback.started:
                    await self._send_stop(playback)
                raise
            await self._send_stop(playback)
        finally:
            if not playback.started:
                if self._playback is playback:
                    self._playback = None
            elif not playback.stopped:
                # The device would wait for more audio, and never acknowledge this one.
                self._fail(DeviceConnectionError("the end of a reply could not be sent"))
        return await playback.result

    async def _send_audio(self, playback: _Playback, pcm: bytes, audio_format: AudioFormat) -> None:
        rate, width, channels = audio_format.rate, audio_format.width, audio_format.channels
        size = rate // _PIECES_PER_SECOND * width * channels

        def check() -> None:
            if self._playback is not playback:
                raise VoiceRequestClosedError("a newer voice request has begun")

        def start() -> None:
            check()
            playback.started = True
            playback.began = time.monotonic()
            self.settled = False

        try:
            async with asyncio.timeout(_SEND_TIMEOUT):
                await self.send(AudioStart(rate, width, channels).event(), start)
                for offset in range(0, len(pcm), size):
                    piece = pcm[offset : offset + size]
                    playback.seconds += len(piece) / audio_format.bytes_per_second
                    await self.send(AudioChunk(rate, width, channels, piece).event(), check)
        except TimeoutError as err:
            self._fail(DeviceConnectionError(f"timed out sending a reply after {_SEND_TIMEOUT:g}s"))
            raise VoiceRequestClosedError("the connection was too slow") from err

    async def _send_stop(self, playback: _Playback) -> None:
        def stop() -> None:
            # The answer may arrive before the sending task continues.
            playback.stopped = True
            playback.deadline = asyncio.get_running_loop().call_later(
                max(playback.remaining, 0) + _ACKNOWLEDGEMENT_GRACE, self._miss_acknowledgement
            )

        await self.send(AudioStop().event(), stop)

    def _miss_acknowledgement(self) -> None:
        self._contradiction("no acknowledgement of a reply")

    def _contradiction(self, observed: str) -> PlaybackOutOfStepError:
        """From now on, no acknowledgement of this connection can be trusted."""
        self.settled = False
        error = PlaybackOutOfStepError(f"playback is out of step: {observed}")
        self._fail(error)
        return error

    def _fail(self, error: DeviceError) -> None:
        # The first error is the cause of the others.
        if not self._closed and not self._failure.done():
            self._revoke(error)
            self._on_failure(error)


def check_reply(pcm: bytes, audio_format: AudioFormat) -> None:
    if audio_format.width != 2 or not pcm or len(pcm) % (2 * audio_format.channels):
        raise ValueError("a reply needs whole samples of 16 bits")
    if len(pcm) > MAX_REPLY_SECONDS * audio_format.bytes_per_second:
        raise ValueError(f"a reply may last {MAX_REPLY_SECONDS:g} s at most")


class _Request:
    """Implements ``VoiceRequest``."""

    def __init__(self, link: VoiceLink, device_id: str, wake_word: str | None) -> None:
        self._link = link
        self._device_id = device_id
        self._wake_word = wake_word
        self._closed = asyncio.Event()
        self._listening = True
        # Its reply or its end has begun; there is only one.
        self._answered = False
        # A notice may come before it, also only once.
        self._notice: Literal["none", "open", "ended"] = "none"
        self._pieces: deque[bytes] = deque()
        self._queued_bytes = 0
        self._changed = asyncio.Event()

    @property
    def device_id(self) -> str:
        return self._device_id

    @property
    def wake_word(self) -> str | None:
        return self._wake_word

    async def audio(self) -> AsyncGenerator[bytes]:
        while True:
            self._check()
            if self._pieces:
                piece = self._pieces.popleft()
                self._queued_bytes -= len(piece)
                yield piece
            elif self._listening:
                self._changed.clear()
                await self._changed.wait()
            else:
                return

    async def stop_listening(self) -> None:
        self._check()
        if self._listening:
            self._end_listening()
            await self._link.send(adapter.listening_ended(), self._check)

    async def play_notice(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
        check_reply(pcm, audio_format)
        self._check()
        if self._answered or self._notice != "none":
            raise RuntimeError("a notice comes once, and before the reply")
        self._notice = "open"
        self._end_listening()
        played = False
        try:
            result = await self._link.play(pcm, audio_format)
            played = result is PlaybackResult.PLAYED
            return result
        finally:
            self._notice = "ended"
            if not played:
                self.close()

    async def play(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
        check_reply(pcm, audio_format)
        self._check()
        self._answer()
        self._end_listening()
        try:
            return await self._link.play(pcm, audio_format)
        finally:
            self.close()

    async def end_quietly(self) -> None:
        await self._end(adapter.nothing_said())

    async def fail(self) -> None:
        await self._end(adapter.request_failed())

    async def wait_closed(self) -> None:
        await self._closed.wait()

    def add_audio(self, data: bytes) -> bool:
        """Queue ``data`` and return whether there was room for it."""
        if self._listening and not self._closed.is_set():
            if (
                self._queued_bytes + len(data) > _MAX_QUEUED_BYTES
                or len(self._pieces) >= _MAX_QUEUED_PIECES
            ):
                return False
            self._pieces.append(data)
            self._queued_bytes += len(data)
            self._changed.set()
        return True

    def close(self) -> None:
        self._closed.set()
        self._pieces.clear()
        self._changed.set()
        self._link.forget(self)

    async def _end(self, event: Event) -> None:
        self._check()
        self._answer()
        self._end_listening()
        try:
            await self._link.send(event, self._check)
        finally:
            self.close()

    def _answer(self) -> None:
        if self._answered:
            raise RuntimeError("the reply or the end of the request has begun")
        if self._notice == "open":
            raise RuntimeError("the notice has not ended")
        self._answered = True

    def _end_listening(self) -> None:
        if self._listening:
            self._listening = False
            self._changed.set()
            self._link.on_listening_ended()

    def _check(self) -> None:
        if self._closed.is_set():
            raise VoiceRequestClosedError("the voice request is closed")
