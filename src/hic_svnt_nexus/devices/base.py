"""Protocol-independent device abstractions."""

from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol

from hic_svnt_nexus.core.audio import (
    MAX_REPLY_SECONDS,  # noqa: F401 -- part of these contracts too
    SPEECH_FORMAT,  # noqa: F401 -- part of these contracts too
    AudioFormat,
)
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


class PlaybackOutOfStepError(DeviceProtocolError):
    """An acknowledgement contradicts what was played, so none can be trusted."""


class VoiceRequestClosedError(DeviceError):
    """The voice request has ended, was superseded, or lost its connection."""


class DeviceBusyError(DeviceError):
    """The device is borrowed, or serving a request."""


class DeviceUnavailableError(DeviceError):
    """The device is offline or recovering."""


type LoanEnd = Literal[
    "released",
    "timeout",
    "connection_lost",
    "out_of_step",
    "too_many_messages",
    "device_stopped",
]


class LoanEndedError(DeviceError):
    """The device is no longer borrowed."""

    def __init__(self, reason: LoanEnd) -> None:
        super().__init__(f"the device is no longer borrowed: {reason}")
        self.reason: LoanEnd = reason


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
    borrowed: bool = False


class DeviceSession(Protocol):
    """A long-lived connection to one device."""

    @property
    def device_id(self) -> str: ...

    def status(self) -> DeviceStatus: ...

    async def run(self) -> None:
        """Keep the device connected until cancelled."""
        ...

    def borrow(self, seconds: float) -> "BorrowedDevice":
        """Claim the device at once, or raise ``DeviceBusyError`` or
        ``DeviceUnavailableError``. The caller must release it."""
        ...


class PlaybackResult(StrEnum):
    """What is known about a reply after it was sent completely.

    None of these says that anybody heard it.
    """

    PLAYED = "played"
    """The device acknowledged it, not before its length had passed."""
    CUT = "cut"
    """The device acknowledged it early: somebody interrupted it."""
    UNCONFIRMED = "unconfirmed"
    """There was no acknowledgement that could be trusted."""


class VoiceRequest(Protocol):
    """One request to speak with Nexus, such as after a wake word.

    It belongs to one connection. As soon as that ends, a newer request arrives or this
    one has been answered, it is closed: every method but ``wait_closed`` then raises
    ``VoiceRequestClosedError`` and sends nothing. So a late operation cannot reach a
    later request.
    """

    @property
    def device_id(self) -> str: ...

    @property
    def wake_word(self) -> str | None: ...

    def audio(self) -> AsyncGenerator[bytes]:
        """Yield what the microphone hears, in ``SPEECH_FORMAT``, until listening stops.

        For one consumer. The pieces have any size.
        """
        ...

    async def stop_listening(self) -> None:
        """Close the microphone; the device then waits for the reply."""
        ...

    async def play_notice(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
        """Play something short while the reply is not ready, and wait until it has ended.

        At most once, and not at the same time as the reply. The request stays open only if
        it was played completely: whoever interrupts it does not want the reply either.
        """
        ...

    async def play(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
        """Send the reply, wait until the device has played it, and close the request.

        If this is cancelled while sending, the device still learns that the audio ended.
        """
        ...

    async def end_quietly(self) -> None:
        """Close the request without a reply, as if nothing had been said."""
        ...

    async def fail(self) -> None:
        """Close the request, and let the device signal an error."""
        ...

    async def wait_closed(self) -> None:
        """Wait until the request is closed for whatever reason."""
        ...


type VoiceRequestHandler = Callable[[VoiceRequest], None]
"""Receives each new request. It is called by the reader, so it must return at once."""


@dataclass(frozen=True, slots=True)
class DeviceMessage:
    """A message on the connection, or consecutive pieces of audio.

    Pieces without any audio are not recorded.
    """

    sent: bool
    """Whether Nexus sent it."""
    type: str
    at: float
    """When it was sent or received, on the clock of ``time.monotonic``."""
    until: float
    """The same for the last piece of audio."""
    count: int = 1
    bytes: int = 0
    largest_gap: float = 0.0
    """The longest time between two of the pieces of audio."""


class BorrowedDevice(Protocol):
    """One device, exclusively, for a limited time.

    The session keeps the connection, and holds the deadline. When the loan ends, for
    whatever reason, the session recovers the device on its own, and every method but
    ``messages`` and ``release`` raises ``LoanEndedError``. Its voice requests end with
    it. Nothing is sent afterwards, not even by an operation that had already begun and
    was waiting for its turn. For one task at a time.
    """

    @property
    def device_id(self) -> str: ...

    @property
    def software_version(self) -> str | None:
        """What the device reported about itself."""
        ...

    @property
    def ended(self) -> LoanEnd | None:
        """Why the loan has ended, or ``None``."""
        ...

    async def ready(self) -> None:
        """Wait until the renewed connection can be used."""
        ...

    async def next_request(self) -> VoiceRequest:
        """Wait for the next voice request."""
        ...

    async def play(self, pcm: bytes, audio_format: AudioFormat) -> PlaybackResult:
        """Play a sound that nobody requested.

        Raises ``DeviceBusyError`` while a voice request is open.
        """
        ...

    async def reconnect(self) -> None:
        """Drop the connection, and wait until a new one is ready."""
        ...

    def messages(self) -> list[DeviceMessage]:
        """Return the messages since the last call."""
        ...

    def release(self) -> None:
        """End the loan, without waiting for the recovery. Has no effect twice."""
        ...
