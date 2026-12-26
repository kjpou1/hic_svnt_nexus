"""Runtime events and their in-process distribution."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from hic_svnt_nexus.devices.base import AudioFormat, DeviceState


@dataclass(frozen=True, slots=True)
class DeviceEvent:
    """Base for everything that originates from a device."""

    device_id: str


@dataclass(frozen=True, slots=True)
class DeviceStateChanged(DeviceEvent):
    state: DeviceState
    error: str | None = None


@dataclass(frozen=True, slots=True)
class PipelineRequested(DeviceEvent):
    """The device asked for a voice pipeline, e.g. after its wake word.

    This is not evidence of speech: that needs voice activity detection.
    """

    start_stage: str
    wake_word: str | None


@dataclass(frozen=True, slots=True)
class AudioCaptureStarted(DeviceEvent):
    format: AudioFormat


@dataclass(frozen=True, slots=True)
class AudioCaptureEnded(DeviceEvent):
    """Metadata of a finished capture; the audio itself is not retained."""

    chunks: int
    bytes: int
    seconds: float
    reason: str


@dataclass(frozen=True, slots=True)
class DeviceControlEvent(DeviceEvent):
    """Any other protocol event received from the device."""

    type: str


class EventBus:
    """Fan-out to bounded queues; a slow subscriber loses its oldest events."""

    def __init__(self, queue_size: int = 256) -> None:
        self._queue_size = queue_size
        self._queues: set[asyncio.Queue[DeviceEvent]] = set()

    def publish(self, event: DeviceEvent) -> None:
        """Deliver ``event`` to every subscriber without blocking."""
        for queue in self._queues:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(event)

    @contextmanager
    def subscribe(self) -> Iterator[asyncio.Queue[DeviceEvent]]:
        """Receive events published while the context is open."""
        queue: asyncio.Queue[DeviceEvent] = asyncio.Queue(self._queue_size)
        self._queues.add(queue)
        try:
            yield queue
        finally:
            self._queues.discard(queue)
