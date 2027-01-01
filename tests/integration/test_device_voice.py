"""Voice requests, playback, its acknowledgement and recovery, over real sockets."""

import asyncio
from collections.abc import Callable, Coroutine
from contextlib import aclosing

import pytest
from fixtures.satellite import SimulatedSatellite, eventually, running_satellite
from fixtures.tasks import running
from fixtures.voice import FORMAT, connected, pcm, sending_blocked, shorten_limits, voice_session
from wyoming.audio import AudioStop
from wyoming.event import Event

from hic_svnt_nexus.devices.base import (
    DeviceState,
    PlaybackResult,
    VoiceRequest,
    VoiceRequestClosedError,
)
from hic_svnt_nexus.devices.wyoming import voice
from hic_svnt_nexus.devices.wyoming.client import WyomingClient

type Commit = Callable[[], None] | None


@pytest.fixture(autouse=True)
def short_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    shorten_limits(monkeypatch)


def sent_types(satellite: SimulatedSatellite) -> list[str]:
    """What Nexus sent, without heartbeats, and with one entry for all audio."""
    types: list[str] = []
    for event in satellite.received:
        if event.type != "ping" and types[-1:] != [event.type]:
            types.append(event.type)
    return types


async def assert_closed(request: VoiceRequest) -> None:
    await asyncio.wait_for(request.wait_closed(), 1)
    for call in (
        request.stop_listening(),
        request.end_quietly(),
        request.fail(),
        request.play(pcm(0.1), FORMAT),
        anext(request.audio()),
    ):
        with pytest.raises(VoiceRequestClosedError):
            await call


async def next_request(
    satellite: SimulatedSatellite, requests: "asyncio.Queue[VoiceRequest]"
) -> VoiceRequest:
    await satellite.wake()
    return await asyncio.wait_for(requests.get(), 1)


# Requests


async def test_request_delivers_audio_and_plays_a_reply() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            assert (request.device_id, request.wake_word) == ("test", "alexa")
            await satellite.send_audio(0.5)
            await satellite.send_audio(2.0)  # More than capture_limit.
            async with aclosing(request.audio()) as pieces:
                received = len(await anext(pieces)) + len(await anext(pieces))
                assert received == 2.5 * 32000
                await request.stop_listening()
                await satellite.send_audio(0.5)  # Was still on its way.
                assert [piece async for piece in pieces] == []
            assert not session.status().audio.capturing
            assert await request.play(pcm(0.25), FORMAT) is PlaybackResult.PLAYED
            assert satellite.sounds == [pytest.approx(0.25)]
            await assert_closed(request)
    assert sent_types(satellite)[-4:] == ["transcript", "audio-start", "audio-chunk", "audio-stop"]
    [transcript] = [event for event in satellite.received if event.type == "transcript"]
    assert transcript.data["text"] == ""
    assert satellite.count("error") == 0


@pytest.mark.parametrize(
    ("end", "code"), [("end_quietly", "stt-no-text-recognized"), ("fail", "request-failed")]
)
async def test_request_ends_without_a_reply(end: str, code: str) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (_, requests):
            request = await next_request(satellite, requests)
            await getattr(request, end)()
            await assert_closed(request)
            await eventually(lambda: satellite.count("error"))
    [error] = [event for event in satellite.received if event.type == "error"]
    assert error.data["code"] == code


async def test_newer_request_makes_the_older_one_obsolete() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (_, requests):
            old = await next_request(satellite, requests)
            new = await next_request(satellite, requests)
            before = len(sent_types(satellite))
            await assert_closed(old)
            assert len(sent_types(satellite)) == before
            assert await new.play(pcm(0.1), FORMAT) is PlaybackResult.PLAYED


OPERATIONS: dict[str, Callable[[VoiceRequest], Coroutine[object, object, object]]] = {
    "stop_listening": lambda request: request.stop_listening(),
    "end_quietly": lambda request: request.end_quietly(),
    "fail": lambda request: request.fail(),
    "play": lambda request: request.play(pcm(0.2), FORMAT),
}


@pytest.mark.parametrize("operation", OPERATIONS)
async def test_request_superseded_while_waiting_to_send_sends_nothing(operation: str) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            old = await next_request(satellite, requests)
            before = sent_types(satellite)
            async with sending_blocked(session):
                # It is valid when it begins, and becomes obsolete while it waits.
                waiting = asyncio.create_task(OPERATIONS[operation](old))
                await asyncio.sleep(0)
                new = await next_request(satellite, requests)
                assert not waiting.done()
            with pytest.raises(VoiceRequestClosedError):
                await asyncio.wait_for(waiting, 1)
            # The newer request is not affected, and neither is the connection.
            assert await new.play(pcm(0.1), FORMAT) is PlaybackResult.PLAYED
            reply = ["audio-start", "audio-chunk", "audio-stop"]
            assert sent_types(satellite) == [*before, *reply]
            assert satellite.sounds == [pytest.approx(0.1)]
            assert session.status().last_error is None
            assert satellite.connections == 1


async def test_reply_cancelled_before_it_began_sends_nothing() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            before = sent_types(satellite)
            async with sending_blocked(session):
                playing = asyncio.create_task(request.play(pcm(0.2), FORMAT))
                await asyncio.sleep(0)
                playing.cancel()
                await asyncio.wait([playing])
            assert playing.cancelled()
            request = await next_request(satellite, requests)
            assert sent_types(satellite) == before
            assert await request.play(pcm(0.1), FORMAT) is PlaybackResult.PLAYED
            assert satellite.connections == 1


async def test_empty_audio_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voice, "_MAX_QUEUED_PIECES", 3)
    monkeypatch.setattr("hic_svnt_nexus.devices.wyoming.session._CAPTURE_IDLE_SECONDS", 0.2)
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (_, requests):
            request = await next_request(satellite, requests)
            for _ in range(10):
                await satellite.send_audio(0)
            await satellite.send_audio(0.1)
            async with aclosing(request.audio()) as pieces:
                assert len(await anext(pieces)) == 3200
            # It is no activity, so the request is given up as silent.
            async with asyncio.TaskGroup() as group:
                silence = group.create_task(send_repeatedly(satellite))
                await asyncio.wait_for(request.wait_closed(), 2)
                silence.cancel()
            assert satellite.count("error") == 0


async def send_repeatedly(satellite: SimulatedSatellite) -> None:
    while True:
        await satellite.send_audio(0)
        await asyncio.sleep(0.01)


async def test_number_of_unread_pieces_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voice, "_MAX_QUEUED_PIECES", 20)
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (_, requests):
            request = await next_request(satellite, requests)
            for _ in range(20):
                await satellite.send_audio(1 / 16000)
            async with aclosing(request.audio()) as pieces:
                assert len(await anext(pieces)) == 2  # Makes room for one more.
                await eventually(lambda: len(request._pieces) == 19)  # type: ignore[attr-defined]
                await satellite.send_audio(1 / 16000)
                await satellite.send_audio(1 / 16000)
                await eventually(lambda: satellite.count("error"))
            await assert_closed(request)
            assert satellite.connections == 1


async def test_unread_audio_is_bounded_and_does_not_stop_the_reader() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            for _ in range(11):
                await satellite.send_audio(2.0)
            await eventually(lambda: satellite.count("error"))
            await assert_closed(request)
            pings = satellite.count("ping")
            await eventually(lambda: satellite.count("ping") > pings + 1)
            assert session.status().state is DeviceState.CONNECTED
            assert satellite.connections == 1


async def test_other_audio_format_costs_the_connection() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            await satellite.send_audio(0.1, rate=48000)
            await assert_closed(request)
            await eventually(lambda: "voice needs audio" in (session.status().last_error or ""))


async def test_request_without_audio_is_closed_as_idle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hic_svnt_nexus.devices.wyoming.session._CAPTURE_IDLE_SECONDS", 0.05)
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (_, requests):
            await assert_closed(await next_request(satellite, requests))
            assert satellite.connections == 1


@pytest.mark.parametrize("audio", [b"", b"\0", pcm(0.1) * 700], ids=["empty", "half", "too long"])
async def test_unusable_reply_is_refused_before_anything_is_sent(audio: bytes) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (_, requests):
            request = await next_request(satellite, requests)
            with pytest.raises(ValueError):
                await request.play(audio, FORMAT)
            assert satellite.count("audio-start") == 0


# A notice before the reply


async def test_a_notice_leaves_the_request_open_for_the_reply() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            await request.stop_listening()
            assert await request.play_notice(pcm(0.1), FORMAT) is PlaybackResult.PLAYED
            with pytest.raises(RuntimeError):
                await request.play_notice(pcm(0.1), FORMAT)
            assert await request.play(pcm(0.2), FORMAT) is PlaybackResult.PLAYED
            await assert_closed(request)
            assert satellite.sounds == pytest.approx([0.1, 0.2])
            assert session.status().last_error is None
            assert satellite.connections == 1


async def test_the_reply_cannot_meet_the_notice() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (_, requests):
            request = await next_request(satellite, requests)
            noticing = asyncio.create_task(request.play_notice(pcm(0.3), FORMAT))
            await eventually(lambda: satellite.speaking)
            with pytest.raises(RuntimeError):
                await request.play(pcm(0.1), FORMAT)
            assert await noticing is PlaybackResult.PLAYED


async def test_wake_word_during_or_after_a_notice_replaces_the_request() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            noticing = asyncio.create_task(request.play_notice(pcm(5), FORMAT))
            await eventually(lambda: satellite.speaking and satellite.count("audio-stop") == 2)
            await satellite.wake()
            assert await asyncio.wait_for(noticing, 1) is PlaybackResult.CUT
            await assert_closed(request)
            second = await asyncio.wait_for(requests.get(), 1)
            await second.play_notice(pcm(0.1), FORMAT)
            # The device is idle now, so it listens to the wake word at once.
            third = await next_request(satellite, requests)
            await assert_closed(second)
            assert await third.play(pcm(0.1), FORMAT) is PlaybackResult.PLAYED
            assert session.status().last_error is None


# Acknowledgements


async def test_wake_word_cuts_a_reply_and_begins_a_request() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            playing = asyncio.create_task(request.play(pcm(5), FORMAT))
            await eventually(lambda: satellite.speaking and satellite.count("audio-stop") == 2)
            await satellite.wake()
            assert await asyncio.wait_for(playing, 1) is PlaybackResult.CUT
            following = await asyncio.wait_for(requests.get(), 1)
            assert await following.play(pcm(0.1), FORMAT) is PlaybackResult.PLAYED
            assert session.status().last_error is None
            assert satellite.connections == 1


@pytest.mark.parametrize("when", ["idle", "before audio-stop"])
async def test_acknowledgement_without_a_reply_renews_the_connection(
    when: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            if when == "idle":
                await satellite.send(Event("played"))
            else:
                request = await next_request(satellite, requests)
                gate = asyncio.Event()
                send_stop = voice.VoiceLink._send_stop

                async def held(link: voice.VoiceLink, playback: voice._Playback) -> None:
                    await gate.wait()
                    await send_stop(link, playback)

                monkeypatch.setattr(voice.VoiceLink, "_send_stop", held)
                async with _playing(request) as playing:
                    await eventually(lambda: satellite.count("audio-chunk"))
                    await satellite.send(Event("played"))
                    await asyncio.wait_for(request.wait_closed(), 1)
                    gate.set()
                    with pytest.raises(VoiceRequestClosedError):
                        await asyncio.wait_for(playing, 1)
            await eventually(lambda: satellite.connections == 2)
            assert "acknowledgement without a reply" in (session.status().last_error or "")
            await connected(session)


async def test_repeated_acknowledgement_affects_one_later_reply_at_most() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            playing = asyncio.create_task(request.play(pcm(0.5), FORMAT))
            await eventually(lambda: satellite.count("audio-stop") == 2)
            await satellite.send(Event("played"))  # Looks like an interruption ...
            assert await asyncio.wait_for(playing, 1) is PlaybackResult.CUT
            # ... until the real one arrives, which must not match anything.
            await eventually(lambda: satellite.connections == 2)
            assert "out of step" in (session.status().last_error or "")
            await connected(session)
            request = await next_request(satellite, requests)
            assert await request.play(pcm(0.2), FORMAT) is PlaybackResult.PLAYED


@pytest.mark.parametrize("next_event", ["nothing", "a new request"])
async def test_missing_acknowledgement_is_unconfirmed_and_renews(next_event: str) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            satellite.plays = False  # Audio is not even queued, so nothing is acknowledged.
            playing = asyncio.create_task(request.play(pcm(0.1), FORMAT))
            await eventually(lambda: satellite.count("audio-stop") == 2)
            satellite.plays = True
            if next_event == "a new request":
                await satellite.request_pipeline()
            assert await asyncio.wait_for(playing, 1) is PlaybackResult.UNCONFIRMED
            assert requests.empty()
            await eventually(lambda: satellite.connections == 2)
            assert "out of step" in (session.status().last_error or "")


async def test_only_one_reply_is_ever_open() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (_, requests):
            request = await next_request(satellite, requests)
            async with _playing(request) as playing:
                await eventually(lambda: satellite.speaking)
                for call in (request.play(pcm(0.1), FORMAT), request.fail(), request.end_quietly()):
                    with pytest.raises(RuntimeError):
                        await call
                assert await playing is PlaybackResult.PLAYED
            assert satellite.count("audio-start") == 1


async def test_cancelled_reply_is_ended_and_its_acknowledgement_still_matched() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            playing = asyncio.create_task(request.play(pcm(0.3), FORMAT))
            await eventually(lambda: satellite.speaking)
            playing.cancel()
            await asyncio.gather(playing, return_exceptions=True)
            assert playing.cancelled()
            await eventually(lambda: not satellite.speaking)
            assert satellite.count("audio-start") == 1 == satellite.count("audio-stop") - 1
            request = await next_request(satellite, requests)
            assert await request.play(pcm(0.1), FORMAT) is PlaybackResult.PLAYED
            assert session.status().last_error is None


async def test_reply_cancelled_while_sending_still_ends_with_audio_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            sending = asyncio.Event()
            send = WyomingClient.send

            async def stuck(client: WyomingClient, event: Event, commit: Commit = None) -> None:
                if event.type == "audio-chunk":
                    sending.set()
                    await asyncio.Event().wait()
                await send(client, event, commit)

            monkeypatch.setattr(WyomingClient, "send", stuck)
            async with running(request.play(pcm(0.1), FORMAT), sending) as playing:
                playing.cancel()
                await asyncio.wait([playing])
            await eventually(lambda: satellite.count("audio-stop") == 2)
            await eventually(lambda: satellite.count("ping") > 2)
            assert session.status().state is DeviceState.CONNECTED


async def test_slow_sending_counts_as_a_lost_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voice, "_SEND_TIMEOUT", 0.05)
    send = WyomingClient.send

    async def slowly(client: WyomingClient, event: Event, commit: Commit = None) -> None:
        await asyncio.sleep(0.03 if event.type == "audio-chunk" else 0)
        await send(client, event, commit)

    monkeypatch.setattr(WyomingClient, "send", slowly)
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            with pytest.raises(VoiceRequestClosedError):
                await request.play(pcm(1), FORMAT)
            await eventually(lambda: "timed out sending" in (session.status().last_error or ""))
            await eventually(lambda: satellite.connections == 2)


# Recovery


async def test_first_connection_waits_for_earlier_audio() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        # As left by an earlier process: a sound, and its end.
        satellite._queue.put_nowait(("audio-start", 0))
        satellite._queue.put_nowait(("audio-chunk", 0.3))
        satellite._queue.put_nowait((AudioStop().event().type, 0))
        async with voice_session(satellite) as (_, requests):
            assert not satellite.speaking
            request = await next_request(satellite, requests)
            assert await request.play(pcm(0.2), FORMAT) is PlaybackResult.PLAYED
    assert sent_types(satellite)[:3] == ["describe", "audio-stop", "run-satellite"]


@pytest.mark.parametrize("interrupted", [False, True])
async def test_lost_connection_during_a_reply_recovers(interrupted: bool) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            request = await next_request(satellite, requests)
            async with _playing(request, 0.4) as playing:
                await eventually(lambda: satellite.speaking and satellite.count("audio-stop") == 2)
                satellite.running = False
                if interrupted:
                    satellite._cut.set()
                satellite.drop()
                assert await asyncio.wait_for(playing, 1) is PlaybackResult.UNCONFIRMED
            await assert_closed(request)
            await eventually(lambda: satellite.connections == 2)
            await connected(session)
            request = await next_request(satellite, requests)
            assert await request.play(pcm(0.2), FORMAT) is PlaybackResult.PLAYED
            assert satellite.sounds[-1] == pytest.approx(0.2)
            assert satellite.connections == 2


async def test_reconnects_without_waiting_if_nothing_was_open() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            satellite.received.clear()
            satellite.drop()
            await eventually(lambda: satellite.count("run-satellite") == 1)
            await connected(session)
    assert sent_types(satellite) == ["describe", "run-satellite"]


async def test_device_that_never_acknowledges_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(voice, "_SETTLE_TIMEOUT", 0.1)
    async with running_satellite() as satellite, voice_session(satellite) as (session, _):
        await eventually(lambda: session.status().state is DeviceState.ERROR)
        assert "earlier audio did not end" in (session.status().last_error or "")
        assert satellite.count("run-satellite") == 0
        satellite.plays = True
        await connected(session)


def _playing(request: VoiceRequest, seconds: float = 0.3):
    reached = asyncio.Event()
    reached.set()
    return running(request.play(pcm(seconds), FORMAT), reached)
