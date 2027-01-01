"""Browser chat against the real backend; see README.md for how to run these."""

import json
import re
from collections.abc import Mapping
from typing import Any

import pytest
from conftest import MAX_MESSAGE_LENGTH, Backend, ChatPage, Fault
from fixtures.inference import Pause, RoundsProvider
from fixtures.satellite import eventually
from playwright.async_api import Route, expect

from hic_svnt_nexus.harness.context import ConversationBusyError, ConversationId
from hic_svnt_nexus.harness.inference import (
    InferenceError,
    InferenceFinished,
    InferenceStarted,
    TextDelta,
    ToolCall,
)
from hic_svnt_nexus.harness.tools.contract import ToolDefinition, ToolResult

pytestmark = pytest.mark.asyncio(loop_scope="session")

QUESTION = "What time is it?"


async def ask_for_conversation(chat: ChatPage) -> ConversationId:
    """Ask a first question and return the conversation that the page created."""
    async with chat.page.expect_response("**/api/conversations") as response:
        await chat.ask(QUESTION, "Answered")
    return ConversationId((await (await response.value).json())["id"])


def finished_messages(backend: Backend, conversation: ConversationId) -> list[str] | None:
    """Return the user messages in the history, or ``None`` while a run owns it."""
    try:
        lease = backend.runtime.conversations.claim(conversation)
    except ConversationBusyError:
        return None
    lease.release()
    return [turn.user for turn in lease.history]


async def test_shows_the_answer_and_run_events(chat: ChatPage) -> None:
    await expect(chat.stop).to_be_disabled()
    await chat.ask(QUESTION, "Answered")
    await expect(chat.reply).to_have_text(re.compile(r"^It is \d\d:\d\d\.$"))
    await expect(chat.events).to_have_text(
        [
            re.compile(r"^Run [0-9a-f]{8} started$"),
            "Skill datetime started",
            re.compile(r"^Skill datetime finished in [\d.]+ ms$"),
            "Run completed",
        ]
    )
    await expect(chat.input).to_have_value("")
    await expect(chat.send).to_be_enabled()
    await expect(chat.stop).to_be_disabled()


async def test_device_dashboard_still_works(chat: ChatPage) -> None:
    await expect(chat.page.locator("#backend-status")).to_have_text("Online")
    device = chat.page.locator("#devices article")
    await expect(device).to_have_count(1)
    await expect(device).to_contain_text("Online")
    await expect(device).to_contain_text("Simulated satellite")


async def test_unsupported_request(chat: ChatPage) -> None:
    await chat.ask("Tell me a joke", "Not supported")
    await expect(chat.events.last).to_have_text("Run completed")


async def test_failed_run_shows_no_internal_details(chat: ChatPage) -> None:
    await chat.ask("crash", "Failed")
    await expect(chat.events.last).to_have_text("Run failed (skill_failed)")
    await expect(chat.last).not_to_contain_text("secret")


async def test_text_is_not_interpreted_as_html(chat: ChatPage) -> None:
    text = "echo <img src=x onerror=alert(1)>"
    await chat.ask(text, "Answered")
    await expect(chat.reply).to_have_text(text)
    await expect(chat.page.locator(".exchange img")).to_have_count(0)


async def test_stop_cancels_the_run_on_the_server(chat: ChatPage, backend: Backend) -> None:
    await chat.say("slow")
    await expect(chat.last).to_contain_text("Skill slow started")
    await chat.expect_status("Working")
    await expect(chat.send).to_be_disabled()

    await chat.say("while busy")
    await expect(chat.exchanges).to_have_count(1)
    await expect(chat.input).to_have_value("while busy")

    await chat.stop.click()
    await chat.expect_status("Stopped")
    await expect(chat.input).to_be_focused()
    await eventually(lambda: backend.slow.cancelled == 1)
    assert backend.network.messages == 1


async def test_conversation_is_usable_after_stop(chat: ChatPage, backend: Backend) -> None:
    conversation = await ask_for_conversation(chat)
    await chat.say("slow")
    await expect(chat.last).to_contain_text("Skill slow started")
    await chat.stop.click()
    await chat.expect_status("Stopped")
    # Until the server notices the disconnect, it would refuse a message as busy.
    await eventually(lambda: finished_messages(backend, conversation) == [QUESTION])
    await chat.ask("What day is it?", "Answered")


async def test_stop_does_not_claim_that_a_finished_run_was_undone(
    chat: ChatPage, backend: Backend
) -> None:
    conversation = await ask_for_conversation(chat)
    backend.network.fault = "hold result"
    await chat.say("echo finished")
    await expect(chat.last).to_contain_text("Skill echo finished")

    expected = [QUESTION, "echo finished"]
    await eventually(lambda: finished_messages(backend, conversation) == expected)
    await chat.stop.click()
    await chat.expect_status("Stopped")
    await expect(chat.reply).to_contain_text("it remains in the conversation history")
    assert finished_messages(backend, conversation) == expected


@pytest.mark.parametrize("fault", ["split", "join"])
async def test_records_do_not_depend_on_network_chunks(
    chat: ChatPage, backend: Backend, fault: Fault
) -> None:
    backend.network.fault = fault
    text = "echo é 漢字 🐉 done"
    await chat.ask(text, "Answered")
    await expect(chat.reply).to_have_text(text)
    await expect(chat.events).to_have_count(4)


@pytest.mark.parametrize("fault", ["break", "end early", "truncate"])
async def test_lost_result_is_unknown_and_not_sent_again(
    chat: ChatPage, backend: Backend, fault: Fault
) -> None:
    backend.network.fault = fault
    await chat.ask(QUESTION, "Result unknown")
    await chat.page.wait_for_timeout(300)  # Time for an unwanted retry.
    assert backend.network.messages == 1
    await expect(chat.input).to_have_value("")
    await expect(chat.send).to_be_enabled()


@pytest.mark.parametrize("status", [None, 408, 502])
async def test_errors_that_prove_nothing_are_unknown(chat: ChatPage, status: int | None) -> None:
    attempts = 0

    async def fail(route: Route) -> None:
        nonlocal attempts
        attempts += 1
        if status is None:
            await route.abort()
        else:
            await route.fulfill(status=status, body="<html>")

    await chat.page.route("**/messages", fail)
    await chat.ask(QUESTION, "Result unknown")
    await chat.page.wait_for_timeout(300)  # Time for an unwanted retry.
    assert attempts == 1
    await expect(chat.input).to_have_value("")


STARTED: dict[str, object] = {"type": "run_started", "run_id": "a"}
DELTA: dict[str, object] = {"type": "answer_delta", "run_id": "a", "text": "partial"}
COMPLETED: dict[str, object] = {
    "type": "run_completed",
    "run_id": "a",
    "response": {"text": "forged", "outcome": "answered", "skill": None},
}
FAILED: dict[str, object] = {
    "type": "run_failed",
    "run_id": "a",
    "code": "timeout",
    "message": "forged",
}


async def answer_with(chat: ChatPage, *events: Any) -> None:
    """Replace the reply of the backend, using the page's own conversation ID by default."""

    async def fulfill(route: Route) -> None:
        conversation = route.request.url.split("/")[-2]
        records = [
            {"conversation_id": conversation} | event
            if isinstance(event, dict) and event.get("type") == "run_started"
            else event
            for event in events
        ]
        body = "".join(json.dumps(record) + "\n" for record in records)
        await route.fulfill(content_type="application/x-ndjson", body=body)

    await chat.page.route("**/messages", fulfill)


def completed_with(**changes: object) -> dict[str, object]:
    response: dict[str, object] = {"text": "forged", "outcome": "answered"}
    return COMPLETED | {"response": response | changes}


@pytest.mark.parametrize(
    "events",
    [
        pytest.param([STARTED, COMPLETED | {"response": None}], id="no response"),
        pytest.param([STARTED, completed_with(text=None)], id="no reply text"),
        pytest.param([STARTED, completed_with(text="")], id="empty reply text"),
        pytest.param([STARTED, completed_with(text=5)], id="reply is not text"),
        pytest.param([STARTED, completed_with(outcome=None)], id="no outcome"),
        pytest.param([STARTED, completed_with(outcome="maybe")], id="unrecognized outcome"),
        pytest.param([STARTED, FAILED | {"message": None}], id="failure without message"),
        pytest.param([STARTED, FAILED | {"code": None}], id="failure without code"),
        pytest.param([STARTED, COMPLETED | {"run_id": "b"}], id="completion of another run"),
        pytest.param([STARTED, FAILED | {"run_id": "b"}], id="failure of another run"),
        pytest.param([STARTED, COMPLETED | {"run_id": None}], id="no run identity"),
        pytest.param([COMPLETED], id="never started"),
        pytest.param([STARTED, STARTED, COMPLETED], id="started twice"),
        pytest.param([STARTED | {"conversation_id": "other"}, COMPLETED], id="other conversation"),
        pytest.param([STARTED, {"type": "skill_finished", "run_id": "a"}, COMPLETED], id="step"),
        pytest.param([STARTED, None, COMPLETED], id="not an event"),
        pytest.param([STARTED, DELTA | {"text": 5}, COMPLETED], id="delta is not text"),
        pytest.param([STARTED, DELTA | {"run_id": "b"}, COMPLETED], id="delta of another run"),
        pytest.param([STARTED, {"type": "model_started", "run_id": "a"}, COMPLETED], id="model"),
    ],
)
async def test_malformed_events_are_unknown(chat: ChatPage, events: list[Any]) -> None:
    await answer_with(chat, *events)
    await chat.ask(QUESTION, "Result unknown")
    await expect(chat.last).not_to_contain_text("forged")
    await expect(chat.input).to_have_value("")


async def test_unfamiliar_event_types_are_shown_by_name(chat: ChatPage) -> None:
    await answer_with(chat, STARTED, {"type": "new_step", "run_id": "a"}, COMPLETED)
    await chat.ask(QUESTION, "Answered")
    await expect(chat.reply).to_have_text("forged")
    await expect(chat.events).to_have_text(["Run a started", "new_step", "Run completed"])


STOP = InferenceFinished("stop")


async def test_answer_of_a_model_appears_as_it_arrives(chat: ChatPage, backend: Backend) -> None:
    first, second = Pause(), Pause()
    backend.use_model(first, TextDelta("One <b>"), TextDelta("two"), second, STOP)
    await chat.say("Count")
    await expect(chat.events.last).to_have_text("Model scripted started")
    first.open.set()
    await expect(chat.draft).to_have_text("One <b>two")
    await expect(chat.reply).to_be_empty()
    await chat.expect_status("Working")

    second.open.set()
    await chat.expect_status("Answered")
    await expect(chat.reply).to_have_text("One <b>two")
    await expect(chat.draft).to_be_empty()
    await expect(chat.last.locator("b")).to_have_count(0)
    # Pieces of text are not listed as events.
    await expect(chat.events).to_have_text(
        [re.compile("^Run .* started$"), "Model scripted started", "Run completed"]
    )


async def test_final_answer_replaces_the_draft(chat: ChatPage) -> None:
    await answer_with(chat, STARTED, DELTA, COMPLETED)
    await chat.ask("Count", "Answered")
    await expect(chat.reply).to_have_text("forged")
    await expect(chat.last).not_to_contain_text("partial")


@pytest.mark.parametrize(
    ("end", "code", "message"),
    [
        (InferenceFinished("length"), "answer_truncated", "was cut off"),
        (InferenceError("unavailable"), "model_unavailable", "not available"),
    ],
)
async def test_unfinished_answer_stays_visible_as_a_draft(
    chat: ChatPage,
    backend: Backend,
    end: InferenceFinished | InferenceError,
    code: str,
    message: str,
) -> None:
    backend.use_model(TextDelta("partial"), end)
    conversation = await ask_for_conversation(chat)
    await chat.ask("Count", "Failed")
    await expect(chat.draft).to_have_text("partial")
    await expect(chat.reply).to_contain_text(message)
    await expect(chat.events.last).to_have_text(f"Run failed ({code})")
    assert finished_messages(backend, conversation) == [QUESTION]


async def test_stop_ends_a_model_answer(chat: ChatPage, backend: Backend) -> None:
    pause = Pause()
    provider = backend.use_model(TextDelta("partial"), pause, STOP)
    conversation = await ask_for_conversation(chat)
    assert provider.requests == []
    await chat.say("Count")
    await expect(chat.draft).to_have_text("partial")
    await chat.stop.click()
    await chat.expect_status("Stopped")
    await expect(chat.draft).to_have_text("partial")
    await eventually(lambda: provider.active == 0)
    await eventually(lambda: finished_messages(backend, conversation) == [QUESTION])

    pause.open.set()
    await chat.ask("Count", "Answered")


async def test_lost_model_answer_is_unknown_and_not_sent_again(
    chat: ChatPage, backend: Backend
) -> None:
    provider = backend.use_model(TextDelta("partial"), STOP)
    backend.network.fault = "end early"
    await chat.ask("Count", "Result unknown")
    await chat.page.wait_for_timeout(300)  # Time for an unwanted retry.
    assert backend.network.messages == 1
    assert len(provider.requests) == 1


async def test_invalid_message_is_returned_to_the_input(chat: ChatPage) -> None:
    text = "x" * (MAX_MESSAGE_LENGTH + 1)
    await chat.ask(text, "Not accepted")
    await expect(chat.reply).to_contain_text(f"longer than {MAX_MESSAGE_LENGTH}")
    await expect(chat.input).to_have_value(text)


async def test_forgotten_conversation_is_replaced_only_on_request(
    chat: ChatPage, backend: Backend
) -> None:
    await chat.ask(QUESTION, "Answered")
    backend.runtime.conversations.create()  # Discards the only one retained.
    await chat.ask(QUESTION, "Not accepted")
    await expect(chat.reply).to_contain_text("no longer exists")
    await expect(chat.input).to_have_value(QUESTION)
    assert backend.network.messages == 2

    await chat.input.press("Enter")
    await chat.expect_status("Answered")


async def test_busy_conversation(chat: ChatPage, backend: Backend) -> None:
    lease = backend.runtime.conversations.claim(await ask_for_conversation(chat))
    await chat.ask(QUESTION, "Not accepted")
    await expect(chat.reply).to_contain_text("still busy")
    await expect(chat.input).to_have_value(QUESTION)
    lease.release()
    await chat.input.press("Enter")
    await chat.expect_status("Answered")


async def test_no_conversation_available(chat: ChatPage, backend: Backend) -> None:
    conversations = backend.runtime.conversations
    lease = conversations.claim(conversations.create())
    await chat.ask(QUESTION, "Not accepted")
    await expect(chat.reply).to_contain_text("in use")
    await expect(chat.input).to_have_value(QUESTION)
    assert backend.network.messages == 0
    lease.release()


async def test_unreachable_before_sending(chat: ChatPage, backend: Backend) -> None:
    await chat.page.route("**/api/conversations", lambda route: route.abort())
    await chat.ask(QUESTION, "Not accepted")
    await expect(chat.reply).to_contain_text("cannot be reached")
    await expect(chat.input).to_have_value(QUESTION)
    assert backend.network.messages == 0


async def test_leaving_the_page_cancels_the_run(chat: ChatPage, backend: Backend) -> None:
    await chat.say("slow")
    await expect(chat.last).to_contain_text("Skill slow started")
    await chat.page.reload()
    await eventually(lambda: backend.slow.cancelled == 1)


async def test_shift_enter_adds_a_line(chat: ChatPage) -> None:
    await chat.input.fill("a")
    await chat.input.press("Shift+Enter")
    await chat.input.press("b")
    await expect(chat.input).to_have_value("a\nb")
    await expect(chat.exchanges).to_have_count(0)


@pytest.mark.parametrize("width", [375, 1280])
async def test_page_does_not_scroll_sideways(chat: ChatPage, width: int) -> None:
    await chat.page.set_viewport_size({"width": width, "height": 800})
    await chat.ask("echo " + "x" * (MAX_MESSAGE_LENGTH - 5), "Answered")
    assert await chat.page.evaluate("document.documentElement.scrollWidth <= innerWidth")


class PausedTool:
    definition = ToolDefinition("web__search", "Searches.", {"type": "object"})

    def __init__(self) -> None:
        self.pause = Pause()

    async def execute(self, arguments: Mapping[str, object]) -> ToolResult:
        self.pause.entered.set()
        await self.pause.open.wait()
        return ToolResult("private page")


async def test_shows_which_tool_is_called_and_with_what(chat: ChatPage, backend: Backend) -> None:
    started, stop = InferenceStarted("local", "scripted"), InferenceFinished("stop")
    call = ToolCall("a", "web__search", {"query": "<b>bridge</b>"})
    tool = PausedTool()
    backend.use_provider(
        RoundsProvider(
            [started, TextDelta("Let me see."), call, stop],
            [started, TextDelta("It has opened."), stop],
        ),
        tool,
    )
    await chat.say("Has the bridge opened?")
    summary = chat.last.locator("[data-field=summary]")
    await expect(summary).to_have_text('Calling web__search with {"query":"<b>bridge</b>"}')
    # What the model said before was not the answer.
    await expect(chat.draft).to_have_text("")
    tool.pause.open.set()
    await chat.expect_status("Answered")
    await expect(chat.reply).to_have_text("It has opened.")
    await expect(chat.events.nth(3)).to_have_text(
        re.compile(r"^web__search: answered \([\d.]+ s\)$")
    )
    await expect(chat.last).not_to_contain_text("private page")


async def test_stop_ends_a_tool(chat: ChatPage, backend: Backend) -> None:
    started, stop = InferenceStarted("local", "scripted"), InferenceFinished("stop")
    tool = PausedTool()
    provider = RoundsProvider([started, ToolCall("a", "web__search", {}), stop])
    backend.use_provider(provider, tool)
    await chat.say("Has the bridge opened?")
    await tool.pause.entered.wait()
    await chat.stop.click()
    await chat.expect_status("Stopped")
    assert len(provider.requests) == 1
