"""From a wake word to the spoken answer: the whole runtime with a simulated Donkey.

Speech services, detector and model are simulated. No recording leaves the process.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import pytest
from fixtures.detector import LoudnessDetector
from fixtures.inference import Pause, ScriptedProvider
from fixtures.satellite import SimulatedSatellite, device_config, eventually, running_satellite
from fixtures.speech_lab import ScriptedSpeech
from fixtures.voice import shorten_limits

from hic_svnt_nexus.core import runtime as module
from hic_svnt_nexus.core import speech as speech_module
from hic_svnt_nexus.core.config import Settings, VoiceConfig
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.devices.base import DeviceState
from hic_svnt_nexus.harness.context import ClientId, RunRequest
from hic_svnt_nexus.harness.events import RunCompleted, RunFailed
from hic_svnt_nexus.harness.inference import InferenceFinished, InferenceStarted, TextDelta


class Home:
    def __init__(
        self, runtime: NexusRuntime, satellite: SimulatedSatellite, speech: ScriptedSpeech
    ) -> None:
        self.runtime, self.satellite, self.speech = runtime, satellite, speech

    async def say(self, text: str) -> None:
        self.speech.understood = text
        await self.satellite.wake()
        await self.satellite.send_audio(0.8)
        await self.satellite.send_audio(1.5, sample=b"\x01\x10")
        for _ in range(10):
            await self.satellite.send_audio(0.1)


@asynccontextmanager
async def home(
    monkeypatch: pytest.MonkeyPatch,
    provider: ScriptedProvider | None = None,
    enabled: bool = True,
) -> AsyncGenerator[Home]:
    shorten_limits(monkeypatch)
    speech = ScriptedSpeech()
    speech.pieces = [b"\x00\x20" * 2400]  # 0.1 s
    monkeypatch.setattr(module, "check_voice", lambda _: None)
    monkeypatch.setattr(speech_module, "create_detector_factory", lambda _: LoudnessDetector)
    async with running_satellite() as satellite:
        satellite.plays = True
        settings = Settings(
            devices=(device_config(satellite.port),), voice=VoiceConfig(enabled=enabled)
        )
        monkeypatch.setattr(
            NexusRuntime,
            "speech_to_text",
            property(lambda _: speech, lambda *_: None),
            raising=False,
        )
        monkeypatch.setattr(
            NexusRuntime,
            "text_to_speech",
            property(lambda _: speech, lambda *_: None),
            raising=False,
        )
        runtime = NexusRuntime(settings)
        if provider is not None:
            engines = [runtime.agent] + ([runtime._voice._engine] if runtime._voice else [])
            for engine in engines:
                engine._provider = provider
        await runtime.start()
        try:
            await eventually(lambda: runtime.devices.statuses()[0].state is DeviceState.CONNECTED)
            yield Home(runtime, satellite, speech)
        finally:
            await runtime.stop()


async def test_wake_word_question_and_spoken_answer(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with home(monkeypatch) as nexus:
        for turn in (1, 2):
            await nexus.say("What time is it?")
            await eventually(lambda turn=turn: caplog.text.count("Voice turn on test") == turn)
        assert len(nexus.satellite.sounds) == 2
        assert nexus.satellite.count("transcript") == 2
        assert nexus.satellite.count("error") == 0
        assert nexus.satellite.connections == 1
        assert len(nexus.speech.recordings) == 2
    assert caplog.text.count("Voice turn on test: answered") == 2
    assert "playback=played" in caplog.text
    [text, _] = [text for text, _ in nexus.speech.requested]
    assert text.startswith("It is ")
    assert text not in caplog.text
    assert "What time" not in caplog.text
    assert "Runtime stopped" in caplog.text


async def test_failure_is_heard_unless_somebody_interrupts(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    async with home(monkeypatch) as nexus:
        nexus.speech.error = "unavailable"
        await nexus.say("What time is it?")
        await eventually(lambda: "failure_tone=played" in caplog.text)
        assert len(nexus.satellite.sounds) == 1
        assert nexus.satellite.count("error") == 0

        # A lost connection interrupts the next one, so nothing more is played.
        nexus.speech.error, nexus.speech.pause = None, Pause()
        await nexus.say("What time is it?")
        await asyncio.wait_for(nexus.speech.pause.entered.wait(), 3)
        await nexus.satellite.close()
        await eventually(lambda: "Voice turn on test: disconnected" in caplog.text)
        assert len(nexus.satellite.sounds) == 1

        history = nexus.runtime.device_history.latest("test")
        assert history is not None
        await eventually(
            lambda: (
                "PipelineRequested"
                in {event.type for event in nexus.runtime.device_history.latest("test") or ()}
            )
        )
        ended = [event.details for event in history if event.type == "VoiceTurnEnded"]
        assert [(event["outcome"], event["reason"]) for event in ended] == [
            ("disconnected", "request_closed"),
            ("failed", "unavailable"),
        ]
        assert "What time" not in repr(history) + caplog.text


async def test_disabled_voice_has_no_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    async with home(monkeypatch, enabled=False) as nexus:
        assert nexus.runtime._voice is None
        await nexus.say("What time is it?")
        await eventually(lambda: nexus.satellite.count("error") == 1)
        assert nexus.speech.recordings == []


async def test_shutdown_during_a_reply_tells_the_device(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    async with home(monkeypatch) as nexus:
        nexus.speech.pieces = [b"\x00\x20" * 24_000 * 20]
        await nexus.say("What time is it?")
        await eventually(lambda: nexus.satellite.count("audio-start") == 1)
        await nexus.runtime.stop()
        starts, stops = (nexus.satellite.count(f"audio-{name}") for name in ("start", "stop"))
        assert stops == starts + 1  # One more belongs to the beginning of the connection.
    assert "Voice turn on test: stopped" in caplog.text
    assert "incomplete" not in caplog.text


async def test_both_engines_share_everything_but_their_policy(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    provider = ScriptedProvider(
        InferenceStarted("test", "model"), TextDelta("Yes."), InferenceFinished("stop")
    )
    async with home(monkeypatch, provider) as nexus:
        runtime = nexus.runtime
        assert runtime._voice is not None
        text, voice = runtime.agent, runtime._voice._engine
        for shared in ("_router", "_skills", "_conversations", "_provider"):
            assert getattr(text, shared) is getattr(voice, shared)
        await nexus.say("Tell me a story")
        await eventually(lambda: "Voice turn on test: answered" in caplog.text)
        conversation = runtime._voice._devices["test"].conversation
        assert conversation is not None
        async with text.open_run(
            RunRequest(conversation, ClientId("browser"), "And then?")
        ) as events:
            async for _ in events:
                pass
    spoken, written = provider.requests
    assert spoken.options.max_output_tokens == 80
    assert "spoken aloud" in spoken.messages[0].content
    assert written.options.max_output_tokens == 1024
    assert "spoken aloud" not in written.messages[0].content
    assert [message.content for message in written.messages[1:3]] == ["Tell me a story", "Yes."]


async def test_browser_chat_works_during_a_voice_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    async with home(monkeypatch) as nexus:
        nexus.speech.pause = Pause()
        await nexus.say("What time is it?")
        await asyncio.wait_for(nexus.speech.pause.entered.wait(), 3)
        conversation = nexus.runtime.conversations.create()
        request = RunRequest(conversation, ClientId("browser"), "What time is it?")
        async with nexus.runtime.agent.open_run(request) as events:
            [*_, last] = [event async for event in events]
        assert isinstance(last, RunCompleted) and not isinstance(last, RunFailed)
        nexus.speech.pause.open.set()
        await eventually(lambda: len(nexus.satellite.sounds) == 1)
