"""The Lab over HTTP: admission, access, and release however a request ends."""

import asyncio
import json
import logging
import socket
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import device_lab
import pytest
from fixtures.detector import LoudnessDetector
from fixtures.satellite import SimulatedSatellite, device_config, eventually, running_satellite
from fixtures.server import serving
from fixtures.speech_lab import ScriptedSpeech
from fixtures.voice import shorten_limits
from httpx import ASGITransport, AsyncClient, Response

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.backend.routes import lab as route
from hic_svnt_nexus.core import supervisor
from hic_svnt_nexus.core.config import BackendConfig, Settings
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.devices.base import BorrowedDevice, DeviceState, DeviceStatus
from hic_svnt_nexus.devices.wyoming.client import WyomingClient
from hic_svnt_nexus.devices.wyoming.voice import VoiceLink
from hic_svnt_nexus.lab import device as lab
from hic_svnt_nexus.lab.events import ExperimentEvent, Measurement

PLAYBACK = "/api/lab/devices/test/playback"
CONNECTION = "/api/lab/devices/test/connection"
CAPTURE = "/api/lab/devices/test/capture"
SHORT = {"seconds": 0.4}


@pytest.fixture(autouse=True)
def short_times(monkeypatch: pytest.MonkeyPatch) -> None:
    shorten_limits(monkeypatch)
    monkeypatch.setattr(lab, "_CONFIRMATION_SECONDS", 0.1)


@dataclass
class Nexus:
    client: AsyncClient
    runtime: NexusRuntime
    satellite: SimulatedSatellite

    @property
    def status(self) -> DeviceStatus:
        [status] = self.runtime.devices.statuses()
        return status

    @property
    def available(self) -> bool:
        return self.status.state is DeviceState.CONNECTED and not self.status.borrowed

    async def is_available_again(self) -> None:
        """The device recovers, and normal use sees requests as before."""
        await eventually(lambda: self.available)
        assert "Loan" not in "".join(str(task.get_coro()) for task in asyncio.all_tasks())
        response = await self.client.post(PLAYBACK, json=SHORT)
        assert events_of(response)[-1]["outcome"] == "passed"

    def connect(self, path: str) -> socket.socket:
        """Start an experiment over a plain socket, which reads only when told to."""
        connection = socket.socket()
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        connection.connect(("127.0.0.1", self.client.base_url.port))
        connection.setblocking(False)
        connection.sendall(
            b"POST %s HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
            b"Content-Length: 2\r\n\r\n{}" % path.encode()
        )
        return connection


@asynccontextmanager
async def running_nexus(*, send_timeout: float = 10) -> AsyncGenerator[Nexus]:
    async with running_satellite() as satellite:
        satellite.plays = True
        app = create_app(
            Settings(
                backend=BackendConfig(send_timeout=send_timeout, frontend_dir=Path("none")),
                devices=(device_config(satellite.port),),
            )
        )
        async with (
            serving(app) as url,
            AsyncClient(base_url=url, trust_env=False, timeout=15) as client,
        ):
            nexus = Nexus(client, app.state.runtime, satellite)
            await eventually(lambda: nexus.available)
            yield nexus


def events_of(response: Response) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines()]


async def flood(device: BorrowedDevice) -> AsyncGenerator[ExperimentEvent]:
    """More events than any connection can hold."""
    await device.ready()
    while True:
        yield Measurement("x" * 50_000, 0, "")
        await asyncio.sleep(0)


# Admission


async def test_experiment_is_streamed_and_the_device_recovers() -> None:
    async with running_nexus() as nexus:
        response = await nexus.client.post(PLAYBACK, json=SHORT)
        assert response.headers["content-type"] == "application/x-ndjson"
        assert response.headers["cache-control"] == "no-store"
        events = events_of(response)
        assert events[0]["type"] == "experiment_started"
        assert events[0]["settings"] == {"seconds": 0.4, "sound": "tone"}
        assert (events[-1]["type"], events[-1]["outcome"]) == ("experiment_finished", "passed")
        await nexus.is_available_again()


async def test_events_arrive_while_the_experiment_runs() -> None:
    async with (
        running_nexus() as nexus,
        nexus.client.stream("POST", CAPTURE, json={}) as response,
    ):
        lines = response.aiter_lines()
        started, action = [json.loads(await anext(lines)) for _ in range(2)]
        assert started["experiment"] == "capture"
        assert action["action"] == "say_wake_word"
        assert nexus.status.borrowed


async def test_borrowed_is_reported_exactly_while_the_device_is_borrowed() -> None:
    async def reported() -> bool:
        [device] = (await nexus.client.get("/api/devices")).json()
        assert (await nexus.client.get("/api/devices/test")).json()["borrowed"] == (
            device["borrowed"]
        )
        return device["borrowed"]

    async with running_nexus() as nexus:
        assert not await reported()
        async with nexus.client.stream("POST", CAPTURE, json={}):
            assert await reported()
        await eventually(lambda: not nexus.status.borrowed)
        assert not await reported()


async def test_busy_and_recovering_devices_are_refused() -> None:
    async with running_nexus() as nexus:
        async with nexus.client.stream("POST", CAPTURE, json={}) as first:
            assert first.status_code == 200
            second = await nexus.client.post(CONNECTION, json={})
            assert (second.status_code, second.json()) == (409, {"detail": "device_busy"})
            assert nexus.status.borrowed  # Not disturbed by the refusal.
        nexus.satellite.answer_describe = False
        await eventually(lambda: not nexus.status.borrowed)
        # Released, but not recovered.
        refused = await nexus.client.post(CONNECTION, json={})
        assert (refused.status_code, refused.json()) == (409, {"detail": "device_unavailable"})
        nexus.satellite.answer_describe = True
        await nexus.is_available_again()


@pytest.mark.parametrize(
    ("path", "content", "content_type", "status"),
    [
        ("/api/lab/devices/other/playback", "{}", "application/json", 404),
        ("/api/lab/devices/test/unknown", "{}", "application/json", 404),
        (PLAYBACK, "{}", None, 415),
        (PLAYBACK, "{}", "text/plain", 415),
        (PLAYBACK, "{}", "application/vnd.x+json", 415),
        (PLAYBACK, "", "application/json", 422),
        (PLAYBACK, "{", "application/json", 422),
        (PLAYBACK, "[]", "application/json", 422),
        (PLAYBACK, '{"seconds": 0.1}', "application/json", 422),
        (PLAYBACK, '{"seconds": 61}', "application/json", 422),
        (PLAYBACK, '{"seconds": NaN}', "application/json", 422),
        (PLAYBACK, '{"seconds": "3"}', "application/json", 422),
        (PLAYBACK, '{"sound": "voice"}', "application/json", 422),
        (PLAYBACK, '{"volume": 3}', "application/json", 422),
        (CONNECTION, '{"seconds": 3}', "application/json", 422),
        (PLAYBACK, " " * 2000, "application/json", 413),
    ],
)
async def test_invalid_requests_do_not_touch_the_device(
    path: str, content: str, content_type: str | None, status: int
) -> None:
    headers = {"Content-Type": content_type} if content_type else {}
    async with running_nexus() as nexus:
        response = await nexus.client.post(path, content=content, headers=headers)
        assert response.status_code == status
        assert nexus.satellite.connections == 1
        assert nexus.available


async def test_content_type_may_have_parameters() -> None:
    async with running_nexus() as nexus:
        headers = {"Content-Type": "Application/JSON; charset=utf-8"}
        response = await nexus.client.post(PLAYBACK, content='{"seconds": 1}', headers=headers)
        assert events_of(response)[0]["settings"]["seconds"] == 1


# Access


@pytest.mark.parametrize(
    ("headers", "allowed"),
    [
        ({}, True),
        ({"Origin": "http://127.0.0.1:8000", "Sec-Fetch-Site": "same-origin"}, True),
        ({"Host": "localhost:9000", "Origin": "http://localhost:9000"}, True),  # A tunnel.
        ({"Origin": "http://127.0.0.1:3000"}, False),
        ({"Origin": "https://127.0.0.1:8000"}, False),
        ({"Origin": "https://example.org"}, False),
        ({"Origin": "null"}, False),
        ({"Sec-Fetch-Site": "cross-site"}, False),
        ({"Host": "example.org", "Origin": "http://example.org"}, False),
    ],
)
async def test_other_websites_are_refused(headers: dict[str, str], allowed: bool) -> None:
    await expect_access(headers, "127.0.0.1", allowed)


@pytest.mark.parametrize("client", ["192.168.1.20", "10.0.0.5"])
async def test_other_computers_are_refused(client: str) -> None:
    await expect_access({}, client, False)


async def expect_access(headers: dict[str, str], client: str, allowed: bool) -> None:
    app = create_app(Settings(backend=BackendConfig(frontend_dir=Path("none"))))
    transport = ASGITransport(app, client=(client, 1234))
    async with AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as http:
        # Access is decided first, so an unknown device shows that it was granted.
        response = await http.post(PLAYBACK, json={}, headers=headers)
    assert response.status_code == (404 if allowed else 403)
    assert "access-control-allow-origin" not in response.headers


async def test_permission_for_other_websites_is_never_given() -> None:
    async with running_nexus() as nexus:
        response = await nexus.client.options(
            PLAYBACK,
            headers={"Origin": "http://example.org", "Access-Control-Request-Method": "POST"},
        )
        assert response.status_code == 405
        assert "access-control-allow-origin" not in response.headers


# Release


async def test_closed_connection_ends_the_experiment(caplog: pytest.LogCaptureFixture) -> None:
    """While it waits for a person, and nothing is sent that could fail."""
    caplog.set_level(logging.INFO)
    async with running_nexus() as nexus:
        async with nexus.client.stream("POST", CAPTURE, json={}) as response:
            lines = response.aiter_lines()
            await anext(lines)
            await anext(lines)
        await eventually(lambda: not nexus.status.borrowed)
        assert "Experiment capture with test: cancelled" in caplog.text
        await nexus.is_available_again()


async def test_closed_connection_during_a_sound() -> None:
    async with running_nexus() as nexus:
        async with nexus.client.stream("POST", PLAYBACK, json={"seconds": 0.8}) as response:
            lines = response.aiter_lines()  # Dropping it would close the connection.
            await anext(lines)
            await eventually(lambda: nexus.satellite.speaking)
        await eventually(lambda: not nexus.status.borrowed)
        await nexus.is_available_again()


async def test_cancellation_between_the_claim_and_the_first_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claimed = asyncio.Event()
    reached: list[str] = []

    class Held(route.LimitedStreamingResponse):
        async def stream_response(self, send: Any) -> None:
            claimed.set()
            await asyncio.Event().wait()

    async def never_begun(device: BorrowedDevice) -> AsyncGenerator[ExperimentEvent]:
        reached.append(device.device_id)
        yield Measurement("x", 0, "")

    monkeypatch.setitem(route._EXPERIMENTS, "connection", never_begun)
    async with running_nexus() as nexus:
        with monkeypatch.context() as patch:
            patch.setattr(route, "LimitedStreamingResponse", Held)
            connection = nexus.connect(CONNECTION)
            await asyncio.wait_for(claimed.wait(), 3)
            assert nexus.status.borrowed
            connection.close()
            await eventually(lambda: not nexus.status.borrowed)
        assert reached == []
        await nexus.is_available_again()


async def test_client_that_stops_reading_loses_the_device(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(route._EXPERIMENTS, "connection", flood)
    async with running_nexus(send_timeout=0.4) as nexus:
        connection = nexus.connect(CONNECTION)
        await eventually(lambda: nexus.status.borrowed)
        await eventually(lambda: not nexus.status.borrowed)
        assert "accepted no data for 0.4 s" in caplog.text
        await nexus.is_available_again()
        connection.close()


async def test_deadline_holds_for_a_client_that_reads_slowly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It never exceeds ``send_timeout``, and so only the session can end the loan."""
    monkeypatch.setitem(route._EXPERIMENTS, "connection", flood)
    monkeypatch.setattr(lab, "MAX_LOAN_SECONDS", 1.0)
    async with running_nexus(send_timeout=5) as nexus:
        loop = asyncio.get_running_loop()
        connection = nexus.connect(CONNECTION)
        reading = True

        async def read_slowly() -> None:
            while reading:
                assert await loop.sock_recv(connection, 30_000)
                await asyncio.sleep(0.05)

        async with asyncio.TaskGroup() as group:
            group.create_task(read_slowly())
            await eventually(lambda: nexus.status.borrowed)
            began = time.monotonic()
            await eventually(lambda: not nexus.status.borrowed)
            assert time.monotonic() - began < 1.5
            # Available to others, while the response is still open.
            await nexus.is_available_again()
            assert any("RequestResponse" in str(task.get_coro()) for task in asyncio.all_tasks())
            reading = False
        connection.close()


async def test_connection_to_the_device_is_lost() -> None:
    async with running_nexus() as nexus:
        async with nexus.client.stream("POST", CAPTURE, json={}) as response:
            lines = response.aiter_lines()
            await anext(lines)
            await anext(lines)
            nexus.satellite.drop()
            events = [json.loads(line) async for line in lines]
        assert (events[-1]["outcome"], events[-1]["error"]) == ("error", "connection_lost")
        await nexus.is_available_again()


@pytest.mark.parametrize("cleanup", ["of the tasks", "of the connection"])
async def test_device_is_refused_while_a_failed_connection_is_cleaned_up(
    cleanup: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nobody has borrowed it, so there is no loan whose end would make it unavailable."""
    reached, permission = asyncio.Event(), asyncio.Event()

    async def hold() -> None:
        reached.set()
        await permission.wait()

    if cleanup == "of the tasks":
        watch = VoiceLink.watch

        async def held_watch(link: VoiceLink) -> None:
            try:
                await watch(link)
            finally:
                await hold()

        monkeypatch.setattr(VoiceLink, "watch", held_watch)
    else:
        close = WyomingClient.close

        async def held_close(client: WyomingClient) -> None:
            await hold()
            await close(client)

        monkeypatch.setattr(WyomingClient, "close", held_close)

    async with running_nexus() as nexus:
        nexus.satellite.drop()
        await asyncio.wait_for(reached.wait(), 3)
        try:
            response = await nexus.client.post(PLAYBACK, json=SHORT)
            assert (response.status_code, response.json()) == (
                409,
                {"detail": "device_unavailable"},
            )
            [device] = (await nexus.client.get("/api/devices")).json()
            assert device["state"] == "reconnecting"
            assert device["last_error"]
        finally:
            permission.set()
        await nexus.is_available_again()


async def test_shutdown_during_an_experiment(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    async with running_nexus() as nexus:
        connection = nexus.connect(CAPTURE)
        await eventually(lambda: "Experiment capture" in caplog.text)
        satellite = nexus.satellite
    connection.close()
    assert satellite.open_connections == 0
    messages = [record.getMessage() for record in caplog.records]
    ended = messages.index("Experiment capture with test: cancelled")
    assert ended < messages.index("Runtime stopped")


async def test_shutdown_names_a_task_that_ignores_its_cancellation(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(supervisor, "_STOP_TIMEOUT", 0.2)
    released = asyncio.Event()

    starts = 0

    async def stubborn() -> None:
        nonlocal starts
        starts += 1
        while not released.is_set():
            with suppress(asyncio.CancelledError):
                await released.wait()

    async with running_nexus() as nexus:
        nexus.runtime._supervisor.start("stubborn", stubborn)
        connection = nexus.connect(CAPTURE)
        await eventually(lambda: "Experiment capture" in caplog.text)
        satellite = nexus.satellite
    connection.close()
    assert satellite.open_connections == 0  # Everything else was cleaned up.
    assert "Task stubborn ignored its cancellation" in caplog.text
    assert "shutdown of the runtime is incomplete" in caplog.text
    assert "Runtime stopped" not in caplog.text
    [task] = nexus.runtime._supervisor._tasks.values()
    released.set()  # It may end now, and must not begin again.
    done, _ = await asyncio.wait([task], timeout=1)
    assert done
    assert starts == 1


async def test_script_and_route_yield_the_same_events(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def shape(lines: str) -> list[object]:
        names = ("type", "experiment", "settings", "name", "message", "action", "outcome", "error")
        events = [json.loads(line) for line in lines.splitlines()]
        return [
            [event.get(name) for name in names]
            for event in events
            if event.get("message") not in ("ping", "pong")
        ]

    async with running_nexus() as nexus:
        streamed = (await nexus.client.post(PLAYBACK, json=SHORT)).text
        config = nexus.status.config
    async with running_satellite() as satellite:
        satellite.plays = True
        config = config.model_copy(update={"port": satellite.port})
        assert await device_lab.run(config, lambda device: lab.playback(device, 0.4))
    assert shape(capsys.readouterr().out) == shape(streamed)


async def test_experiments_are_no_requests() -> None:
    async with running_nexus() as nexus:
        records: list[object] = []
        nexus.runtime.text_engine._observer = records.append
        events_of(await nexus.client.post(PLAYBACK, json=SHORT))
        assert records == []


# The privacy gate


async def test_microphone_reaches_no_service_unless_voice_is_enabled() -> None:
    async with running_nexus() as nexus:
        runtime, speech = nexus.runtime, ScriptedSpeech()
        paths = [f"/api/lab/devices/test/{name}" for name in ("listening", "live-recognition")]

        async def refusals() -> list[object]:
            responses = [await nexus.client.post(path, json={}) for path in paths]
            return [
                r.json()["detail"] if r.status_code == 409 else r.status_code for r in responses
            ]

        assert await refusals() == ["detector_not_configured", "voice_not_enabled"]
        runtime.speech_to_text = speech
        runtime.tuning = replace(runtime.tuning, create_detector=LoudnessDetector)
        assert (await nexus.client.post(paths[1], json={})).json() == {
            "detail": "voice_not_enabled"
        }
        assert not nexus.status.borrowed
        assert speech.recordings == []

        voice = runtime.settings.voice.model_copy(update={"enabled": True})
        runtime.settings = runtime.settings.model_copy(update={"voice": voice})
        async with nexus.client.stream("POST", paths[1], json={}) as response:
            assert response.status_code == 200


async def test_listening_over_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab, "_PERSON_TIMEOUT", 0.2)
    async with running_nexus() as nexus:
        runtime = nexus.runtime
        runtime.tuning = replace(runtime.tuning, create_detector=LoudnessDetector, revision=7)
        events = events_of(await nexus.client.post("/api/lab/devices/test/listening", json={}))
        assert events[0]["experiment"] == "listening"
        # So that the result can be repeated.
        assert events[0]["settings"] == {
            "revision": 7,
            "languages": ["en", "it", "es"],
            "min_language_probability": 0.85,
            "end_silence": 0.8,
            "lead_in": 1.8,
            "lead_in_pause": 2.0,
        }
        assert events[-1]["error"] == "no_wake_word"
