"""Borrowing a device: exclusive, limited in time, and recovered by its session."""

import asyncio
from collections.abc import Callable, Coroutine

import pytest
from fixtures.satellite import SimulatedSatellite, eventually, running_satellite
from fixtures.tasks import running
from fixtures.voice import FORMAT, connected, pcm, sending_blocked, shorten_limits, voice_session
from wyoming.event import Event

from hic_svnt_nexus.core.config import DeviceConfig
from hic_svnt_nexus.core.events import EventBus
from hic_svnt_nexus.core.supervisor import TaskSupervisor
from hic_svnt_nexus.devices.base import (
    BorrowedDevice,
    DeviceBusyError,
    DeviceConnectionError,
    DeviceState,
    DeviceUnavailableError,
    LoanEnd,
    LoanEndedError,
    PlaybackResult,
    VoiceRequest,
    VoiceRequestClosedError,
)
from hic_svnt_nexus.devices.manager import DeviceManager
from hic_svnt_nexus.devices.wyoming import loan as loans
from hic_svnt_nexus.devices.wyoming.client import WyomingClient
from hic_svnt_nexus.devices.wyoming.session import WyomingSession
from hic_svnt_nexus.devices.wyoming.voice import VoiceLink


@pytest.fixture(autouse=True)
def short_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    shorten_limits(monkeypatch)


async def assert_ended(device: BorrowedDevice, reason: LoanEnd) -> None:
    assert device.ended == reason
    for call in (
        device.ready(),
        device.next_request(),
        device.play(pcm(0.1), FORMAT),
        device.reconnect(),
    ):
        with pytest.raises(LoanEndedError) as error:
            await call
        assert error.value.reason == reason


async def assert_recovers(satellite: SimulatedSatellite, session: WyomingSession) -> None:
    """The device is refused until the boundary, and available afterwards."""
    assert not session.status().borrowed
    assert session.status().state is not DeviceState.CONNECTED
    with pytest.raises(DeviceUnavailableError):
        session.borrow(1)
    await connected(session)
    boundary = ["describe", "audio-stop", "run-satellite"]
    await eventually(
        lambda: [e.type for e in satellite.received if e.type != "ping"][-3:] == boundary
    )


async def test_borrower_gets_a_renewed_connection_and_all_requests() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            device = session.borrow(5)
            assert session.status().borrowed
            assert session.status().state is DeviceState.RECONNECTING
            with pytest.raises(DeviceBusyError):
                session.borrow(5)
            await device.ready()
            assert satellite.connections == 2
            assert await device.play(pcm(0.2), FORMAT) is PlaybackResult.PLAYED

            await satellite.wake()
            request = await device.next_request()
            with pytest.raises(DeviceBusyError):
                await device.play(pcm(0.1), FORMAT)
            assert await request.play(pcm(0.1), FORMAT) is PlaybackResult.PLAYED
            assert requests.empty()

            device.release()
            device.release()
            await assert_ended(device, "released")
            await assert_recovers(satellite, session)
            await satellite.wake()
            await asyncio.wait_for(requests.get(), 1)
            assert session.status().last_error is None


async def test_device_that_is_serving_a_request_is_not_lent() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, requests):
            await satellite.wake()
            request = await requests.get()
            with pytest.raises(DeviceBusyError):
                session.borrow(5)
            await request.end_quietly()
            session.borrow(5).release()


async def test_deadline_ends_the_loan_while_its_borrower_does_nothing() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(0.3)
            await device.ready()
            await eventually(lambda: device.ended)
            await assert_recovers(satellite, session)
            await assert_ended(device, "timeout")
            # The handle has no power over a later loan.
            later = session.borrow(5)
            device.release()
            assert later.ended is None


async def test_deadline_interrupts_a_sound_and_the_recovery_waits_for_its_end() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(0.3)
            with pytest.raises(LoanEndedError, match="timeout"):
                await device.play(pcm(0.7), FORMAT)
            assert satellite.speaking
            await assert_recovers(satellite, session)
            assert not satellite.speaking


type Work = Callable[[BorrowedDevice, VoiceRequest], Coroutine[object, object, object]]

STALE_WORK: dict[str, Work] = {
    "stop_listening": lambda _, request: request.stop_listening(),
    "end_quietly": lambda _, request: request.end_quietly(),
    "fail": lambda _, request: request.fail(),
    "reply": lambda _, request: request.play(pcm(0.2), FORMAT),
}


@pytest.mark.parametrize("reason", ["released", "timeout"])
@pytest.mark.parametrize("work", STALE_WORK)
async def test_revocation_stops_what_waits_to_be_sent(work: str, reason: LoanEnd) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            await device.ready()
            await satellite.wake()
            request = await device.next_request()
            satellite.received.clear()
            async with sending_blocked(session):
                waiting = asyncio.create_task(STALE_WORK[work](device, request))
                await asyncio.sleep(0)
                session._finish_loan(device, reason)  # type: ignore[arg-type]
            with pytest.raises(VoiceRequestClosedError):
                await asyncio.wait_for(waiting, 1)
            # New operations are refused at once, not only when the connection has closed.
            for late in STALE_WORK.values():
                with pytest.raises(VoiceRequestClosedError):
                    await late(device, request)
            await assert_ended(device, reason)
            await assert_recovers(satellite, session)
            assert satellite.sounds == []
            assert {"transcript", "error", "audio-start"}.isdisjoint(
                event.type for event in satellite.received
            )


async def test_revocation_stops_a_sound_that_waits_to_be_sent() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            await device.ready()
            async with sending_blocked(session):
                waiting = asyncio.create_task(device.play(pcm(0.2), FORMAT))
                await asyncio.sleep(0)
                device.release()
            with pytest.raises(LoanEndedError, match="released"):
                await asyncio.wait_for(waiting, 1)
            await assert_recovers(satellite, session)
            assert satellite.count("audio-start") == 0


async def test_wake_word_before_a_sound_has_begun_is_served() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            await device.ready()
            async with sending_blocked(session):
                waiting = asyncio.create_task(device.play(pcm(0.2), FORMAT))
                await asyncio.sleep(0)
                await satellite.wake()
                request = await device.next_request()
            with pytest.raises(VoiceRequestClosedError):
                await asyncio.wait_for(waiting, 1)
            assert await request.play(pcm(0.1), FORMAT) is PlaybackResult.PLAYED
            assert satellite.sounds == [pytest.approx(0.1)]
            assert device.ended is None


async def test_committed_audio_stays_and_the_boundary_ends_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            await device.ready()
            await eventually(lambda: satellite.count("run-satellite") == 2)
            satellite.received.clear()
            half, go_on = asyncio.Event(), asyncio.Event()
            send, sent = WyomingClient.send, 0

            async def pause_after_two(
                client: WyomingClient, event: Event, commit: Callable[[], None] | None = None
            ) -> None:
                nonlocal sent
                if event.type == "audio-chunk":
                    sent += 1
                    if sent == 3:
                        half.set()
                        await go_on.wait()
                await send(client, event, commit)

            monkeypatch.setattr(WyomingClient, "send", pause_after_two)
            async with running(device.play(pcm(0.5), FORMAT), half) as playing:
                device.release()
                go_on.set()
                with pytest.raises(LoanEndedError, match="released"):
                    await asyncio.wait_for(playing, 1)
            await assert_recovers(satellite, session)
            # Two of five pieces, and no end but the one of the next connection.
            types = [event.type for event in satellite.received if event.type != "ping"]
            assert types == [
                "audio-start",
                "audio-chunk",
                "audio-chunk",
                "describe",
                "audio-stop",
                "run-satellite",
            ]
            assert satellite.sounds == [pytest.approx(0.2)]
            monkeypatch.undo()
            shorten_limits(monkeypatch)
            later = session.borrow(5)
            assert await later.play(pcm(0.1), FORMAT) is PlaybackResult.PLAYED


async def test_recovery_goes_on_after_failed_attempts_without_the_borrower() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):

            async def experiment() -> None:
                device = session.borrow(5)
                try:
                    await device.play(pcm(0.3), FORMAT)
                finally:
                    device.release()

            task = asyncio.create_task(experiment())
            await eventually(lambda: satellite.speaking)
            satellite.answer_describe = False
            task.cancel()
            await asyncio.wait([task])
            assert task.cancelled()
            await eventually(lambda: session.status().state is DeviceState.ERROR)
            await satellite.stop()
            await eventually(lambda: "cannot connect" in (session.status().last_error or ""))
            with pytest.raises(DeviceUnavailableError):
                session.borrow(1)
            satellite.answer_describe = True
            await satellite.start()
            await assert_recovers(satellite, session)


async def test_lost_connection_ends_the_loan() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            await device.ready()
            waiting = asyncio.create_task(device.next_request())
            await asyncio.sleep(0)
            satellite.drop()
            with pytest.raises(LoanEndedError, match="connection_lost"):
                await asyncio.wait_for(waiting, 1)
            await assert_ended(device, "connection_lost")
            await assert_recovers(satellite, session)


async def test_contradiction_ends_the_loan_as_out_of_step() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            await device.ready()
            await satellite.send(Event("played"))
            await eventually(lambda: device.ended)
            await assert_ended(device, "out_of_step")

            await connected(session)
            device = session.borrow(5)
            await device.ready()
            satellite.plays = False
            with pytest.raises(LoanEndedError, match="out_of_step"):  # Nothing arrives.
                await device.play(pcm(0.1), FORMAT)


async def test_own_reconnect_keeps_the_loan() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            await device.ready()
            playing = asyncio.create_task(device.play(pcm(0.4), FORMAT))
            await eventually(lambda: satellite.speaking)
            await device.reconnect()
            assert await playing is PlaybackResult.UNCONFIRMED
            assert satellite.connections == 3
            assert await device.play(pcm(0.2), FORMAT) is PlaybackResult.PLAYED
            assert satellite.sounds == [pytest.approx(0.4), pytest.approx(0.2)]


async def test_end_of_the_session_ends_the_loan() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
        await assert_ended(device, "device_stopped")
        assert not session.status().borrowed


async def test_messages_have_the_times_of_their_occurrence() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            await device.play(pcm(0.3), FORMAT)
            messages = [m for m in device.messages() if m.type not in ("ping", "pong")]
            assert [(m.sent, m.type) for m in messages] == [
                (True, "describe"),
                (False, "info"),
                (True, "audio-stop"),
                (False, "played"),
                (True, "run-satellite"),
                (True, "audio-start"),
                (True, "audio-chunk"),
                (True, "audio-stop"),
                (False, "played"),
            ]
            assert (messages[6].count, messages[6].bytes) == (3, 4800)
            assert messages[8].at - messages[5].at == pytest.approx(0.3, abs=0.1)
            assert device.messages() == []


async def test_too_many_messages_end_the_loan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loans, "_MAX_MESSAGES", 20)
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            await eventually(lambda: device.ended)
            await assert_ended(device, "too_many_messages")
            assert len(device.messages()) == 20
            await assert_recovers(satellite, session)


@pytest.mark.parametrize("error", [DeviceConnectionError("gone"), LookupError("a defect")])
async def test_failed_connection_is_unavailable_from_the_same_step(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused: list[bool] = []

    async def fail(session: WyomingSession, client: WyomingClient) -> None:
        await eventually(lambda: session.status().state is DeviceState.CONNECTED)

        def try_to_borrow() -> None:
            try:
                session.borrow(5).release()
            except DeviceUnavailableError:
                refused.append(True)
            else:
                refused.append(False)

        # The next thing that the event loop does after this task has failed.
        asyncio.get_running_loop().call_soon(try_to_borrow)
        raise error

    monkeypatch.setattr(WyomingSession, "_read_events", fail)
    async with running_satellite() as satellite:
        satellite.plays = False
        async with voice_session(satellite, voice=False):
            await eventually(lambda: refused)
    assert refused[0]


async def test_failed_connection_cannot_become_available_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The boundary passes in the moment in which the reader fails."""
    failing, asked = asyncio.Event(), asyncio.Event()
    states: list[DeviceState] = []

    async def fail(session: WyomingSession, client: WyomingClient) -> None:
        failing.set()  # Wakes the other task, which runs before anything is cancelled.
        raise DeviceConnectionError("gone")

    async def pass_boundary(link: VoiceLink, on_connected: Callable[[], None]) -> None:
        await failing.wait()
        on_connected()
        states.append(session.status().state)
        asked.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(WyomingSession, "_read_events", fail)
    monkeypatch.setattr(VoiceLink, "run", pass_boundary)
    async with (
        running_satellite() as satellite,
        voice_session(satellite, voice=False) as (session, _),
    ):
        await asyncio.wait_for(asked.wait(), 3)
    assert states[0] is DeviceState.RECONNECTING


async def test_contradiction_without_a_loan_makes_the_device_unavailable_at_once() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            link = session._voice
            assert link is not None
            link._contradiction("seen by the test")
            with pytest.raises(DeviceUnavailableError):
                session.borrow(5)
            await assert_recovers(satellite, session)


async def test_manager_releases_whatever_happens() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        config = DeviceConfig.model_validate(
            {"id": "test", "name": "Test", "host": "127.0.0.1", "port": satellite.port}
        )
        supervisor = TaskSupervisor()
        manager = DeviceManager([config], EventBus(), supervisor)

        def status():
            [status] = manager.statuses()
            return status

        with pytest.raises(DeviceUnavailableError), manager.borrow("test", 5):
            pass
        manager.start()
        try:
            with pytest.raises(KeyError), manager.borrow("other", 5):
                pass
            await eventually(lambda: status().state is DeviceState.CONNECTED)
            with pytest.raises(ValueError), manager.borrow("test", 5) as device:
                raise ValueError
            assert device.ended == "released"
            await eventually(lambda: status().state is DeviceState.CONNECTED)

            async def cancelled_at_once() -> None:
                with manager.borrow("test", 5):
                    await asyncio.Event().wait()

            task = asyncio.create_task(cancelled_at_once())
            await eventually(lambda: status().borrowed)
            task.cancel()
            await asyncio.wait([task])
            assert not status().borrowed
        finally:
            await supervisor.stop()


async def test_without_voice_the_device_gets_the_same_messages_as_before() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        session = voice_session(satellite, voice=False)
        async with session as (session, _):
            await satellite.wake()
            await satellite.send_audio(0.6)
            await satellite.send_audio(0.6)  # Beyond capture_limit.
            await eventually(lambda: satellite.count("error"))
            await satellite.send(Event("played"))  # Is of no interest.
            satellite.drop()
            await eventually(lambda: satellite.count("run-satellite") == 2)
            first = [event.type for event in satellite.received if event.type != "ping"]
            assert first == ["describe", "run-satellite", "error", "describe", "run-satellite"]

            await connected(session)
            device = session.borrow(5)
            assert await device.play(pcm(0.1), FORMAT) is PlaybackResult.PLAYED
            device.release()
            await assert_recovers(satellite, session)
            await satellite.wake()
            await satellite.send_audio(1.1)
            await eventually(lambda: satellite.count("error") == 2)
