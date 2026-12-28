"""A device that its session lends for a limited time."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import replace

from wyoming.audio import AudioChunk
from wyoming.event import Event

from hic_svnt_nexus.devices.base import (
    AudioFormat,
    DeviceMessage,
    LoanEnd,
    LoanEndedError,
    PlaybackResult,
    VoiceRequest,
)
from hic_svnt_nexus.devices.wyoming.voice import VoiceLink

_MAX_MESSAGES = 256


class Loan:
    """Implements ``BorrowedDevice``.

    ``end`` belongs to the session. It takes effect at once, whatever the borrower does.
    """

    def __init__(
        self,
        device_id: str,
        software_version: str | None,
        finish: Callable[["Loan", LoanEnd], None],
        renew: Callable[[], None],
    ) -> None:
        self._device_id = device_id
        self._software_version = software_version
        self._finish = finish
        self._renew = renew
        self._ended: LoanEnd | None = None
        self._link: VoiceLink | None = None
        # Only the latest: an older one was closed when this one arrived.
        self._request: VoiceRequest | None = None
        self._messages: list[DeviceMessage] = []
        self._changed = asyncio.Event()

    @property
    def device_id(self) -> str:
        return self._device_id

    @property
    def software_version(self) -> str | None:
        return self._software_version

    @property
    def ended(self) -> LoanEnd | None:
        return self._ended

    async def ready(self) -> None:
        await self._wait_for(lambda: self._link)

    async def next_request(self) -> VoiceRequest:
        request = await self._wait_for(lambda: self._request)
        self._request = None
        return request

    async def play(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
        link = await self._wait_for(lambda: self._link)
        try:
            result = await link.play_unrequested(pcm, audio_format)
        finally:
            self._check()
        return result

    async def reconnect(self) -> None:
        self._check()
        self._link = self._request = None
        self._renew()
        await self.ready()

    def messages(self) -> list[DeviceMessage]:
        messages, self._messages = self._messages, []
        return messages

    def release(self) -> None:
        self._finish(self, "released")

    # For the session

    def attach(self, link: VoiceLink) -> None:
        self._link = link
        self._changed.set()

    def offer(self, request: VoiceRequest) -> None:
        self._request = request
        self._changed.set()

    def observe(self, sent: bool, event: Event) -> None:
        if self._ended is not None:
            return
        now, size = time.monotonic(), len(event.payload or b"")
        if AudioChunk.is_type(event.type) and not size:
            return  # Would divide a pause in two, or look like an open microphone.
        last = self._messages[-1] if self._messages else None
        if last and AudioChunk.is_type(event.type) and (last.sent, last.type) == (sent, event.type):
            self._messages[-1] = replace(
                last,
                until=now,
                count=last.count + 1,
                bytes=last.bytes + size,
                largest_gap=max(last.largest_gap, now - last.until),
            )
        elif len(self._messages) < _MAX_MESSAGES:
            self._messages.append(DeviceMessage(sent, event.type, now, now, bytes=size))
        else:
            self._finish(self, "too_many_messages")

    def end(self, reason: LoanEnd) -> None:
        self._ended = reason
        self._link = self._request = None
        self._changed.set()

    async def _wait_for[T](self, find: Callable[[], T | None]) -> T:
        while True:
            self._check()
            found = find()
            if found is not None:
                return found
            self._changed.clear()
            await self._changed.wait()

    def _check(self) -> None:
        if self._ended is not None:
            raise LoanEndedError(self._ended)
