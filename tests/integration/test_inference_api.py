"""Model answers through the running application, over real sockets.

Everything between the client and the scripted service is the application's own code.
"""

import asyncio
import json
import logging
import os
import socket
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fixtures.inference import Pause
from fixtures.langsmith_server import KEY, langsmith_serving
from fixtures.ollama_server import OllamaServer, ollama_serving
from fixtures.satellite import device_config, eventually, running_satellite
from fixtures.server import serving
from fixtures.tasks import running
from fixtures.workspace import owning
from httpx import AsyncClient

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import (
    BackendConfig,
    DeviceConfig,
    InferenceDiagnosticsConfig,
    JsonlConfig,
    LangSmithConfig,
    LlmRoutingConfig,
    ObservabilityConfig,
    RoutingConfig,
    Settings,
)
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.context import ConversationBusyError, ConversationId, Turn
from hic_svnt_nexus.harness.records import RequestRecord, RunRecord
from hic_svnt_nexus.inference.client import IsolatedConnections

ENDLESS = 10_000_000
# Every escaped character takes six bytes on its way to the client, and two before.
LARGE = "\u00e9" * 400_000


@dataclass
class Nexus:
    client: AsyncClient
    runtime: NexusRuntime
    ollama: OllamaServer

    async def create(self) -> str:
        return (await self.client.post("/api/conversations")).json()["id"]

    async def ask(self, conversation: str, text: str = "Tell me a joke") -> list[dict[str, Any]]:
        response = await self.client.post(
            f"/api/conversations/{conversation}/messages", json={"text": text}
        )
        assert response.status_code == 200
        return [json.loads(line) for line in response.text.splitlines()]

    def history(self, conversation: str) -> tuple[Turn, ...] | None:
        """The committed turns, or ``None`` while a run owns the conversation."""
        try:
            lease = self.runtime.conversations.claim(ConversationId(conversation))
        except ConversationBusyError:
            return None
        lease.release()
        return lease.history

    def record_runs(self) -> list[RequestRecord]:
        """Collect records from now on, instead of logging them."""
        records: list[RequestRecord] = []
        self.runtime.text_engine._observer = records.append
        return records

    @property
    def open_transports(self) -> int:
        client = self.runtime._inference_client
        assert client is not None
        assert isinstance(client._transport, IsolatedConnections)
        return len(client._transport._open)

    async def nothing_is_held(self, conversation: str) -> None:
        await eventually(lambda: self.history(conversation) is not None)
        await eventually(lambda: self.open_transports == 0)
        await eventually(lambda: self.ollama.open_connections == 0)

    def connect(self, conversation: str) -> socket.socket:
        """Send a message over a plain socket, which reads only when told to."""
        connection = socket.socket()
        # Small, so that less has to be sent before a client that does not read matters.
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        connection.connect(("127.0.0.1", self.client.base_url.port))
        connection.setblocking(False)
        body = b'{"text":"Tell me a joke"}'
        connection.sendall(
            b"POST /api/conversations/%s/messages HTTP/1.1\r\nHost: localhost\r\n"
            b"Content-Type: application/json\r\nContent-Length: %d\r\n\r\n%s"
            % (conversation.encode(), len(body), body)
        )
        return connection


@asynccontextmanager
async def running_nexus(
    ollama: OllamaServer,
    *,
    send_timeout: float = 30,
    devices: tuple[DeviceConfig, ...] = (),
    records: Path | None = None,
    export: bool = False,
    routing: bool = False,
    inspection: bool = False,
    **limits: object,
) -> AsyncGenerator[Nexus]:
    async with ollama_serving(ollama):
        settings = Settings(
            backend=BackendConfig(send_timeout=send_timeout),
            devices=devices,
            inference=ollama.settings(**limits),
            routing=RoutingConfig(llm=LlmRoutingConfig(enabled=routing)),
            observability=ObservabilityConfig(
                jsonl=JsonlConfig(enabled=records is not None),
                langsmith=LangSmithConfig(enabled=export),
                inference_diagnostics=InferenceDiagnosticsConfig(enabled=inspection),
            ),
        )
        with owning(records.parent if records else Path("data")) as workspace:
            app = create_app(settings, workspace=workspace)
            async with serving(app) as url, AsyncClient(base_url=url, trust_env=False) as client:
                yield Nexus(client, app.state.runtime, ollama)


def types(events: list[dict[str, Any]]) -> list[str]:
    return [event["type"] for event in events]


async def test_text_arrives_while_the_model_is_still_answering() -> None:
    pause = Pause()
    async with running_nexus(OllamaServer("One", pause, " two")) as nexus:
        conversation = await nexus.create()
        async with nexus.client.stream(
            "POST", f"/api/conversations/{conversation}/messages", json={"text": "Count"}
        ) as response:
            lines = response.aiter_lines()
            events = [json.loads(await anext(lines)) for _ in range(3)]
            assert types(events) == ["run_started", "model_started", "answer_delta"]
            assert events[1]["model"] == "scripted"
            assert events[2]["text"] == "One"
            busy = f"/api/conversations/{conversation}/messages"
            assert (await nexus.client.post(busy, json={"text": "x"})).status_code == 409
            pause.open.set()
            events = [json.loads(line) async for line in lines]
        assert types(events) == ["answer_delta", "run_completed"]
        assert events[-1]["response"] == {
            "text": "One two",
            "outcome": "answered",
            "skill": None,
            "language": None,
        }
        assert nexus.history(conversation) == (Turn("Count", "One two"),)
        await nexus.nothing_is_held(conversation)


async def test_request_has_the_configured_input_and_committed_history() -> None:
    async with running_nexus(OllamaServer("Hello")) as nexus:
        conversation = await nexus.create()
        await nexus.ask(conversation, "What day is it?")
        assert nexus.ollama.requests == []
        nexus.ollama.reason = "length"
        assert (await nexus.ask(conversation, "cut off"))[-1]["code"] == "answer_truncated"
        nexus.ollama.reason = "stop"
        await nexus.ask(conversation, "again")
        sent = nexus.ollama.requests[-1]
        roles = [message["role"] for message in sent["messages"]]
        assert roles == ["system", "user", "assistant", "user"]
        assert sent["messages"][0]["content"] == nexus.runtime.settings.inference.system_prompt
        assert sent["messages"][1]["content"] == "What day is it?"
        assert sent["messages"][-1]["content"] == "again"
        assert sent["options"] == {"num_predict": 1024}


async def test_busy_model_affects_neither_skills_nor_devices() -> None:
    pause = Pause()
    async with running_satellite() as satellite:
        devices = (device_config(satellite.port),)
        async with running_nexus(OllamaServer("a", pause), devices=devices) as nexus:
            first, second = await nexus.create(), await nexus.create()
            async with running(nexus.ask(first), pause.entered) as answer:
                failed = (await nexus.ask(second))[-1]
                assert (failed["type"], failed["code"]) == ("run_failed", "model_busy")
                assert nexus.history(second) == ()
                assert (await nexus.ask(second, "What time is it?"))[-1]["type"] == "run_completed"
                await eventually(lambda: satellite.count("ping") >= 1)
                pings = satellite.count("ping")
                await eventually(lambda: satellite.count("ping") > pings)
                assert satellite.connections == 1

                pause.open.set()
                assert (await answer)[-1]["type"] == "run_completed"
            assert len(nexus.ollama.requests) == 1


async def test_unreachable_service_leaves_skills_available() -> None:
    ollama = OllamaServer()
    async with ollama_serving(ollama):
        inference = ollama.settings()
    app = create_app(Settings(inference=inference))
    async with serving(app) as url, AsyncClient(base_url=url, trust_env=False) as client:
        nexus = Nexus(client, app.state.runtime, ollama)
        conversation = await nexus.create()
        assert (await nexus.ask(conversation))[-1]["code"] == "model_unavailable"
        assert (await nexus.ask(conversation, "What time is it?"))[-1]["type"] == "run_completed"
        await nexus.nothing_is_held(conversation)


# Clients that do not read, or go away


async def test_client_that_stops_reading_loses_its_run_before_the_commit(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    ollama = OllamaServer("some text ", repeat=ENDLESS)
    async with running_nexus(ollama, send_timeout=0.3) as nexus:
        conversation = await nexus.create()
        with nexus.connect(conversation):
            await eventually(lambda: ollama.open_connections == 1)
            assert nexus.history(conversation) is None
            await nexus.nothing_is_held(conversation)
            assert nexus.history(conversation) == ()
            await eventually(lambda: "result=cancelled" in caplog.text)
            assert "accepted no data for 0.3 s" in caplog.text

            # The only place is free again, although the client is still connected.
            ollama.repeat = 1
            assert (await nexus.ask(conversation))[-1]["type"] == "run_completed"


async def test_run_stays_completed_if_the_client_does_not_accept_the_last_event(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    # The single delta fills the buffers. It is accepted, but nothing after it.
    async with running_nexus(OllamaServer(LARGE), send_timeout=0.5) as nexus:
        conversation = await nexus.create()
        with nexus.connect(conversation):
            await eventually(lambda: bool(nexus.history(conversation)))
            assert "accepted no data" not in caplog.text
            await eventually(lambda: "accepted no data" in caplog.text)
            await nexus.nothing_is_held(conversation)
        assert nexus.history(conversation) == (Turn("Tell me a joke", LARGE),)
        await eventually(lambda: "run_completed after" in caplog.text)


async def test_records_of_clients_that_stop_reading() -> None:
    ollama = OllamaServer("some text ", repeat=ENDLESS)
    async with running_nexus(ollama, send_timeout=0.5) as nexus:
        records = nexus.record_runs()
        # The first is closed by another task than the one that ran it; see EXP-008.
        with nexus.connect(await nexus.create()):
            await eventually(lambda: len(records) == 1)
        ollama.pieces, ollama.repeat = (LARGE,), 1
        with nexus.connect(await nexus.create()):
            await eventually(lambda: len(records) == 2)
        await nexus.ask(await nexus.create())
        await eventually(lambda: len(records) == 3)
    before, after, read = records
    assert isinstance(before, RunRecord)
    assert isinstance(after, RunRecord)
    assert isinstance(read, RunRecord)
    assert before.model_call is not None
    assert (before.outcome, before.model_call.outcome) == ("cancelled", "cancelled")
    assert before.model_call.delivery_seconds >= 0.4
    assert (after.outcome, after.terminal_event_consumed) == ("completed", False)
    assert after.conversation_held_seconds is not None
    assert after.conversation_held_seconds < after.seconds
    assert (read.outcome, read.terminal_event_consumed) == ("completed", True)


async def test_client_that_reads_slowly_gets_the_whole_answer() -> None:
    async with running_nexus(OllamaServer(LARGE), send_timeout=10) as nexus:
        conversation = await nexus.create()
        received = bytearray()
        with nexus.connect(conversation) as connection:
            loop = asyncio.get_running_loop()
            async with asyncio.timeout(20):
                while b"0\r\n\r\n" not in received[-10:]:
                    received += await loop.sock_recv(connection, 100_000)
                    await asyncio.sleep(0.002)
        assert b'"run_completed"' in received[-200:]
        assert nexus.history(conversation) == (Turn("Tell me a joke", LARGE),)


@pytest.mark.parametrize("phase", ["before the headers", "silent", "streaming"])
async def test_disconnects_leave_nothing_behind(phase: str) -> None:
    pause = Pause()
    ollama = {
        "before the headers": OllamaServer("a", headers=pause),
        "silent": OllamaServer("a", pause),
        "streaming": OllamaServer("some text ", repeat=ENDLESS),
    }[phase]
    async with running_nexus(ollama) as nexus:
        conversation = await nexus.create()
        for count in range(1, 31):
            with nexus.connect(conversation):
                await eventually(lambda count=count: len(ollama.requests) == count)
                await asyncio.sleep(0.001 * (count % 5))
            await nexus.nothing_is_held(conversation)
        assert nexus.history(conversation) == ()

        pause.open.set()
        ollama.repeat = 1
        assert (await nexus.ask(conversation))[-1]["type"] == "run_completed"


async def test_shutdown_does_not_wait_for_a_client_that_does_not_read() -> None:
    ollama = OllamaServer("some text ", repeat=ENDLESS)
    async with running_nexus(ollama) as nexus:
        conversation = await nexus.create()
        connection = nexus.connect(conversation)
        await eventually(lambda: ollama.open_connections == 1)
        leaving = time.monotonic()
    # The server allows a second for unfinished requests; see fixtures/server.py.
    assert time.monotonic() - leaving < 5
    assert nexus.history(conversation) == ()
    assert nexus.open_transports == 0
    connection.close()


# Stored records


async def test_each_request_is_stored_once(tmp_path: Path) -> None:
    path = tmp_path / "requests.jsonl"
    async with running_nexus(OllamaServer("Hello"), records=path) as nexus:
        conversation = await nexus.create()
        await nexus.ask(conversation)
        await nexus.ask(conversation, "What time is it?")
        nexus.ollama.reason = "length"
        await nexus.ask(conversation, "cut off")
        messages = "/api/conversations/private-words/messages"
        assert (await nexus.client.post(messages, json={"text": "x"})).status_code == 404
    # Read after the shutdown, which stores what is waiting.
    text = path.read_text(encoding="utf-8")
    answer, skill, truncated, refused = [json.loads(line) for line in text.splitlines()]
    assert (answer["outcome"], answer["model_call"]["model"]) == ("completed", "scripted")
    assert answer["model_call"]["measured_by_nexus"]["history_turns_sent"] == 0
    assert skill["measured_by_nexus"]["skill"]["name"] == "datetime"
    for record, outcome, then in (
        (answer, "no_match", "chain_ended"),
        (skill, "selected", "stopped_selected"),
    ):
        route = record["measured_by_nexus"]["route"]
        [attempt] = route["attempts"]
        assert 0 <= attempt.pop("seconds") <= route["seconds"]
        assert attempt == {
            "router": "phrases",
            "outcome": outcome,
            "then": then,
            "model_call": None,
            "offered": [],
            "reason": None,
        }
        assert route["outcome"] == outcome
    assert (truncated["outcome"], truncated["failure"]) == ("failed", "answer_truncated")
    assert truncated["model_call"]["measured_by_nexus"]["history_turns_sent"] == 2
    assert truncated["model_call"]["reported_by_service"]["reason"] == "length"
    assert (refused["kind"], refused["reason"]) == ("refused_request", "conversation_not_found")
    assert "unrecognized" not in text
    for private in ("Hello", "joke", "What time", "cut off", "private-words"):
        assert private not in text


async def test_model_routes_only_if_it_is_turned_on(tmp_path: Path) -> None:
    path = tmp_path / "requests.jsonl"
    ollama = OllamaServer('{"intent":"datetime","language":"it","arguments":{"query":"time"}}')
    async with running_nexus(ollama, records=path, routing=True) as nexus:
        events = await nexus.ask(await nexus.create(), "Che ora sono?")
        assert types(events) == ["run_started", "skill_started", "skill_finished", "run_completed"]
        assert events[-1]["response"]["text"].startswith("Sono le")
        [sent] = ollama.requests
        assert sent["messages"][-1] == {"role": "user", "content": "Che ora sono?"}
        assert sent["format"]["anyOf"]
        assert (sent["options"]["temperature"], sent["options"]["presence_penalty"]) == (0, 0)
        activity = (await nexus.client.get("/api/activity")).json()
        # Without an answer of the model, the totals have none of its tokens.
        assert activity["summary"]["input"]["tokens"] is None
    [line] = path.read_text(encoding="utf-8").splitlines()
    stored = json.loads(line)
    assert stored["model_call"] is None
    phrases, asked = stored["measured_by_nexus"]["route"]["attempts"]
    assert phrases["model_call"] is None
    assert (asked["router"], asked["outcome"]) == ("llm", "selected")
    assert asked["model_call"]["model"] == "scripted"
    assert asked["model_call"]["prompt"]["name"] == "routing"
    assert "Che ora" not in line
    assert "unrecognized" not in line

    ollama = OllamaServer("Hello")
    async with running_nexus(ollama) as nexus:
        await nexus.ask(await nexus.create(), "Che ora sono?")
        [sent] = ollama.requests
        assert "format" not in sent
        assert "presence_penalty" not in sent["options"]


async def inspected(nexus: Nexus, run_id: str) -> dict[str, Any]:
    await nexus.runtime.diagnostics.settle()
    response = await nexus.client.get(f"/api/inference/runs/{run_id}")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    return response.json()


async def test_each_call_can_be_inspected_exactly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """What the service received is what is shown, and it is nowhere else."""
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    path = tmp_path / "requests.jsonl"
    # No skill fits, so the conversation answers. The scripted model says the same again.
    ollama = OllamaServer(' {"intent":\n"general_question",', ' "language":null,"arguments":{}} ')
    with langsmith_serving(monkeypatch) as service:
        async with running_nexus(
            ollama, records=path, routing=True, inspection=True, export=True
        ) as nexus:
            conversation = await nexus.create()
            events = await nexus.ask(conversation, "Erzähl  mir vom Kürbis")
            detail = await inspected(nexus, events[0]["run_id"])
            routing, answer = detail["calls"]
            assert [routing["purpose"], answer["purpose"]] == ["routing", "conversation"]
            assert [c["submitted"].encode() for c in detail["calls"]] == ollama.bodies
            assert {c["answer"] for c in detail["calls"]} == {"".join(map(str, ollama.pieces))}
            [decision] = detail["decisions"]
            assert decision["call_id"] == routing["call_id"]
            assert (decision["outcome"], decision["skill"]) == ("no_match", None)
            assert decision["reason"] is None
            assert [skill["name"] for skill in decision["declared"]] == [
                "datetime",
                "date_calculation",
                "time_difference",
                "translation",
            ]
            assert detail["contains_conversation_text"] is True
            assert detail["turn"] is None
            # A second request has its own calls, with the first one as history.
            events = await nexus.ask(conversation, "Weiter")
            second = await inspected(nexus, events[0]["run_id"])
            assert [c["submitted"].encode() for c in second["calls"]] == ollama.bodies[2:]
            assert "Kürbis" in second["calls"][1]["submitted"]
        sent = json.dumps(service.runs, ensure_ascii=False)
        assert service.named("request")
    [first, _] = path.read_text(encoding="utf-8").splitlines()
    assert routing["call_id"] in first  # The two can be joined.
    for words in ("Kürbis", "general_question"):
        assert words not in path.read_text(encoding="utf-8") + caplog.text
        assert words not in sent


async def test_interrupted_call_can_be_inspected() -> None:
    pause = Pause()
    async with running_nexus(OllamaServer("Unfinis", pause), inspection=True) as nexus:
        conversation = await nexus.create()
        async with nexus.client.stream(
            "POST", f"/api/conversations/{conversation}/messages", json={"text": "Count"}
        ) as response:
            lines = response.aiter_lines()
            run_id = json.loads(await anext(lines))["run_id"]
            while json.loads(await anext(lines))["type"] != "answer_delta":
                pass
        await nexus.nothing_is_held(conversation)
        [call] = (await inspected(nexus, run_id))["calls"]
        assert (call["answer"], call["measurements"]["outcome"]) == ("Unfinis", "cancelled")
        assert call["submitted"].encode() == nexus.ollama.bodies[0]


async def test_nothing_is_kept_unless_it_is_turned_on() -> None:
    async with running_nexus(OllamaServer("Hello")) as nexus:
        events = await nexus.ask(await nexus.create())
        url = f"/api/inference/runs/{events[0]['run_id']}"
        assert (await nexus.client.get(url)).status_code == 404
        assert nexus.runtime.diagnostics.status().used_bytes == 0
        other = {"Origin": "https://example.org"}
        assert (await nexus.client.get(url, headers=other)).status_code == 403
        assert (await nexus.client.get("/api/inference/runs/x")).status_code == 422


async def test_nexus_works_without_a_usable_disk(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocked = tmp_path / "file"
    blocked.write_text("")
    async with running_nexus(OllamaServer("Hello"), records=blocked / "x.jsonl") as nexus:
        conversation = await nexus.create()
        for _ in range(3):
            assert (await nexus.ask(conversation))[-1]["type"] == "run_completed"
        await nexus.nothing_is_held(conversation)
    assert caplog.text.count("Storing request records failed: NotADirectoryError") == 1
    assert "3 could not be written" in caplog.text


async def test_overlapping_requests_become_separate_traces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One request, and then four at once, as in the demonstration with LangSmith."""
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    path = tmp_path / "requests.jsonl"
    ollama = OllamaServer("Hello")
    with langsmith_serving(monkeypatch) as service:
        async with running_nexus(
            ollama, records=path, export=True, max_concurrent_generations=4
        ) as nexus:
            await nexus.ask(await nexus.create(), "private words")
            pause = Pause()
            ollama.pieces = ("Hello", pause)
            conversations = [await nexus.create() for _ in range(4)]
            async with asyncio.TaskGroup() as group:
                for conversation in conversations:
                    group.create_task(nexus.ask(conversation, "private words"))
                await eventually(lambda: len(ollama.requests) == 5)
                pause.open.set()
        roots = service.named("request")
        models = service.named("scripted")
    stored = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(roots) == len(models) == len(stored) == 5
    # The file and LangSmith hold the same requests.
    assert [root["id"].replace("-", "") for root in roots] == [run["run_id"] for run in stored]
    assert {model["parent_run_id"] for model in models} == {root["id"] for root in roots}
    assert len({root["extra"]["metadata"]["thread_id"] for root in roots}) == 5
    single, *overlapping = models
    assert single["end_time"] < min(model["start_time"] for model in overlapping)
    assert max(model["start_time"] for model in overlapping) < min(
        model["end_time"] for model in overlapping
    )
    for body in service.bodies:
        assert b"private words" not in body
        assert b"Hello" not in body


async def test_nexus_works_while_langsmith_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    with langsmith_serving(monkeypatch) as service:
        service.status = 500
        async with running_nexus(OllamaServer("Hello"), export=True) as nexus:
            conversation = await nexus.create()
            for _ in range(3):
                assert (await nexus.ask(conversation))[-1]["type"] == "run_completed"
            await nexus.nothing_is_held(conversation)
    assert caplog.text.count("Storing request records in LangSmith failed") == 1
    assert KEY not in caplog.text


async def test_nothing_is_stored_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    async with running_nexus(OllamaServer("Hello")) as nexus:
        await nexus.ask(await nexus.create())
    assert os.listdir() == []


async def test_cost_of_the_profile_is_stored_and_stays_on_this_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    path = tmp_path / "requests.jsonl"
    with langsmith_serving(monkeypatch) as service:
        for cost in ({"basis": "zero_metered"}, None):
            async with running_nexus(
                OllamaServer("Hello"), records=path, export=True, cost=cost
            ) as nexus:
                await nexus.ask(await nexus.create())
                answer = (await nexus.client.get("/api/activity")).json()
        [*models] = service.named("scripted")
    # A change of the configuration does not change what was recorded before.
    stored = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [run["model_call"]["cost"]["basis"] for run in stored] == ["zero_metered", "unknown"]
    assert answer["summary"]["usage"]["cost"]["zero_metered_model_calls"] == 1
    assert len(models) == 2
    assert "zero_metered" not in json.dumps(models, default=str)
