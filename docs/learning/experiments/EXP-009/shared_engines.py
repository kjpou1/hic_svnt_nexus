"""EXP-009, part C: what two engines share, and how a cut audio stream looks.

Contacts no service. Run from the repository root:

    uv run --frozen python docs/learning/experiments/EXP-009/shared_engines.py
"""

import asyncio
import json
from collections.abc import AsyncIterator
from zoneinfo import ZoneInfo

import httpx

from hic_svnt_nexus.core.config import InferenceProfile
from hic_svnt_nexus.harness.context import (
    ClientId,
    ConversationBusyError,
    ConversationId,
    RunRequest,
)
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.events import RunEvent, RunFailed
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.records import RequestRecord, RunRecord
from hic_svnt_nexus.harness.router import PhraseRouter
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.registry import SkillRegistry


class HeldAnswer(httpx.AsyncByteStream):
    def __init__(self, gate: asyncio.Event) -> None:
        self._gate = gate

    async def __aiter__(self) -> AsyncIterator[bytes]:
        await self._gate.wait()
        yield b'{"message":{"role":"assistant","content":"Hello."},"done":false}\n'
        yield (b'{"message":{"role":"assistant","content":""},"done":true,"done_reason":"stop"}\n')


async def run(engine: AgentEngine, conversation: ConversationId, client: str, text: str) -> str:
    last: RunEvent | None = None
    async with engine.open_run(RunRequest(conversation, ClientId(client), text)) as events:
        async for event in events:
            last = event
    assert last is not None
    return last.code if isinstance(last, RunFailed) else last.type


async def share_everything() -> None:
    gate, asked = asyncio.Event(), asyncio.Event()
    prompts: list[dict] = []
    records: list[RequestRecord] = []

    def answer(request: httpx.Request) -> httpx.Response:
        prompts.append(json.loads(request.content))
        asked.set()
        return httpx.Response(200, stream=HeldAnswer(gate))

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        profile = InferenceProfile.model_validate(
            {
                "provider": "ollama",
                "adapter": "ollama_native",
                "base_url": "http://localhost:1",
                "model": "scripted",
                "max_concurrent_generations": 1,
            }
        )
        provider = OllamaProvider(client, profile)
        store = InMemoryConversationStore()
        skills = SkillRegistry([DateTimeSkill(ZoneInfo("UTC"))])

        def create_engine(policy: GenerationPolicy) -> AgentEngine:
            return AgentEngine(
                PhraseRouter(PHRASES),
                skills,
                store,
                provider=provider,
                generation=policy,
                observer=records.append,
            )

        text = create_engine(GenerationPolicy("You are Nexus."))
        voice = create_engine(GenerationPolicy("Speak briefly.", 200))
        written, spoken = store.create(), store.create()

        print("Two engines, one provider with one place. The text engine is generating:")
        generating = asyncio.create_task(run(text, written, "http", "hello"))
        await asked.wait()
        print("  1. voice asks the model:            ", await run(voice, spoken, "voice", "hello"))
        time_question = await run(voice, spoken, "voice", "What time is it?")
        print("  2. voice asks for the time:         ", time_question)
        try:
            await run(voice, written, "voice", "hello")
            print("  3. voice uses its conversation:      NOT REFUSED")
        except ConversationBusyError:
            print("  3. voice uses its conversation:      refused as busy")
        gate.set()
        print("     the text engine ends:            ", await generating)
        print("  4. voice asks again, same conversation:", await run(voice, written, "voice", "hi"))
        for prompt in prompts:
            instructions = prompt["messages"][0]["content"].split(".")[0]
            limit = prompt["options"]["num_predict"]
            print(
                f"  5. sent: {instructions!r}, {limit} tokens, {len(prompt['messages'])} messages"
            )
        for record in records:
            outcome = record.outcome if isinstance(record, RunRecord) else record.reason
            print(f"  6. recorded: {record.client_id}, {outcome}")


async def cut_streams() -> None:
    print("A response in chunks that ends too early, as HTTPX sees it:")
    for name, ending in (("connection cut", b""), ("regular end", b"0\r\n\r\n")):

        async def serve(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter, ending: bytes = ending
        ) -> None:
            await reader.readuntil(b"\r\n\r\n")
            head = b"HTTP/1.1 200 OK\r\ntransfer-encoding: chunked\r\n\r\n"
            writer.write(head + b"4\r\nabcd\r\n" + ending)
            await writer.drain()
            writer.close()

        async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            async with httpx.AsyncClient(trust_env=False) as client:
                try:
                    response = await client.get(f"http://127.0.0.1:{port}/")
                    result = f"success, {len(response.content)} bytes"
                except httpx.HTTPError as error:
                    result = type(error).__name__
        print(f"  {name:15} {result}")


async def main() -> None:
    await share_everything()
    await cut_streams()


if __name__ == "__main__":
    asyncio.run(main())
