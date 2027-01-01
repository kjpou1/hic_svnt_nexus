"""A real backend and harness, with test skills, network faults and a simulated device."""

import asyncio
import json
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import pytest
import pytest_asyncio
from fixtures.inference import Pause, ScriptedProvider
from fixtures.satellite import device_config, running_satellite
from fixtures.server import serving
from playwright.async_api import Browser, Locator, Page, async_playwright, expect

from hic_svnt_nexus.backend.app import create_app
from hic_svnt_nexus.core.config import AssistantConfig, BackendConfig, Settings
from hic_svnt_nexus.core.prompts import AFTER_TOOLS
from hic_svnt_nexus.core.runtime import NexusRuntime
from hic_svnt_nexus.harness.context import RunContext
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.inference import (
    InferenceError,
    InferenceEvent,
    InferenceStarted,
)
from hic_svnt_nexus.harness.loop import ToolAccess
from hic_svnt_nexus.harness.router import PhraseRouter, RouteDecision
from hic_svnt_nexus.harness.skill import SkillCall, SkillResult
from hic_svnt_nexus.harness.tools.contract import Tool
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.registry import SkillRegistry

FRONTEND = Path(__file__).parents[2] / "frontend"
MAX_MESSAGE_LENGTH = 200

Fault = Literal["split", "join", "break", "end early", "truncate", "hold result"]


class EchoSkill:
    name = "echo"
    description = "Repeats the message."

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        return SkillResult(context.text)


class CrashSkill:
    name = "crash"
    description = "Always fails."

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        raise RuntimeError("secret detail")


class SlowSkill:
    name = "slow"
    description = "Never finishes."

    def __init__(self) -> None:
        self.cancelled = 0

    async def execute(self, arguments: Mapping[str, object], context: RunContext) -> SkillResult:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        return SkillResult("unreachable")


class FirstWordRouter:
    """Sends "echo …", "crash …" and "slow …" to test skills, the rest to the real router."""

    def __init__(self) -> None:
        self._phrases = PhraseRouter(PHRASES)

    async def route(self, context: RunContext) -> RouteDecision:
        word = context.text.split()[0]
        if word in ("echo", "crash", "slow"):
            return RouteDecision(SkillCall(word))
        return await self._phrases.route(context)


class ConnectionLost(Exception):
    """Makes the server drop the connection."""


class FaultInjector:
    """ASGI middleware that counts messages and distorts their event streams."""

    def __init__(self, app: Any) -> None:
        self._app = app
        self.fault: Fault | None = None
        self.messages = 0

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not scope["path"].endswith("/messages"):
            await self._app(scope, receive, send)
            return
        self.messages += 1
        fault = self.fault
        records: list[bytes] = []

        async def send_body(body: bytes, more: bool = True) -> None:
            await send({"type": "http.response.body", "body": body, "more_body": more})

        async def distort(message: Any) -> None:
            if fault is None or message["type"] != "http.response.body":
                await send(message)
                return
            body: bytes = message.get("body", b"")
            if body:
                records.append(body)
            if fault == "join":
                if not message.get("more_body"):
                    await send_body(b"".join(records), more=False)
            elif fault == "split":
                if body:
                    # Unescaped, so that characters are divided between chunks too.
                    record = json.dumps(json.loads(body), ensure_ascii=False)
                    body = record.encode() + b"\n"
                for byte in body:
                    await send_body(bytes([byte]))
                    await asyncio.sleep(0.001)  # Lets each byte travel separately.
                if not message.get("more_body"):
                    await send_body(b"", more=False)
            elif fault == "hold result" and b'"run_completed"' in body:
                await asyncio.Event().wait()
            elif len(records) == 2 and fault == "break":
                raise ConnectionLost
            elif len(records) == 2 and fault == "end early":
                await send_body(b"", more=False)
                raise ConnectionLost
            elif len(records) == 2 and fault == "truncate":
                await send_body(body[:20], more=False)
                raise ConnectionLost
            else:
                await send(message)

        await self._app(scope, receive, distort)


@dataclass
class Backend:
    url: str
    runtime: NexusRuntime
    network: FaultInjector
    slow: SlowSkill
    _skills: SkillRegistry

    def use_model(self, *script: InferenceEvent | InferenceError | Pause) -> ScriptedProvider:
        """Answer unmatched messages with ``script``, as if by a model."""
        provider = ScriptedProvider(InferenceStarted("local", "scripted"), *script)
        self.use_provider(provider)
        return provider

    def use_provider(self, provider: ScriptedProvider, *tools: Tool) -> None:
        async def offer() -> tuple[Tool, ...]:
            return tools

        self.runtime.text_engine = AgentEngine(
            FirstWordRouter(),
            self._skills,
            self.runtime.conversations,
            provider=provider,
            generation=GenerationPolicy("Be brief."),
            tool_access=ToolAccess(
                offer, lambda _: GenerationPolicy("You have tools."), AFTER_TOOLS
            ),
        )


class ChatPage:
    """The chat as a user sees it."""

    def __init__(self, page: Page) -> None:
        self.page = page
        self.input = page.get_by_label("Message", exact=True)
        self.send = page.get_by_role("button", name="Send")
        self.stop = page.get_by_role("button", name="Stop")
        self.exchanges = page.locator(".exchange")

    @property
    def last(self) -> Locator:
        return self.exchanges.last

    @property
    def reply(self) -> Locator:
        return self.last.locator("[data-field=reply]")

    @property
    def draft(self) -> Locator:
        return self.last.locator("[data-field=draft]")

    @property
    def events(self) -> Locator:
        return self.last.locator(".events li")

    async def say(self, text: str) -> None:
        await self.input.fill(text)
        await self.input.press("Enter")

    async def expect_status(self, status: str) -> None:
        await expect(self.last.locator(".status")).to_have_text(status)

    async def ask(self, text: str, status: str) -> None:
        await self.say(text)
        await self.expect_status(status)


@pytest_asyncio.fixture(
    loop_scope="session", scope="session", params=["chromium", "firefox", "webkit"]
)
async def browser(request: pytest.FixtureRequest) -> AsyncGenerator[Browser]:
    async with async_playwright() as playwright:
        browser = await getattr(playwright, request.param).launch()
        yield browser
        await browser.close()


@pytest_asyncio.fixture(loop_scope="session")
async def backend() -> AsyncGenerator[Backend]:
    async with running_satellite() as satellite:
        app = create_app(
            Settings(
                backend=BackendConfig(frontend_dir=FRONTEND),
                assistant=AssistantConfig(max_conversations=1),
                devices=(device_config(satellite.port),),
            )
        )
        runtime: NexusRuntime = app.state.runtime
        slow = SlowSkill()
        skills = SkillRegistry(
            [
                DateTimeSkill(runtime.settings.assistant.timezone),
                EchoSkill(),
                CrashSkill(),
                slow,
            ]
        )
        runtime.text_engine = AgentEngine(
            FirstWordRouter(),
            skills,
            runtime.conversations,
            max_text_length=MAX_MESSAGE_LENGTH,
        )
        network = FaultInjector(app)
        async with serving(network) as url:
            yield Backend(url, runtime, network, slow, skills)


@pytest_asyncio.fixture(loop_scope="session")
async def chat(browser: Browser, backend: Backend) -> AsyncGenerator[ChatPage]:
    """An open page, which must not raise any script error."""
    context = await browser.new_context(viewport={"width": 1280, "height": 900})
    page = await context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    await page.goto(backend.url)
    yield ChatPage(page)
    await context.close()
    assert not errors
