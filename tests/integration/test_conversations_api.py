"""Conversation API over real sockets.

httpx's in-process transport buffers responses, so it can show neither
streaming nor disconnects.
"""

import asyncio
import json
import re
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import pytest
import uvicorn
from fixtures.satellite import device_config, eventually, running_satellite
from httpx import AsyncClient, RemoteProtocolError, Response

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import AssistantConfig, Settings
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.context import ConversationBusyError, ConversationId, RunContext, Turn
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.skill import SkillCall, SkillResult
from hic_svnt_nexus.skills.registry import SkillRegistry


@asynccontextmanager
async def listening(settings: Settings) -> AsyncGenerator[tuple[str, NexusRuntime]]:
    """Serve on a free port; leaving shuts the server down."""
    app = create_app(settings)
    server = uvicorn.Server(
        uvicorn.Config(app, port=0, log_config=None, timeout_graceful_shutdown=1)
    )
    task = asyncio.create_task(server.serve())
    try:
        await eventually(lambda: server.started or task.done())
        port = server.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}", app.state.runtime
    finally:
        server.should_exit = True
        await task


@asynccontextmanager
async def running_server(
    settings: Settings | None = None,
) -> AsyncGenerator[tuple[AsyncClient, NexusRuntime]]:
    """Serve with a client, which disconnects before the server shuts down."""
    async with (
        listening(settings or Settings()) as (url, runtime),
        AsyncClient(base_url=url) as client,
    ):
        yield client, runtime


class GatedSkill:
    """Replies once ``open`` is set."""

    name = "gated"
    description = "Test skill."

    def __init__(self) -> None:
        self.open = asyncio.Event()
        self.entered = asyncio.Event()
        self.cancelled = asyncio.Event()

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        self.entered.set()
        try:
            await self.open.wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise
        return SkillResult(f"reply to {context.text}")

    async def route(self, context: RunContext) -> SkillCall:
        return SkillCall(self.name)


def use_gated_skill(runtime: NexusRuntime) -> GatedSkill:
    skill = GatedSkill()
    runtime.agent = AgentEngine(skill, SkillRegistry([skill]), runtime.conversations)
    return skill


async def create(client: AsyncClient) -> str:
    response = await client.post("/api/conversations")
    assert response.status_code == 201
    return response.json()["id"]


async def send(client: AsyncClient, conversation: str, text: str) -> Response:
    return await client.post(f"/api/conversations/{conversation}/messages", json={"text": text})


def parse(response: Response) -> list[dict[str, Any]]:
    assert response.status_code == 200
    return [json.loads(line) for line in response.text.splitlines()]


def is_free(runtime: NexusRuntime, conversation: str) -> bool:
    try:
        runtime.conversations.claim(ConversationId(conversation)).release()
    except ConversationBusyError:
        return False
    return True


def history(runtime: NexusRuntime, conversation: str) -> tuple[Turn, ...]:
    lease = runtime.conversations.claim(ConversationId(conversation))
    lease.release()
    return lease.history


async def test_time_request_through_the_running_application() -> None:
    async with running_server() as (client, _):
        response = await send(client, await create(client), "What time is it?")
    assert response.headers["content-type"] == "application/x-ndjson"
    started, skill_started, skill_finished, completed = parse(response)
    run_id = started["run_id"]
    assert started["type"] == "run_started"
    assert skill_started == {"type": "skill_started", "run_id": run_id, "skill": "datetime"}
    assert skill_finished["type"] == "skill_finished"
    assert completed["type"] == "run_completed"
    assert completed["response"]["outcome"] == "answered"
    assert re.fullmatch(r"It is \d\d:\d\d\.", completed["response"]["text"])


async def test_unsupported_request_is_a_completed_run() -> None:
    async with running_server() as (client, _):
        events = parse(await send(client, await create(client), "Tell me a joke"))
    assert [event["type"] for event in events] == ["run_started", "run_completed"]
    assert events[-1]["response"]["outcome"] == "unsupported"


async def test_refusals_are_status_codes() -> None:
    settings = Settings(assistant=AssistantConfig(max_message_length=5))
    async with running_server(settings) as (client, runtime):
        conversation = await create(client)
        assert (await send(client, "absent", "hello")).status_code == 404
        assert (await send(client, conversation, " ")).status_code == 422
        assert (await send(client, conversation, "123456")).status_code == 422
        path = f"/api/conversations/{conversation}/messages"
        assert (await client.post(path, json={})).status_code == 422
        # Other websites can send this without the browser asking for permission.
        plain = await client.post(
            path, content='{"text":"hello"}', headers={"Content-Type": "text/plain"}
        )
        assert plain.status_code == 422
        assert history(runtime, conversation) == ()


async def test_events_arrive_while_the_run_is_in_progress_and_busy_is_refused() -> None:
    async with running_server() as (client, runtime):
        skill = use_gated_skill(runtime)
        first, second = await create(client), await create(client)
        async with client.stream(
            "POST", f"/api/conversations/{first}/messages", json={"text": "one"}
        ) as response:
            lines = response.aiter_lines()
            assert await next_type(lines) == "run_started"
            assert await next_type(lines) == "skill_started"

            assert (await send(client, first, "two")).status_code == 409
            other = asyncio.create_task(send(client, second, "other"))
            await eventually(lambda: not is_free(runtime, second))

            skill.open.set()
            assert await next_type(lines) == "skill_finished"
            assert await next_type(lines) == "run_completed"
        assert parse(await other)[-1]["response"]["text"] == "reply to other"
        assert history(runtime, first) == (Turn("one", "reply to one"),)
        assert history(runtime, second) == (Turn("other", "reply to other"),)


async def next_type(lines: AsyncIterator[str]) -> str:
    return json.loads(await anext(lines))["type"]


async def test_disconnecting_cancels_a_silent_skill_and_frees_the_conversation() -> None:
    async with running_server() as (client, runtime):
        skill = use_gated_skill(runtime)
        conversation = await create(client)
        async with client.stream(
            "POST", f"/api/conversations/{conversation}/messages", json={"text": "hello"}
        ):
            await skill.entered.wait()
        async with asyncio.timeout(2):
            await skill.cancelled.wait()
        await eventually(lambda: is_free(runtime, conversation))
        assert history(runtime, conversation) == ()

        skill.open.set()
        assert parse(await send(client, conversation, "again"))[-1]["type"] == "run_completed"


async def test_disconnecting_after_completion_keeps_the_turn() -> None:
    async with running_server() as (client, runtime):
        conversation = await create(client)
        async with client.stream(
            "POST", f"/api/conversations/{conversation}/messages", json={"text": "What day is it?"}
        ):
            # Disconnect without reading, once the server has finished.
            await eventually(lambda: is_free(runtime, conversation))
        assert len(history(runtime, conversation)) == 1


async def test_no_conversation_can_be_created_while_all_are_in_use() -> None:
    settings = Settings(assistant=AssistantConfig(max_conversations=1))
    async with running_server(settings) as (client, runtime):
        lease = runtime.conversations.claim(ConversationId(await create(client)))
        assert (await client.post("/api/conversations")).status_code == 503
        lease.release()
        await create(client)


async def test_shutdown_cancels_the_run_of_a_connected_client() -> None:
    received: list[str] = []

    async def read_events(client: AsyncClient, conversation: str) -> None:
        async with client.stream(
            "POST", f"/api/conversations/{conversation}/messages", json={"text": "hello"}
        ) as response:
            async for line in response.aiter_lines():
                received.append(json.loads(line)["type"])

    # The client outlives the server, so that only the server can end the run.
    async with AsyncClient() as client:
        async with listening(Settings()) as (url, runtime):
            client.base_url = url
            skill = use_gated_skill(runtime)
            conversation = await create(client)
            reader = asyncio.create_task(read_events(client, conversation))
            await eventually(lambda: "skill_started" in received)
            assert not reader.done()
            assert not skill.cancelled.is_set()

        with pytest.raises(RemoteProtocolError):
            await reader
    assert skill.cancelled.is_set()
    assert received == ["run_started", "skill_started"]
    await eventually(lambda: is_free(runtime, conversation))
    assert history(runtime, conversation) == ()


async def test_conversations_do_not_disturb_a_device_connection() -> None:
    async with running_satellite() as satellite:
        settings = Settings(devices=(device_config(satellite.port),))
        async with running_server(settings) as (client, _):
            await eventually(lambda: satellite.count("ping") >= 1)
            pings = satellite.count("ping")
            conversations = [await create(client) for _ in range(5)]
            await asyncio.gather(*(send(client, c, "What time is it?") for c in conversations))
            await eventually(lambda: satellite.count("ping") > pings)
            assert satellite.connections == 1
            [device] = (await client.get("/api/devices")).json()
            assert device["state"] == "connected"
