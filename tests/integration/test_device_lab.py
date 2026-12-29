"""The experiments of the Lab, with a simulated device and shortened sounds."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import asdict
from typing import Any

import device_lab
import pytest
from fixtures.detector import LoudnessDetector
from fixtures.satellite import SimulatedSatellite, device_config, eventually, running_satellite
from fixtures.speech_lab import ScriptedSpeech
from fixtures.voice import connected, shorten_limits, voice_session
from wyoming.event import Event

from hic_svnt_nexus.devices.base import BorrowedDevice, DeviceMessage, VoiceRequest
from hic_svnt_nexus.lab import device as lab
from hic_svnt_nexus.lab.events import (
    ActionNeeded,
    Check,
    ExperimentEvent,
    ExperimentFinished,
    ExperimentStarted,
    Measurement,
    MessageSeen,
    TranscriptSeen,
)
from hic_svnt_nexus.voice.tuning import VoiceTuning

type Experiment = Callable[[BorrowedDevice], AsyncGenerator[ExperimentEvent]]


@pytest.fixture(autouse=True)
def short_times(monkeypatch: pytest.MonkeyPatch) -> None:
    shorten_limits(monkeypatch)
    monkeypatch.setattr(lab, "_CAPTURE_SECONDS", 1.0)
    monkeypatch.setattr(lab, "_INTERRUPTION_SECONDS", 1.5)
    monkeypatch.setattr(lab, "_RECOVERY_SECONDS", 1.4)
    monkeypatch.setattr(lab, "_PERSON_TIMEOUT", 0.3)
    monkeypatch.setattr(lab, "_NEXT_REQUEST_TIMEOUT", 0.3)
    monkeypatch.setattr(lab, "_AUDIO_TIMEOUT", 0.3)
    monkeypatch.setattr(lab, "_IN_FLIGHT_SECONDS", 0.1)
    monkeypatch.setattr(lab, "_CONFIRMATION_SECONDS", 0.1)


class Person:
    """Says the wake word when asked, and the device then sends audio."""

    def __init__(self, satellite: SimulatedSatellite, *, says: int, audio: float = 0) -> None:
        self._satellite = satellite
        self._says = says
        self._audio = audio

    async def react(self, action: ActionNeeded) -> None:
        if action.action != "say_wake_word" or self._says == 0:
            return
        self._says -= 1
        await asyncio.sleep(0.15)  # So that a sound that was announced has begun.
        await self._satellite.wake()
        for _ in range(round(self._audio * 10)):
            await self._satellite.send_audio(0.1)


async def conduct(
    satellite: SimulatedSatellite,
    experiment: Experiment,
    person: Person | None = None,
    seconds: float = 10,
) -> list[ExperimentEvent]:
    """Run an experiment as its later route will, and check that the device recovers."""
    received: list[ExperimentEvent] = []
    async with (
        asyncio.timeout(15),
        voice_session(satellite) as (session, _),
        asyncio.TaskGroup() as actions,
    ):
        device = session.borrow(seconds)
        try:
            async with aclosing(experiment(device)) as events:
                async for event in events:
                    received.append(event)
                    if person and isinstance(event, ActionNeeded):
                        actions.create_task(person.react(event))
        finally:
            device.release()
        assert not session.status().borrowed
        satellite.plays = satellite.answer_ping = True
        await connected(session)
    assert isinstance(received[0], ExperimentStarted)
    assert isinstance(received[-1], ExperimentFinished)
    assert sum(isinstance(event, ExperimentFinished) for event in received) == 1
    json.dumps([asdict(event) for event in received])
    return received


def result(events: list[ExperimentEvent]) -> tuple[str, str | None]:
    finished = events[-1]
    assert isinstance(finished, ExperimentFinished)
    return finished.outcome, finished.error


def measured(events: list[ExperimentEvent]) -> dict[str, float]:
    return {event.name: event.value for event in events if isinstance(event, Measurement)}


def checks(events: list[ExperimentEvent]) -> dict[str, bool]:
    return {event.name: event.passed for event in events if isinstance(event, Check)}


def short_playback(device: BorrowedDevice) -> AsyncGenerator[ExperimentEvent]:
    return lab.playback(device, 0.4)


async def test_connection() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, lab.connection)
    started = events[0]
    assert isinstance(started, ExperimentStarted)
    assert (started.device_id, started.device_version) == ("test", "1.2.3")
    assert result(events) == ("passed", None)
    assert measured(events).keys() == {
        "ready_after",
        "connected_after",
        "identified_after",
        "slowest_heartbeat",
    }


@pytest.mark.parametrize("sound", ["tone", "silence"])
async def test_playback(sound: lab.Sound) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, lambda device: lab.playback(device, 0.4, sound))
        assert satellite.sounds == [pytest.approx(0.4)]
        audio = b"".join(e.payload or b"" for e in satellite.received if e.type == "audio-chunk")
        assert any(audio) == (sound == "tone")
    assert result(events) == ("passed", None)
    assert checks(events) == {"acknowledged_as_played": True}
    assert abs(measured(events)["acknowledged_after_end"]) < 0.1
    [listed] = [e for e in events if isinstance(e, MessageSeen) and e.message == "audio-chunk"]
    assert (listed.count, listed.audio_bytes) == (4, 0.4 * 48000)


async def test_playback_that_is_cut_fails_its_check() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True

        async def cut() -> None:
            await eventually(lambda: satellite.speaking)
            satellite._cut.set()

        async with asyncio.TaskGroup() as group:
            group.create_task(cut())
            events = await conduct(satellite, short_playback)
    assert result(events) == ("failed", None)
    assert [e.observed for e in events if isinstance(e, Check)] == ["cut"]


@pytest.mark.parametrize("seconds", [0.1, 61])
async def test_length_of_a_sound_is_limited(seconds: float) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            with pytest.raises(ValueError):
                lab.playback(device, seconds)


async def test_capture_measures_and_closes_the_microphone() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, lab.capture, Person(satellite, says=1, audio=1.2))
        assert satellite.count("transcript") == 1
    assert result(events) == ("passed", None)
    values = measured(events)
    assert (values["captured"], values["sample_rate"]) == (1.0, 16000)
    assert values["loudness"] == values["peak"] == pytest.approx(-90.3)


async def test_gap_is_measured_on_arrival_and_not_when_the_experiment_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pause = 0.3
    next_request = lab._Steps.next_request

    async def read_late(steps: lab._Steps, *arguments: Any) -> VoiceRequest:
        request = await next_request(steps, *arguments)
        await asyncio.sleep(2 * pause)  # Meanwhile, everything arrives and is queued.
        return request

    monkeypatch.setattr(lab._Steps, "next_request", read_late)

    class Hesitant(Person):
        async def react(self, action: ActionNeeded) -> None:
            if action.action == "say_wake_word":
                await satellite.wake()
                await satellite.send_audio(0.5)
                await asyncio.sleep(pause)
                await satellite.send_audio(0.5)

    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, lab.capture, Hesitant(satellite, says=1))
    assert result(events) == ("passed", None)
    assert measured(events)["largest_arrival_gap"] == pytest.approx(pause, abs=0.1)


async def test_empty_pieces_do_not_hide_a_gap_or_look_like_an_open_microphone() -> None:
    pause = 0.25

    class SendsEmptyPieces(Person):
        async def react(self, action: ActionNeeded) -> None:
            if action.action != "say_wake_word":
                return
            await satellite.wake()
            await satellite.send_audio(0)  # Before any audio.
            await satellite.send_audio(0.5)
            for _ in range(4):
                await asyncio.sleep(pause / 4)
                await satellite.send_audio(0)
            await satellite.send_audio(0.5)
            await eventually(lambda: satellite.count("transcript"))
            for _ in range(8):  # Longer than audio may be on its way.
                await satellite.send_audio(0)
                await asyncio.sleep(0.02)

    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, lab.capture, SendsEmptyPieces(satellite, says=1))
    assert result(events) == ("passed", None)
    values = measured(events)
    assert values["largest_arrival_gap"] == pytest.approx(pause, abs=0.08)
    assert values["pieces_after_closing"] == 0
    audio = [e for e in events if isinstance(e, MessageSeen) and e.message == "audio-chunk"]
    assert sum(message.count for message in audio) == 2


def test_arrival_gap_spans_other_messages() -> None:
    def audio(at: float, until: float, gap: float) -> DeviceMessage:
        return DeviceMessage(False, "audio-chunk", at, until, count=3, largest_gap=gap)

    ping = DeviceMessage(True, "ping", 2.1, 2.1)
    assert lab._largest_arrival_gap([]) == 0
    assert lab._largest_arrival_gap([audio(1, 2, 0.6), ping, audio(2.4, 3, 0.3)]) == 0.6
    assert lab._largest_arrival_gap([audio(1, 2, 0.1), ping, audio(2.4, 3, 0.3)]) == (
        pytest.approx(0.4)
    )


async def test_capture_fails_if_the_microphone_stays_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab, "_IN_FLIGHT_SECONDS", 0.05)
    async with running_satellite() as satellite:
        satellite.plays = True

        async def keep_sending() -> None:
            await eventually(lambda: satellite.count("transcript"))
            for _ in range(8):
                await satellite.send_audio(0.02)
                await asyncio.sleep(0.02)

        async with asyncio.TaskGroup() as group:
            group.create_task(keep_sending())
            events = await conduct(satellite, lab.capture, Person(satellite, says=1, audio=1.0))
    assert result(events) == ("failed", None)
    assert checks(events) == {"microphone_closed": False}
    assert measured(events)["pieces_after_closing"] > 1


async def test_interruption() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, lab.interruption, Person(satellite, says=2))
        assert satellite.sounds[0] < 1
    assert result(events) == ("passed", None)
    assert checks(events) == {"acknowledged_as_cut": True, "new_request": True}
    assert measured(events)["new_request_after_acknowledgement"] < 0.1


async def test_interruption_without_a_second_wake_word_fails() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, lab.interruption, Person(satellite, says=1))
    assert result(events) == ("failed", None)
    assert checks(events) == {"acknowledged_as_cut": False}


async def test_recovery() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, lab.recovery)
        assert satellite.sounds == [pytest.approx(1.4), pytest.approx(1)]
    assert result(events) == ("passed", None)
    assert checks(events) == {"first_sound_unconfirmed": True, "acknowledged_as_played": True}
    assert measured(events)["acknowledgements_during_boundary"] == 2
    assert measured(events)["boundary"] > 0.2


@pytest.mark.parametrize("experiment", [lab.capture, lab.interruption])
async def test_nobody_says_the_wake_word(experiment: Experiment) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, experiment)
    assert result(events) == ("error", "no_wake_word")


async def test_microphone_that_sends_nothing() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, lab.capture, Person(satellite, says=1))
    assert result(events) == ("error", "no_audio")


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        ("drop", "connection_lost"),
        ("stale", "out_of_step"),
        ("repeated", "out_of_step"),
        ("missing", "out_of_step"),
        ("request", "out_of_step"),
    ],
)
async def test_faults_during_a_sound(fault: str, error: str) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True

        async def disturb() -> None:
            await eventually(lambda: satellite.speaking and satellite.count("audio-stop") == 3)
            if fault == "drop":
                satellite.drop()
            elif fault == "missing":
                while not satellite._queue.empty():
                    satellite._queue.get_nowait()
            elif fault == "stale":  # Looks like an interruption until the real one arrives.
                await satellite.send(Event("played"))
            elif fault == "repeated":
                await eventually(lambda: not satellite.speaking)
                await satellite.send(Event("played"))
            else:
                await satellite.request_pipeline()

        async with asyncio.TaskGroup() as group:
            group.create_task(disturb())
            events = await conduct(satellite, short_playback)
    assert result(events) == ("error", error)
    assert "acknowledged_as_played" not in checks(events)


async def test_request_before_a_sound_is_unexpected() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True

        async def with_request(device: BorrowedDevice) -> AsyncGenerator[ExperimentEvent]:
            await device.ready()
            await satellite.wake()
            await device.next_request()
            async with aclosing(short_playback(device)) as events:
                async for event in events:
                    yield event

        events = await conduct(satellite, with_request)
    assert result(events) == ("error", "unexpected_request")


async def test_defect_is_logged_and_reported(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_: object) -> bytes:
        raise LookupError("a defect")

    monkeypatch.setattr(lab, "_sound", broken)
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, short_playback)
    assert result(events) == ("error", "internal_error")
    assert "a defect" in caplog.text


@pytest.mark.parametrize("reader", ["stops", "is slow"])
async def test_deadline_holds_for_a_consumer_that(reader: str) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(0.5)
            async with aclosing(lab.connection(device)) as events:
                received = [await anext(events), await anext(events)]
                if reader == "stops":
                    await asyncio.sleep(0.5)
                else:
                    while not device.ended:
                        received.append(await anext(events))
                        await asyncio.sleep(0.1)
                # Recovered and available, although the experiment has not ended.
                await connected(session)
                session.borrow(5).release()
                received += [event async for event in events]
            assert result(received) == ("error", "timeout")


@pytest.mark.parametrize("events_read", [0, 1, 2])
async def test_closing_an_experiment_ends_it(
    events_read: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    async with running_satellite() as satellite:
        satellite.plays = True
        async with voice_session(satellite) as (session, _):
            device = session.borrow(5)
            events = lab.recovery(device)
            for _ in range(events_read):
                await anext(events)
            await events.aclose()
            running = [str(task.get_coro()) for task in asyncio.all_tasks()]
            assert not any("Loan" in work or "lab" in work.split(" at ")[0] for work in running)
            device.release()
            await connected(session)
            # One for each sound, and one for each connection.
            stops = satellite.count("audio-start") + satellite.count("describe")
            assert satellite.count("audio-stop") == stops
    assert ("cancelled" in caplog.text) == (events_read > 0)


async def test_no_audio_in_events_or_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, lab.capture, Person(satellite, says=1, audio=1.2))

    def values(data: object) -> list[object]:
        if isinstance(data, dict):
            return [value for item in data.values() for value in values(item)]
        return [data]

    for event in events:
        for value in values(asdict(event)):
            assert value is None or isinstance(value, str | int | float)
            assert len(str(value)) < 60
    assert "\\x00" not in caplog.text


async def test_loudness_and_gaps_are_measured() -> None:
    meter = lab._Meter()
    meter.add(b"\x00\x40" * 160)  # Half of the full scale.
    meter.add(b"")
    assert meter.loudness == meter.peak_level == pytest.approx(-6.0, abs=0.1)
    assert meter.seconds == 0.01
    tone = lab._Meter()
    tone.add(lab._sound(1, "tone"))
    assert tone.peak_level == pytest.approx(-30, abs=0.1)


async def test_script_prints_the_same_events(capsys: pytest.CaptureFixture[str]) -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, short_playback)
        assert await device_lab.run(device_config(satellite.port), short_playback, repeat=2)
        printed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        await eventually(lambda: satellite.open_connections == 0)

    def shape(events: list[dict[str, object]]) -> list[object]:
        names = ("type", "name", "message", "action", "outcome")
        return [
            [e.get(name) for name in names] for e in events if e.get("message") not in _HEARTBEAT
        ]

    direct = shape([asdict(event) for event in events])
    assert shape(printed) == direct * 2


_HEARTBEAT = ("ping", "pong")


async def test_script_reports_a_device_that_is_not_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(device_lab, "_CONNECT_TIMEOUT", 0.5)
    async with running_satellite() as satellite:
        satellite.answer_describe = False
        with pytest.raises(SystemExit, match="may be serving another client"):
            await device_lab.run(device_config(satellite.port), short_playback)


def test_sound_has_the_requested_length() -> None:
    for seconds in (0.2, 1, 2.5):
        assert len(lab._sound(seconds, "tone")) == seconds * 48000
        assert lab._sound(seconds, "silence") == bytes(round(seconds * 48000))


# Listening


class Speaker(Person):
    """Says the wake word, pauses, and speaks. Then the microphone hears nothing."""

    def __init__(self, satellite: SimulatedSatellite, spoken: float = 0.4) -> None:
        super().__init__(satellite, says=1)
        self._spoken = spoken

    async def react(self, action: ActionNeeded) -> None:
        await self._satellite.wake()
        await self._satellite.send_audio(1.6)
        if self._spoken:
            await self._satellite.send_audio(self._spoken, sample=b"\x01\x10")
        for _ in range(60):
            await self._satellite.send_audio(0.1)


def tuned(detector: LoudnessDetector) -> VoiceTuning:
    return VoiceTuning(lambda: detector, frozenset({"en"}))


def hearing(detector: LoudnessDetector) -> Experiment:
    return lambda device: lab.listening(device, tuned(detector))


async def test_listening_reports_when_and_not_what() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, hearing(LoudnessDetector()), Speaker(satellite))
        assert satellite.count("transcript") == satellite.count("error") == 1
    assert result(events) == ("passed", None)
    values = measured(events)
    assert (values["speech_began"], values["speech_ended"]) == (1.6, 2.0)
    assert values["listened"] == pytest.approx(2.8)
    assert values["older_than_request"] > 1  # It all arrived at once.
    assert [e.observed for e in events if isinstance(e, Check)] == ["end_of_speech"]
    assert not any(isinstance(event, TranscriptSeen) for event in events)


async def test_listening_without_speech() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, hearing(LoudnessDetector()), Speaker(satellite, 0))
    assert result(events) == ("passed", None)
    assert [e.observed for e in events if isinstance(e, Check)] == ["no_speech"]
    assert "speech_began" not in measured(events)


async def test_listening_gives_up() -> None:
    async with running_satellite() as satellite:
        satellite.plays = True
        silent = Person(satellite, says=1)
        assert result(await conduct(satellite, hearing(LoudnessDetector()), silent)) == (
            "error",
            "no_audio",
        )
        broken = hearing(LoudnessDetector(fails=True))
        assert result(await conduct(satellite, broken, Speaker(satellite))) == (
            "error",
            "internal_error",
        )


def recognizing(stt: ScriptedSpeech) -> Experiment:
    return lambda device: lab.live_recognition(device, tuned(LoudnessDetector()), stt)


async def test_live_recognition_sends_only_speech(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    stt = ScriptedSpeech()
    stt.understood = "secret words"
    stt.language_probabilities = {"en": 0.6, "nl": 0.3}
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, recognizing(stt), Speaker(satellite))
        [recording] = stt.recordings
        assert b"\x01\x10" * 6400 in recording
        [transcript] = [event for event in events if isinstance(event, TranscriptSeen)]
        assert (transcript.text, transcript.live) == ("secret words", True)
        assert transcript.language_probabilities is not None
        assert transcript.language_probabilities.top == {"en": 0.6, "nl": 0.3}
        assert "secret" not in repr(events) + caplog.text

        # Whisper would invent a sentence, so it is not asked.
        events = await conduct(satellite, recognizing(stt), Speaker(satellite, 0))
        assert result(events) == ("passed", None)
        assert len(stt.recordings) == 1


async def test_live_recognition_with_a_failing_service() -> None:
    stt = ScriptedSpeech()
    stt.error = "unavailable"
    async with running_satellite() as satellite:
        satellite.plays = True
        events = await conduct(satellite, recognizing(stt), Speaker(satellite))
        assert satellite.count("error") == 1  # The device does not wait for an answer.
    assert result(events) == ("error", "unavailable")
