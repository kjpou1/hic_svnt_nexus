from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fixtures.satellite import SATELLITE_VERSION, device_config, eventually, running_satellite
from httpx import ASGITransport, AsyncClient

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import BackendConfig, DeviceConfig, Settings
from hic_svnt_nexus.devices.base import DeviceState

FRONTEND = Path(__file__).parents[2] / "frontend"


@asynccontextmanager
async def running_api(*devices: DeviceConfig) -> AsyncGenerator[AsyncClient]:
    app = create_app(Settings(devices=devices, backend=BackendConfig(frontend_dir=FRONTEND)))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app), base_url="http://nexus") as client,
    ):
        await eventually(
            lambda: all(
                status.state is not DeviceState.CONNECTING
                for status in app.state.runtime.devices.statuses()
            )
        )
        yield client


async def test_reports_connected_device_without_extra_connections() -> None:
    async with (
        running_satellite() as satellite,
        running_api(device_config(satellite.port)) as client,
    ):
        for _ in range(5):
            await client.get("/api/devices")
        [device] = (await client.get("/api/devices")).json()
        assert satellite.connections == 1
        single = (await client.get("/api/devices/test")).json()

    assert single["id"] == device["id"] == "test"
    assert device["name"] == "Test"
    assert (device["host"], device["port"]) == ("127.0.0.1", satellite.port)
    assert device["protocol"] == "wyoming"
    assert device["state"] == "connected"
    assert device["capabilities"]["version"] == SATELLITE_VERSION
    assert device["capabilities"]["wake_words"] == ["alexa"]
    assert device["capabilities"]["has_vad"] is False
    assert device["last_communication"] is not None
    assert device["last_error"] is None
    assert device["audio"]["pipeline_requests"] == 0


async def test_backend_is_healthy_while_device_is_offline() -> None:
    async with running_satellite() as gone:
        pass
    async with running_api(device_config(gone.port)) as client:
        response = await client.get("/api/health")
        device = (await client.get("/api/devices/test")).json()
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["devices"] == {"configured": 1, "connected": 0}
    assert device["state"] == "reconnecting"
    assert device["capabilities"] is None
    assert "cannot connect" in device["last_error"]


async def test_unknown_device_is_not_found() -> None:
    async with running_api() as client:
        assert (await client.get("/api/devices")).json() == []
        assert (await client.get("/api/devices/absent")).status_code == 404


async def test_serves_frontend() -> None:
    async with running_api() as client:
        page = await client.get("/")
        assert "Same body. New brain. My rules." in page.text
        for asset in (
            "/css/main.css",
            "/js/shared/api.js",
            "/js/app.js",
            "/js/activity/activity.js",
            "/js/overview/devices.js",
            "/js/chat/chat.js",
            "/js/chat/conversation.js",
            "/js/chat/events.js",
        ):
            assert (await client.get(asset)).status_code == 200


async def test_browsers_ask_whether_the_page_has_changed() -> None:
    """Otherwise, they may mix scripts of two versions after an update."""
    async with running_api() as client:
        for path in ("/", "/js/settings/labels.js", "/css/main.css"):
            first = await client.get(path)
            assert (first.status_code, first.headers["cache-control"]) == (200, "no-cache")
            again = await client.get(path, headers={"If-None-Match": first.headers["etag"]})
            assert (again.status_code, again.headers["cache-control"]) == (304, "no-cache")
