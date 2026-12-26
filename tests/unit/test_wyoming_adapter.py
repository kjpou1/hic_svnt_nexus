import pytest
from fixtures.satellite import SATELLITE_VERSION, satellite_info
from wyoming.event import Event
from wyoming.info import Info

from hic_svnt_nexus.devices.base import DeviceProtocolError
from hic_svnt_nexus.devices.wyoming import adapter


def test_extracts_reported_capabilities() -> None:
    capabilities = adapter.parse_capabilities(satellite_info())
    assert capabilities.version == SATELLITE_VERSION
    assert capabilities.wake_words == ("alexa",)
    assert capabilities.has_vad is False
    assert capabilities.supports_trigger is True


def test_unreported_capabilities_stay_unknown() -> None:
    satellite = {"name": "minimal", "attribution": {"name": "", "url": ""}, "installed": True}
    capabilities = adapter.parse_capabilities(Event("info", {"satellite": satellite}))
    assert capabilities.version is None
    assert capabilities.wake_words is None
    assert capabilities.has_vad is None


@pytest.mark.parametrize(
    "event", [Info().event(), Event("info", {"satellite": {}}), Event("info", {"satellite": 1})]
)
def test_rejects_unusable_info(event: Event) -> None:
    with pytest.raises(DeviceProtocolError):
        adapter.parse_capabilities(event)


def test_rejects_malformed_stream_events() -> None:
    with pytest.raises(DeviceProtocolError):
        adapter.parse_pipeline_request(Event("run-pipeline", {"start_stage": "nonsense"}))
    with pytest.raises(DeviceProtocolError):
        adapter.parse_audio_chunk(Event("audio-chunk", {"rate": 0, "width": 2, "channels": 1}))
