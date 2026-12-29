"""Translation between Wyoming messages and generic device types."""

from wyoming.asr import Transcript
from wyoming.audio import AudioChunk
from wyoming.error import Error
from wyoming.event import Event
from wyoming.info import Info
from wyoming.pipeline import RunPipeline

from hic_svnt_nexus.devices.base import AudioFormat, DeviceCapabilities, DeviceProtocolError

_MALFORMED = (KeyError, TypeError, ValueError, AttributeError)


def parse_capabilities(event: Event) -> DeviceCapabilities:
    """Extract what a satellite reported in its ``info`` event."""
    try:
        satellite = Info.from_event(event).satellite
    except _MALFORMED as err:
        raise DeviceProtocolError(f"malformed info event: {err!r}") from err
    if satellite is None:
        raise DeviceProtocolError("peer is a Wyoming service but not a satellite")
    wake_words = satellite.active_wake_words
    return DeviceCapabilities(
        name=satellite.name,
        description=satellite.description,
        version=satellite.version,
        wake_words=None if wake_words is None else tuple(wake_words),
        max_active_wake_words=satellite.max_active_wake_words,
        has_vad=satellite.has_vad,
        supports_trigger=satellite.supports_trigger,
    )


def parse_pipeline_request(event: Event) -> RunPipeline:
    """Decode a ``run-pipeline`` event."""
    try:
        return RunPipeline.from_event(event)
    except _MALFORMED as err:
        raise DeviceProtocolError(f"malformed run-pipeline event: {err!r}") from err


def parse_audio_chunk(event: Event) -> tuple[AudioFormat, bytes]:
    """Decode an ``audio-chunk`` event."""
    try:
        chunk = AudioChunk.from_event(event)
        if min(chunk.rate, chunk.width, chunk.channels) <= 0:
            raise ValueError("audio format values must be positive")
    except _MALFORMED as err:
        raise DeviceProtocolError(f"malformed audio-chunk event: {err!r}") from err
    return AudioFormat(chunk.rate, chunk.width, chunk.channels), chunk.audio


def end_of_request() -> Event:
    """Build the reply that ends a pipeline request without a result.

    Satellites stop streaming on it. Echo Dot Assist treats this code as
    "nothing was said" and ends quietly instead of signalling an error.
    """
    return Error(text="No speech pipeline configured", code="stt-no-text-recognized").event()


def nothing_said() -> Event:
    """Build the reply that ends a voice request quietly."""
    return Error(text="Nothing was said", code="stt-no-text-recognized").event()


def request_failed() -> Event:
    """Build the reply that lets the device signal an error."""
    return Error(text="The request failed", code="request-failed").event()


def listening_ended() -> Event:
    """Build the message that closes the microphone.

    It is meant for the transcript. That stays empty, because the device does not need
    the words, and may log them.
    """
    return Transcript(text="").event()
