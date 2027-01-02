"""The live trace, stored turns and device events over HTTP: access, and what answers say."""

from datetime import UTC, datetime, timedelta

from fixtures.satellite import device_config
from httpx import ASGITransport, AsyncClient

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import Settings
from hic_svnt_nexus.core.events import DeviceControlEvent
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.core.workspace import OwnedWorkspace
from hic_svnt_nexus.observability.diagnostics import DiagnosticsPolicy
from hic_svnt_nexus.voice.content import TurnProgress
from hic_svnt_nexus.voice.models import VoiceTurnRecord

URL = "/api/voice/trace"
EVENTS = "/api/devices/test/events"
DIAGNOSTICS = "/api/voice/diagnostics"
TURNS = "/api/voice/turns"
WORDS = "s3cret w0rds"


def client(
    settings: Settings,
    address: str = "127.0.0.1",
    host: str = "localhost",
    workspace: OwnedWorkspace | None = None,
) -> tuple[AsyncClient, NexusRuntime]:
    app = create_app(settings, workspace=workspace)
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
            assert (await session.get(TURNS)).status_code == 403
            assert (await session.get(f"{TURNS}/{'a' * 32}")).status_code == 403
            assert (await session.get(TURNS, params={"run": "a" * 32})).status_code == 403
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


async def test_diagnostics_state_and_clearing(workspace: OwnedWorkspace) -> None:
    session, runtime = client(Settings(), workspace=workspace)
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


async def test_stored_turns_are_for_this_page_only_and_the_list_has_no_text(
    workspace: OwnedWorkspace,
) -> None:
    session, runtime = client(Settings(), workspace=workspace)
    turn_id = "a" * 32
    async with session:
        # Without a thread, nothing can be read, and an empty list would be wrong.
        assert (await session.get(TURNS)).status_code == 503
        assert (await session.get(TURNS, params={"run": "a" * 32})).status_code == 503
        runtime.diagnostics.configure(DiagnosticsPolicy(enabled=True))
        runtime.diagnostics.start()
        stored = runtime.diagnostics.begin(unused)
        assert stored is not None
        stored.note("transcript", WORDS)
        stored.finish(
            VoiceTurnRecord(turn_id, "test", datetime.now(UTC), 1.0, "failed", failure="timeout")
        )
        listed = await session.get(TURNS, params={"outcome": "unanswered", "reason": "timeout"})
        assert listed.headers["cache-control"] == "no-store"
        assert listed.json()["matching"] == 1
        assert WORDS not in listed.text
        shown = await session.get(f"{TURNS}/{turn_id}")
        assert shown.headers["cache-control"] == "no-store"
        assert shown.json()["turn"]["texts"] == {"transcript": WORDS}
        later = {"from": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
        assert (await session.get(TURNS, params=later)).json()["matching"] == 0
        assert (await session.get(TURNS, params={"from": "yesterday"})).status_code == 422
        for run in ("", "a" * 31, "A" * 32, f"{'a' * 32}\n", "../nexus"):
            assert (await session.get(TURNS, params={"run": run})).status_code == 422
        assert (await session.get(f"{TURNS}/{'b' * 32}")).status_code == 404
        assert (await session.get(f"{TURNS}/..%2Fnexus")).status_code in (404, 422)
        foreign = {"Origin": "http://evil.example"}
        for url in (TURNS, f"{TURNS}/{turn_id}"):
            assert (await session.get(url, headers=foreign)).status_code == 403
        linked = await session.get(TURNS, params={"run": "a" * 32}, headers=foreign)
        assert linked.status_code == 403
        await runtime.diagnostics.stop()
