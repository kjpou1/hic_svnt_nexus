"""EXP-010, part A: how the Donkey acknowledges playback.

Speaks Wyoming directly, without Nexus, to test what was only read in the firmware's
source. Stop Nexus first, because the device serves one client. Run from the repository
root:

    uv run --frozen python docs/learning/experiments/EXP-010/device_protocol.py HOST

The device plays quiet tones and silence for about three minutes. Two more experiments
need a person who says the wake word; choose them with --only. Audio from the microphone
is neither expected nor kept.
"""

import argparse
import array
import asyncio
import math
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.client import AsyncTcpClient
from wyoming.event import Event
from wyoming.info import Describe
from wyoming.ping import Ping
from wyoming.satellite import RunSatellite

RATE = 24_000
PIECE = RATE // 10 * 2  # 100 ms


def tone(seconds: float, dbfs: float = -36) -> bytes:
    level = 32767 * 10 ** (dbfs / 20)
    return array.array(
        "h", (int(level * math.sin(math.tau * 440 * i / RATE)) for i in range(int(RATE * seconds)))
    ).tobytes()


class Link:
    """One connection, which prints what it sends and receives."""

    def __init__(self, client: AsyncTcpClient) -> None:
        self._client = client
        self._began = time.monotonic()
        self.arrived: list[tuple[float, str]] = []

    @property
    def now(self) -> float:
        return time.monotonic() - self._began

    def note(self, text: str) -> None:
        print(f"  {self.now:7.3f}  {text}", flush=True)

    async def send(self, event: Event, note: bool = True) -> None:
        await self._client.write_event(event)
        if note:
            self.note(f"> {event.type}")

    async def read(self) -> None:
        while (event := await self._client.read_event()) is not None:
            self.arrived.append((self.now, event.type))
            if event.type not in ("pong", "audio-chunk"):
                self.note(f"< {event.type}")

    async def play(self, pcm: bytes, stop: bool = True) -> float:
        """Send audio at once, and return when it began."""
        began = self.now
        await self.send(AudioStart(RATE, 2, 1).event())
        for start in range(0, len(pcm), PIECE):
            await self.send(AudioChunk(RATE, 2, 1, pcm[start : start + PIECE]).event(), note=False)
        self.note(f"> {len(pcm) / 2 / RATE:g} s of audio")
        if stop:
            await self.send(AudioStop().event())
        return began

    def times(self, event_type: str) -> list[float]:
        return [moment for moment, kind in self.arrived if kind == event_type]

    async def wait_for(self, event_type: str, count: int = 1, limit: float = 15) -> list[float]:
        try:
            async with asyncio.timeout(limit):
                while len(self.times(event_type)) < count:  # noqa: ASYNC110 - a diagnostic
                    await asyncio.sleep(0.005)
        except TimeoutError:
            self.note(f"! fewer than {count} {event_type} within {limit:g} s")
        return self.times(event_type)


@asynccontextmanager
async def connected(host: str, port: int, satellite: bool) -> AsyncGenerator[Link]:
    client = AsyncTcpClient(host, port, connect_timeout=5)
    await client.connect()
    link = Link(client)
    reader = asyncio.create_task(link.read())
    try:
        await link.send(Describe().event())
        await link.wait_for("info", limit=5)
        if satellite:
            await link.send(RunSatellite().event())
        yield link
    finally:
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)
        await client.disconnect()
        link.note("disconnected")


async def bare_stop(host: str, port: int) -> None:
    """A bare audio-stop, before run-satellite."""
    async with connected(host, port, satellite=False) as link:
        sent = link.now
        await link.send(AudioStop().event())
        for moment in await link.wait_for("played"):
            print(f"  = acknowledged after {moment - sent:.3f} s")
        await asyncio.sleep(1)


async def complete_playback(host: str, port: int) -> None:
    """Complete playbacks: how long after the audio is played sent?"""
    async with connected(host, port, satellite=True) as link:
        for number, seconds in enumerate((0.2, 1, 3, 3), 1):
            began = await link.play(tone(seconds))
            moments = await link.wait_for("played", number)
            print(f"  = {seconds:g} s: played {moments[-1] - began - seconds:+.3f} s after its end")
            await asyncio.sleep(0.5)
        await asyncio.sleep(1)
        print(f"  = {len(link.times('played'))} acknowledgements for 4 playbacks")


async def repeated_stop(host: str, port: int) -> None:
    """One playback with two audio-stops: a repeated acknowledgement."""
    async with connected(host, port, satellite=True) as link:
        await link.play(tone(1))
        await link.send(AudioStop().event())
        first, second = (await link.wait_for("played", 2))[:2]
        print(f"  = {(second - first) * 1000:.0f} ms apart")
        await asyncio.sleep(1)


async def lost_after_stop(host: str, port: int) -> None:
    """Connection lost after audio-stop, while the audio still plays; then the boundary."""
    async with connected(host, port, satellite=True) as link:
        await link.play(tone(6))
        await asyncio.sleep(1)
    async with connected(host, port, satellite=False) as link:
        sent = link.now
        await link.send(AudioStop().event())
        moments = await link.wait_for("played", 2)
        await asyncio.sleep(1.5)
        times = ", ".join(f"{moment - sent:.3f}" for moment in moments)
        print(f"  = {len(link.times('played'))} acknowledgements, after {times} s")
        await link.send(RunSatellite().event())
        began = await link.play(tone(1))
        after = await link.wait_for("played", len(moments) + 1)
        print(f"  = next sound: played {after[-1] - began - 1:+.3f} s after its end")


async def lost_before_stop(host: str, port: int) -> None:
    """Connection lost before audio-stop was sent; then the boundary."""
    async with connected(host, port, satellite=True) as link:
        await link.play(tone(6), stop=False)
        await asyncio.sleep(1)
    async with connected(host, port, satellite=False) as link:
        sent = link.now
        await link.send(AudioStop().event())
        moments = await link.wait_for("played")
        await asyncio.sleep(1.5)
        times = ", ".join(f"{moment - sent:.3f}" for moment in link.times("played"))
        print(f"  = {len(moments)} acknowledgement, after {times} s")


async def without_boundary(host: str, port: int) -> None:
    """The same loss without the boundary: a stale acknowledgement during the next sound."""
    async with connected(host, port, satellite=True) as link:
        await link.play(tone(4))
        await asyncio.sleep(1)
    async with connected(host, port, satellite=True) as link:
        began = await link.play(tone(3))
        moments = await link.wait_for("played", 2)
        for moment in moments:
            print(f"  = played {moment - began:.3f} s after the start of a sound of 3 s")


async def lost_while_interrupted(host: str, port: int) -> None:
    """Connection lost while the device discards an interrupted sound; then the boundary."""
    async with connected(host, port, satellite=True) as link:
        await link.play(tone(12), stop=False)
        await asyncio.sleep(1)
        ask()
        await asyncio.sleep(5)
    async with connected(host, port, satellite=False) as link:
        await boundary_and_sound(link)


async def wake_word_during_boundary(host: str, port: int) -> None:
    """A wake word while the boundary waits for an earlier sound."""
    async with connected(host, port, satellite=True) as link:
        await link.play(tone(12))
        await asyncio.sleep(1)
    async with connected(host, port, satellite=False) as link:
        ask()
        await boundary_and_sound(link)


def ask() -> None:
    print("  >>> SAY THE WAKE WORD NOW <<<", flush=True)


async def boundary_and_sound(link: Link) -> None:
    sent = link.now
    await link.send(AudioStop().event())
    await link.wait_for("played")
    await asyncio.sleep(1.5)
    times = ", ".join(f"{moment - sent:.3f}" for moment in link.times("played"))
    print(f"  = {len(link.times('played'))} acknowledgements, after {times} s")
    await link.send(RunSatellite().event())
    await asyncio.sleep(2)
    print(f"  = {len(link.times('run-pipeline'))} requests after the boundary")
    count = len(link.times("played"))
    began = await link.play(tone(1))
    moments = await link.wait_for("played", count + 1)
    print(f"  = next sound: played {moments[-1] - began - 1:+.3f} s after its end")


async def heartbeats(host: str, port: int) -> None:
    """60 s of silence sent at once, with a ping every 0.25 s until 5 s after it."""
    async with connected(host, port, satellite=True) as link:
        delays: list[float] = []

        async def beat() -> None:
            while True:
                sent, count = link.now, len(link.times("pong"))
                await link.send(Ping().event(), note=False)
                moments = await link.wait_for("pong", count + 1, limit=10)
                delays.append(moments[-1] - sent)
                await asyncio.sleep(0.25)

        beating = asyncio.create_task(beat())
        began = await link.play(bytes(RATE * 2 * 60))
        print(f"  = sent within {link.now - began:.3f} s")
        await asyncio.sleep(5)
        beating.cancel()
        await asyncio.gather(beating, return_exceptions=True)
        delays.sort()
        print(
            f"  = {len(delays)} heartbeats, median {delays[len(delays) // 2] * 1000:.0f} ms, "
            f"slowest {delays[-1] * 1000:.0f} ms"
        )
        moments = await link.wait_for("played", limit=65)
        for moment in moments:
            print(f"  = played {moment - began - 60:+.3f} s after its end")


EXPERIMENTS: tuple[Callable[[str, int], Awaitable[None]], ...] = (
    bare_stop,
    complete_playback,
    repeated_stop,
    lost_after_stop,
    lost_before_stop,
    without_boundary,
    heartbeats,
)
WITH_PERSON = (lost_while_interrupted, wake_word_during_boundary)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("host")
    parser.add_argument("--port", type=int, default=16700)
    parser.add_argument("--only", choices=[item.__name__ for item in EXPERIMENTS + WITH_PERSON])
    arguments = parser.parse_args()
    for experiment in EXPERIMENTS + WITH_PERSON:
        if arguments.only == experiment.__name__ or (
            arguments.only is None and experiment in EXPERIMENTS
        ):
            print(f"\n{experiment.__name__}: {(experiment.__doc__ or '').strip()}")
            await experiment(arguments.host, arguments.port)
            await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
