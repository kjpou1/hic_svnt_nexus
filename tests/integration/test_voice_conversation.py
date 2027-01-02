"""From a wake word to the spoken answer: the whole runtime with a simulated Donkey.

Speech services, detector and model are simulated. No recording leaves the process.
"""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from fixtures.detector import LoudnessDetector
from fixtures.inference import Pause, RoundsProvider, ScriptedProvider
from fixtures.langsmith_server import KEY, langsmith_serving
from fixtures.satellite import SimulatedSatellite, device_config, eventually, running_satellite
from fixtures.speech_lab import ScriptedSpeech
from fixtures.voice import shorten_limits
from fixtures.workspace import owning
from httpx import ASGITransport, AsyncClient
from pydantic import HttpUrl

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core import runtime as module
from hic_svnt_nexus.core import speech as speech_module
from hic_svnt_nexus.core.config import (
    InferenceConfig,
    InferenceProfile,
    JsonlConfig,
    LangSmithConfig,
    LlmRoutingConfig,
    ObservabilityConfig,
    RoutingConfig,
    Settings,
    VoiceConfig,
)
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.devices.base import DeviceState
from hic_svnt_nexus.harness.context import ClientId, RunRequest
from hic_svnt_nexus.harness.events import RunCompleted, RunFailed
from hic_svnt_nexus.harness.inference import (
    InferenceFinished,
    InferenceStarted,
    TextDelta,
    ToolCall,
)
from hic_svnt_nexus.harness.tools.contract import Tool, ToolDefinition, ToolResult
from hic_svnt_nexus.observability.diagnostics import DiagnosticsPolicy
from hic_svnt_nexus.observability.turn_history import TurnFilter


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
    **options: Any,
) -> AsyncGenerator[Home]:
    shorten_limits(monkeypatch)
    speech = ScriptedSpeech()
    speech.pieces = [b"\x00\x20" * 2400]  # 0.1 s
    monkeypatch.setattr(module, "check_voice", lambda _: None)
    monkeypatch.setattr(speech_module, "create_detector_factory", lambda _: LoudnessDetector)
    async with running_satellite() as satellite, AsyncExitStack() as stack:
        # Released after the runtime has stopped.
        workspace = stack.enter_context(owning())
        satellite.plays = True
        settings = Settings(
            devices=(device_config(satellite.port),), voice=VoiceConfig(enabled=enabled), **options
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
        runtime = NexusRuntime(settings, workspace=workspace)
        if provider is not None:
            engines = [runtime.text_engine] + ([runtime._voice._engine] if runtime._voice else [])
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
    assert text.startswith("It's ")
    assert text not in caplog.text
    assert "What time" not in caplog.text
    assert "Runtime stopped" in caplog.text


class Tools:
    """What a person has permitted for agents."""

    def __init__(self, is_approved: bool = True) -> None:
        self.calls: list[str] = []
        self.is_approved = is_approved

    def has_tools(self, *, by_voice: bool = False) -> bool:
        return self.is_approved or not by_voice

    async def offer(self, *, by_voice: bool = False) -> list[Tool]:
        if not self.has_tools(by_voice=by_voice):
            return []
        # Also one that the page would never approve for the voice.
        return [
            PermittedTool("web__search", "Searches the web.", self.calls),
            PermittedTool("home__unlock", "Opens the door.", self.calls),
        ]


class PermittedTool:
    def __init__(self, name: str, description: str, calls: list[str]) -> None:
        self.definition = ToolDefinition(name, description, {"type": "object"})
        self._calls = calls

    async def execute(self, arguments: Mapping[str, object]) -> ToolResult:
        self._calls.append(self.definition.name)
        return ToolResult("secret page")


async def test_without_an_approval_of_its_own_the_voice_has_no_tools(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    provider = RoundsProvider(
        [InferenceStarted("test", "model"), TextDelta("I do not know."), InferenceFinished("stop")]
    )
    tools = Tools(is_approved=False)
    async with home(monkeypatch, provider) as nexus:
        nexus.runtime.agent_tools = tools
        await nexus.say("Has the bridge opened?")
        await eventually(lambda: "Voice turn on test: answered" in caplog.text)
        assert [text for text, _ in nexus.speech.requested] == ["I do not know."]
        # While the chat has them.
        assert await nexus.runtime._offer_agent_tools()
    [request] = provider.requests
    assert request.tools == ()
    assert "You have no tools" in request.messages[0].content
    assert tools.calls == []


@pytest.mark.parametrize("is_approved", [False, True])
async def test_the_router_of_the_voice_ignores_tools_that_only_the_chat_has(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, is_approved: bool
) -> None:
    caplog.set_level(logging.INFO)
    started, finished = InferenceStarted("test", "model"), InferenceFinished("stop")
    label = {"intent": "general_question", "language": "en", "arguments": {}}
    decision = [started, TextDelta(json.dumps(label)), finished]
    answer = [started, TextDelta("I do not know."), finished]
    provider = RoundsProvider(decision, answer, decision, answer)
    monkeypatch.setattr(module, "_create_provider", lambda *_: provider)
    profile = InferenceProfile(
        provider="ollama",
        adapter="ollama_native",
        base_url=HttpUrl("http://127.0.0.1:1"),
        model="model",
    )
    inference = InferenceConfig(enabled=True, active_profile="test", profiles={"test": profile})
    routing = RoutingConfig(llm=LlmRoutingConfig(enabled=True))
    async with home(monkeypatch, inference=inference, routing=routing) as nexus:
        nexus.runtime.agent_tools = Tools(is_approved)
        await nexus.say("Has the bridge opened?")
        await eventually(lambda: "Voice turn on test: answered" in caplog.text)
        request = RunRequest(
            nexus.runtime.conversations.create(), ClientId("http"), "Has the bridge opened?"
        )
        async with nexus.runtime.text_engine.open_run(request) as events:
            async for _ in events:
                pass
    by_voice, _, by_chat, _ = (request.messages[0].content for request in provider.requests)
    # How the router describes general questions if something can be looked up.
    assert ("searched for" in by_voice) is is_approved
    assert "searched for" in by_chat


async def test_a_spoken_question_can_search_the_web_and_use_no_other_tool(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    started, finished = InferenceStarted("test", "model"), InferenceFinished("stop")
    provider = RoundsProvider(
        [
            started,
            ToolCall("1", "web__search", {"query": "bridge"}),
            ToolCall("2", "home__unlock", {}),
            finished,
        ],
        [started, TextDelta("It opened on Monday."), finished],
    )
    tools = Tools()
    async with home(monkeypatch, provider) as nexus:
        nexus.runtime.agent_tools = tools
        await nexus.say("Has the bridge opened?")
        await eventually(lambda: "Voice turn on test: answered" in caplog.text)
        assert [text for text, _ in nexus.speech.requested] == [
            "Let me check.",
            "It opened on Monday.",
        ]
        assert len(nexus.satellite.sounds) == 2
        assert nexus.satellite.connections == 1
    assert tools.calls == ["web__search"]
    first, second = provider.requests
    assert [tool.name for tool in first.tools] == ["web__search"]
    assert second.tools == ()
    assert "your answer is spoken aloud" in first.messages[0].content
    assert "You have no tools" not in first.messages[0].content
    assert "Your answer is spoken aloud" in second.messages[-1].content
    assert "Source:" not in second.messages[-1].content
    assert "notice=played" in caplog.text
    assert "secret page" not in caplog.text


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


def _files(folder: Path) -> list[Path]:
    return list(folder.iterdir())


def _text(file: Path) -> str:
    return file.read_text(encoding="utf-8")


async def test_morning_failure_can_be_explained_in_the_evening(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Without any page or live trace. And what was said is nowhere else."""
    caplog.set_level(logging.DEBUG)
    records = ObservabilityConfig(jsonl=JsonlConfig(enabled=True))
    async with home(monkeypatch, observability=records) as nexus:
        await nexus.say("What time is it?")  # Not collected yet.
        await eventually(lambda: "Voice turn on test: answered" in caplog.text)
        nexus.runtime.diagnostics.configure(DiagnosticsPolicy(enabled=True))
        assert not nexus.runtime.voice_trace.state().active
        nexus.speech.language = "fr"
        await nexus.say("Quelle heure est-il ?")
        await eventually(lambda: "Voice turn on test: not_understood" in caplog.text)
        nexus.speech.language = "en"
        await nexus.say("What day is it?")
        await eventually(lambda: caplog.text.count("Voice turn on test: answered") == 2)
    [file] = _files(Path("data/voice-diagnostics"))
    lines = [json.loads(line) for line in _text(file).splitlines()]
    rejected, answered = (line for line in lines if line["kind"] == "turn")
    assert rejected["texts"] == {
        "transcript": "Quelle heure est-il ?",
        "detected_language": "fr",
    }
    assert rejected["turn"]["failure"] == "language_not_configured"
    assert rejected["turn"]["failure_tone"] == "played"
    assert rejected["turn"]["speech_share"] > 0
    assert answered["texts"]["submitted"] == "What day is it?"
    assert answered["texts"]["reply"] == nexus.speech.requested[-1][0]
    assert answered["turn"]["skill"] == "datetime"
    types = [line["type"] for line in lines if line["kind"] == "device_event"]
    assert types.count("PipelineRequested") == 2

    stored = _text(Path("data/requests.jsonl"))
    assert answered["turn"]["run_id"] in stored  # The two can be joined.
    for words in ("heure", "What day", answered["texts"]["reply"]):
        assert words not in stored + caplog.text


async def test_a_request_leads_to_its_voice_turn_without_what_was_said(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """As the page does it: the list of requests, and then the turn of one of them."""
    caplog.set_level(logging.INFO)
    observability = ObservabilityConfig(jsonl=JsonlConfig(enabled=True))
    provider = ScriptedProvider(
        InferenceStarted("test", "model"),
        TextDelta("Walnut reply marker."),
        InferenceFinished("stop"),
    )
    async with home(monkeypatch, provider, observability=observability) as nexus:
        nexus.runtime.diagnostics.configure(DiagnosticsPolicy(enabled=True, inference=True))
        app = create_app(nexus.runtime.settings, workspace=nexus.runtime.workspace)
        app.state.runtime = nexus.runtime
        transport = ASGITransport(app, client=("127.0.0.1", 1234))
        async with AsyncClient(transport=transport, base_url="http://localhost:8000") as http:
            conversation = (await http.post("/api/conversations")).json()["id"]
            written = {"text": "Tell me the zebra question marker"}
            await http.post(f"/api/conversations/{conversation}/messages", json=written)
            for number, text in enumerate(("Tell me about penguins", "What day is it?"), 1):
                await nexus.say(text)
                await eventually(
                    lambda number=number: caplog.text.count("Voice turn on test:") == number
                )
            await eventually(lambda: _text(Path("data/requests.jsonl")).count("\n") == 3)
            activity = await http.get("/api/activity")
            skill, spoken, browser = [item["record"] for item in activity.json()["requests"]]
            turns = [
                await http.get("/api/voice/turns", params={"run": record["run_id"]})
                for record in (skill, spoken, browser)
            ]
    assert browser["response"] == spoken["response"] == skill["response"] == "answered"
    assert skill["model_call"] is None
    assert spoken["model_call"]["measured_by_nexus"]["delivery_seconds"] is not None
    assert browser["measured_by_nexus"]["conversation_held_seconds"] is not None
    for record, answer in zip((skill, spoken), turns, strict=False):
        [turn] = answer.json()["turns"]
        assert turn["record"]["run_id"] == record["run_id"]
        assert turn["record"]["outcome"] == "answered"
        assert answer.headers["cache-control"] == "no-store"
    # Written in the browser, so there is no turn. That is an answer, and no error.
    assert (turns[2].status_code, turns[2].json()["matching"]) == (200, 0)
    for answer in (activity, *turns):
        for private in ("zebra", "penguin", "Walnut", "What day", "transcript", "submitted"):
            assert private not in answer.text


async def test_what_is_said_reaches_neither_request_records_nor_langsmith(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The whole way of the data, with every destination on and the real LangSmith SDK."""
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    observability = ObservabilityConfig(
        jsonl=JsonlConfig(enabled=True), langsmith=LangSmithConfig(enabled=True)
    )
    provider = ScriptedProvider(
        InferenceStarted("test", "model"),
        TextDelta("Walnut reply marker."),
        InferenceFinished("stop"),
    )
    said = {
        "answered by a model": "Tell me the zebra question marker",
        "answered by a skill": "What day is it?",
        "rejected": "Bonjour giraffe marker",
        "failed in synthesis": "Tell me the penguin question marker",
    }
    broken = ScriptedSpeech()
    broken.error = "unavailable"
    with langsmith_serving(monkeypatch) as service:
        async with home(monkeypatch, provider, observability=observability) as nexus:
            diagnostics = nexus.runtime.diagnostics
            diagnostics.configure(DiagnosticsPolicy(enabled=True))
            nexus.runtime.voice_trace.start()
            for number, (case, text) in enumerate(said.items(), 1):
                nexus.speech.language = "fr" if case == "rejected" else "en"
                if case == "failed in synthesis":
                    assert nexus.runtime._voice is not None
                    nexus.runtime._voice._tts = broken
                await nexus.say(text)
                await eventually(
                    lambda number=number: caplog.text.count("Voice turn on test:") == number
                )
            listed = await diagnostics.search(TurnFilter())
            details = [await diagnostics.find(turn.record.turn_id) for turn in listed.turns]
        requests, bodies = _text(Path("data/requests.jsonl")), service.bodies
        sent = b"".join(bodies).decode() + "".join(map(str, service.headers)) + repr(service.runs)

    # The store has everything, so there was something that could have leaked.
    texts = [detail.turn.texts for detail in reversed(details) if detail]
    assert [text["transcript"] for text in texts] == list(said.values())
    assert texts[0]["reply"] == "Walnut reply marker."
    assert listed.turns[0].record.failed_stage == "tts"
    # And both destinations got every request that reached the harness.
    runs = [turn.record.run_id for turn in listed.turns if turn.record.run_id]
    assert len(runs) == 3
    assert len(service.named("request")) == 3
    for run_id in runs:
        assert run_id in requests
        assert run_id in sent.replace("-", "")

    private = {word for text in texts for name, word in text.items() if name != "detected_language"}
    private |= {"zebra", "giraffe", "penguin", "Walnut"}
    for destination in (requests, sent, caplog.text, repr(listed)):
        for words in private:
            assert words not in destination
    for turn in listed.turns:
        # Not even which voice turns there were.
        assert turn.record.turn_id not in requests + sent


async def test_unsupported_request_is_no_success_in_the_comparison(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Without inference, the Donkey says that it cannot help. That is no answer."""
    caplog.set_level(logging.INFO)
    monkeypatch.chdir(tmp_path)
    async with home(monkeypatch) as nexus:
        diagnostics = nexus.runtime.diagnostics
        diagnostics.configure(DiagnosticsPolicy(enabled=True))
        for turn, text in enumerate(("Tell me a story", "What time is it?"), 1):
            await nexus.say(text)
            await eventually(lambda turn=turn: caplog.text.count("Voice turn on test") == turn)
        listed = await diagnostics.search(TurnFilter())
        played = await diagnostics.search(TurnFilter(outcome="played"))
        unanswered = await diagnostics.search(TurnFilter(outcome="unanswered"))
    assert len(nexus.satellite.sounds) == 2
    assert nexus.speech.requested[0] == ("Sorry, I can't help with that yet.", "en")
    assert [turn.record.playback for turn in listed.turns] == ["played", "played"]
    [summary] = listed.configurations
    assert summary.turns == 2
    assert (summary.generated, summary.synthesized, summary.playback_confirmed) == (1, 1, 1)
    assert summary.reasons == {"unsupported": 1}
    assert [turn.record.skill for turn in played.turns] == ["datetime"]
    assert [turn.record.failure for turn in unanswered.turns] == ["unsupported"]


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
        text, voice = runtime.text_engine, runtime._voice._engine
        for shared in ("_skills", "_conversations", "_provider"):
            assert getattr(text, shared) is getattr(voice, shared)
        # A spoken answer has less time.
        assert text._tool_access and voice._tool_access
        assert voice._tool_access.limits.seconds < text._tool_access.limits.seconds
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
        async with nexus.runtime.text_engine.open_run(request) as events:
            [*_, last] = [event async for event in events]
        assert isinstance(last, RunCompleted) and not isinstance(last, RunFailed)
        nexus.speech.pause.open.set()
        await eventually(lambda: len(nexus.satellite.sounds) == 1)
