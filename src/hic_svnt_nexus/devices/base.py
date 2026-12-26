"""Protocol-independent device abstractions."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from hic_svnt_nexus.core.config import DeviceConfig


class DeviceState(StrEnum):
    """Connection state of a device session."""

    DISCONNECTED = "disconnected"
    """The session is not running."""
    CONNECTING = "connecting"
    """First connection attempt since the session started."""
    CONNECTED = "connected"
    """The device identified itself and the link is live."""
    RECONNECTING = "reconnecting"
    """The device is unreachable or the link was lost; retrying."""
    ERROR = "error"
    """The host was reached but did not behave as expected; retrying."""


class DeviceError(Exception):
    """Base class for expected device failures."""


class DeviceConnectionError(DeviceError):
    """The device could not be reached or the link was lost."""


class DeviceProtocolError(DeviceError):
    """The peer accepted a connection but violated the expected protocol."""


@dataclass(frozen=True, slots=True)
class AudioFormat:
    """PCM audio format."""

    rate: int
    width: int
    channels: int


@dataclass(frozen=True, slots=True)
class DeviceCapabilities:
    """What a device reported about itself; ``None`` means not reported."""

    name: str
    description: str | None
    version: str | None
    wake_words: tuple[str, ...] | None
    max_active_wake_words: int | None
    has_vad: bool | None
    supports_trigger: bool | None


@dataclass(frozen=True, slots=True)
class AudioStatus:
    """Audio capture observations, independent of connectivity."""

    capturing: bool = False
    pipeline_requests: int = 0
    last_pipeline_request: datetime | None = None
    captures_with_audio: int = 0
    last_format: AudioFormat | None = None
    last_capture_seconds: float | None = None


@dataclass(frozen=True, slots=True)
class DeviceStatus:
    """Point-in-time snapshot of a device session."""

    config: DeviceConfig
    state: DeviceState
    capabilities: DeviceCapabilities | None
    last_communication: datetime | None
    last_error: str | None
    last_error_at: datetime | None
    audio: AudioStatus


class DeviceSession(Protocol):
    """A long-lived connection to one device."""

    @property
    def device_id(self) -> str: ...

    def status(self) -> DeviceStatus: ...

    async def run(self) -> None:
        """Keep the device connected until cancelled."""
        ...
