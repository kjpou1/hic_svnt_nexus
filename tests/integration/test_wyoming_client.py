import asyncio

import pytest
from fixtures.satellite import eventually, running_satellite
from wyoming.event import Event
from wyoming.info import Describe
from wyoming.ping import Ping

from hic_svnt_nexus.devices.base import DeviceConnectionError
from hic_svnt_nexus.devices.wyoming.client import WyomingClient


async def test_exchanges_events_and_disconnects() -> None:
    async with running_satellite() as satellite:
        client = WyomingClient("127.0.0.1", satellite.port, timeout=1)
        await client.connect()
        await client.send(Describe().event())
        assert (await client.read()).type == "info"
        await client.send(Ping().event())
        assert (await client.read()).type == "pong"
        await client.close()
        await eventually(lambda: satellite.open_connections == 0)
        await client.close()


async def test_concurrent_sends_do_not_interleave() -> None:
    async with running_satellite() as satellite:
        client = WyomingClient("127.0.0.1", satellite.port, timeout=2)
        await client.connect()
        events = [Event("test", {"n": n}, bytes([n]) * 100_000) for n in range(20)]
        await asyncio.gather(*(client.send(event) for event in events))
        await eventually(lambda: len(satellite.received) == len(events))
        assert sorted(satellite.received, key=lambda event: event.data["n"]) == events
        await client.close()


async def test_connection_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    async def never_connect(**_: object) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(asyncio, "open_connection", never_connect)
    client = WyomingClient("unresponsive", 1, timeout=0.05)
    with pytest.raises(DeviceConnectionError, match="timed out connecting to unresponsive:1"):
        await client.connect()
    await client.close()


async def test_reports_refused_connection_and_remote_close() -> None:
    async with running_satellite() as satellite:
        client = WyomingClient("127.0.0.1", satellite.port, timeout=1)
        await client.connect()
        await eventually(lambda: satellite.open_connections == 1)
        satellite.drop()
        with pytest.raises(DeviceConnectionError):
            await client.read()
        await client.close()
    with pytest.raises(DeviceConnectionError, match="cannot connect"):
        await WyomingClient("127.0.0.1", satellite.port, timeout=1).connect()


async def test_sending_after_or_during_close_reports_a_lost_connection() -> None:
    async with running_satellite() as satellite:
        client = WyomingClient("127.0.0.1", satellite.port, timeout=1)
        await client.connect()
        async with client._send_lock:
            waiting = asyncio.create_task(client.send(Ping().event()))
            await asyncio.sleep(0)
            await client.close()
        with pytest.raises(DeviceConnectionError, match="closed"):
            await waiting
        with pytest.raises(DeviceConnectionError, match="closed"):
            await client.send(Ping().event())
