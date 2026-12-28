"""Device sessions that hand over voice requests, with short time limits."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import pytest
from fixtures.satellite import SimulatedSatellite, device_config, eventually

from hic_svnt_nexus.core.events import EventBus
from hic_svnt_nexus.devices.base import AudioFormat, DeviceState, VoiceRequest
from hic_svnt_nexus.devices.wyoming import voice
from hic_svnt_nexus.devices.wyoming.session import WyomingSession

FORMAT = AudioFormat(rate=8000, width=2, channels=1)
QUIET = 0.05


def pcm(seconds: float) -> bytes:
    return bytes(round(FORMAT.rate * seconds) * 2)


def shorten_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voice, "_QUIET", QUIET)
    monkeypatch.setattr(voice, "_EARLY", 0.1)
    monkeypatch.setattr(voice, "_ACKNOWLEDGEMENT_GRACE", 0.2)
    monkeypatch.setattr(voice, "_SETTLE_TIMEOUT", 1.0)


@asynccontextmanager
async def running_session(session: WyomingSession) -> AsyncGenerator[None]:
    task = asyncio.create_task(session.run())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@asynccontextmanager
async def voice_session(
    satellite: SimulatedSatellite, voice: bool = True
) -> AsyncGenerator[tuple[WyomingSession, "asyncio.Queue[VoiceRequest]"]]:
    """A connected session, and the requests it hands over."""
    requests: asyncio.Queue[VoiceRequest] = asyncio.Queue()
    config = device_config(satellite.port)
    session = WyomingSession(config, EventBus(), requests.put_nowait if voice else None)
    async with running_session(session):
        if satellite.plays:
            await connected(session)
        yield session, requests


async def connected(session: WyomingSession) -> None:
    await eventually(lambda: session.status().state is DeviceState.CONNECTED)


@asynccontextmanager
async def sending_blocked(session: WyomingSession) -> AsyncGenerator[None]:
    """Let everything that Nexus wants to send wait for its turn."""
    link = session._voice
    assert link is not None
    async with link._client._send_lock:
        yield
