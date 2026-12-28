"""The live voice trace and device events over HTTP: access, and what an answer says."""

from fixtures.satellite import device_config
from httpx import ASGITransport, AsyncClient

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import Settings
from hic_svnt_nexus.core.events import DeviceControlEvent
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.observability.diagnostics import DiagnosticsPolicy
from hic_svnt_nexus.voice.content import TurnProgress

URL = "/api/voice/trace"
EVENTS = "/api/devices/test/events"
DIAGNOSTICS = "/api/voice/diagnostics"


def client(
    settings: Settings, address: str = "127.0.0.1", host: str = "localhost"
) -> tuple[AsyncClient, NexusRuntime]:
    app = create_app(settings)
    transport = ASGITransport(app, client=(address, 1234))
    return AsyncClient(transport=transport, base_url=f"http://{host}:8000"), app.state.runtime


def unused() -> TurnProgress:
    raise AssertionError("only asked when shown")


async def test_trace_needs_voice() -> None:
    session, _ = client(Settings())
    async with session:
        state = (await session.get(URL)).json()
        assert (state["available"], state["active"], state["turns"]) == (False, False, [])
        assert (await session.post(f"{URL}/start")).status_code == 409


async def test_start_and_stop() -> None:
    session, runtime = client(Settings())
    # What it takes to enable voice is tested elsewhere.
    voice = runtime.settings.voice.model_copy(update={"enabled": True})
    runtime.settings = runtime.settings.model_copy(update={"voice": voice})
    async with session:
        response = await session.post(f"{URL}/start")
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["active"] is True
        assert response.json()["expires_at"] is not None
        turn = runtime.voice_trace.begin(unused)
        assert turn is not None
        turn.note("transcript", "s3cret w0rds")
        stopped = await session.post(f"{URL}/stop")
        assert stopped.json()["turns"] == []
        assert turn._texts == {}
        assert "s3cret" not in (await session.get(URL)).text


async def test_only_this_computer_and_this_page() -> None:
    settings = Settings(devices=(device_config(1),))
    for address, host in (("192.168.1.9", "localhost"), ("127.0.0.1", "evil.example")):
        session, _ = client(settings, address, host)
        async with session:
            assert (await session.get(URL)).status_code == 403
            assert (await session.post(f"{URL}/start")).status_code == 403
            assert (await session.get(EVENTS)).status_code == 403
            assert (await session.get(DIAGNOSTICS)).status_code == 403
            assert (await session.post(f"{DIAGNOSTICS}/clear")).status_code == 403
    session, _ = client(settings)
    async with session:
        foreign = {"Origin": "http://evil.example"}
        assert (await session.get(URL, headers=foreign)).status_code == 403
        assert (await session.post(f"{URL}/stop", headers=foreign)).status_code == 403
        cleared = await session.post(f"{DIAGNOSTICS}/clear", headers=foreign)
        assert cleared.status_code == 403


async def test_device_events() -> None:
    session, runtime = client(Settings(devices=(device_config(1),)))
    async with session:
        for number in range(250):
            runtime.device_history.add(DeviceControlEvent("test", f"event-{number}"))
        response = await session.get(EVENTS)
        assert response.headers["cache-control"] == "no-store"
        events = response.json()
        assert len(events) == 200
        assert events[0]["type"] == "DeviceControlEvent"
        assert events[0]["details"] == {"type": "event-249"}
        assert (await session.get("/api/devices/other/events")).status_code == 404


async def test_diagnostics_state_and_clearing() -> None:
    session, runtime = client(Settings())
    async with session:
        response = await session.get(DIAGNOSTICS)
        assert response.headers["cache-control"] == "no-store"
        assert (response.json()["enabled"], response.json()["used_bytes"]) == (False, 0)
        # Without a thread, nothing can be deleted, and nothing else is claimed.
        failed = await session.post(f"{DIAGNOSTICS}/clear")
        assert failed.status_code == 503
        assert "not cleared" in failed.json()["detail"]

        runtime.diagnostics.configure(DiagnosticsPolicy(enabled=True))
        runtime.diagnostics.start()
        runtime.voice_trace.start()
        await runtime.diagnostics.settle()
        assert (await session.get(DIAGNOSTICS)).json()["used_bytes"] > 0
        assert (await session.post(f"{URL}/stop")).status_code == 200
        # Stopping the trace deletes nothing from the disk.
        assert (await session.get(DIAGNOSTICS)).json()["used_bytes"] > 0
        cleared = (await session.post(f"{DIAGNOSTICS}/clear")).json()
        assert (cleared["enabled"], cleared["used_bytes"]) == (True, 0)
        await runtime.diagnostics.stop()
