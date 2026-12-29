"""Pages, several chats, the theme and backend outages, in the browser."""

import re

import pytest
from conftest import Backend, ChatPage
from fixtures.satellite import eventually
from playwright.async_api import Route, expect

pytestmark = pytest.mark.asyncio(loop_scope="session")

QUESTION = "What time is it?"


async def test_suggestion_is_sent(chat: ChatPage) -> None:
    await chat.page.get_by_role("button", name=QUESTION).click()
    await chat.expect_status("Answered")
    await expect(chat.last.locator(".message")).to_have_text(QUESTION)
    await expect(chat.page.locator("#chat-suggestions")).to_be_hidden()


async def test_chat_continues_while_another_one_is_shown(chat: ChatPage, backend: Backend) -> None:
    chats = chat.page.locator("#chat-list button")
    await chat.say("slow")
    await expect(chat.last).to_contain_text("Skill slow started")

    await chat.page.get_by_role("button", name="New chat").click()
    await expect(chat.last).to_be_hidden()
    await expect(chat.send).to_be_enabled()
    await expect(chat.stop).to_be_disabled()
    await expect(chats).to_have_text([re.compile(r"slow\s*Working")])
    assert backend.slow.cancelled == 0

    await chats.click()
    await expect(chat.last).to_be_visible()
    await expect(chat.send).to_be_disabled()
    await chat.stop.click()
    await chat.expect_status("Stopped")
    await eventually(lambda: backend.slow.cancelled == 1)


async def test_drafts_belong_to_their_chat(chat: ChatPage) -> None:
    new_chat = chat.page.get_by_role("button", name="New chat")
    await chat.ask(QUESTION, "Answered")
    await chat.input.fill("follow-up")
    await new_chat.click()
    await expect(chat.input).to_have_value("")
    await chat.input.fill("something else")
    await chat.page.locator("#chat-list button").click()
    await expect(chat.input).to_have_value("follow-up")
    await new_chat.click()
    await expect(chat.input).to_have_value("something else")


async def test_new_chat_uses_another_conversation(chat: ChatPage) -> None:
    created: list[str] = []
    chat.page.on(
        "request",
        lambda request: (
            created.append(request.url) if request.url.endswith("/api/conversations") else None
        ),
    )
    await chat.ask(QUESTION, "Answered")
    await chat.ask(QUESTION, "Answered")
    assert len(created) == 1
    await chat.page.get_by_role("button", name="New chat").click()
    await chat.say(QUESTION)
    await expect(chat.exchanges).to_have_count(3)
    await chat.expect_status("Answered")
    assert len(created) == 2


async def test_pages_have_addresses(chat: ChatPage) -> None:
    device = chat.page.locator("#devices article")
    await expect(device).to_be_hidden()
    await chat.page.get_by_role("link", name="Overview").click()
    await expect(device).to_be_visible()
    await expect(chat.input).to_be_hidden()
    await expect(chat.page.locator("#summary")).to_contain_text("1 of 1")

    await chat.page.reload()
    await expect(device).to_be_visible()
    await chat.page.go_back()
    await expect(chat.input).to_be_visible()

    await chat.page.locator("#device-links a").click()
    await expect(device).to_be_in_viewport()


async def test_theme_is_remembered(chat: ChatPage) -> None:
    async def scheme() -> str:
        return await chat.page.evaluate("getComputedStyle(document.documentElement).colorScheme")

    assert await scheme() == "light dark"
    await chat.page.get_by_text("Dark", exact=True).click()
    assert await scheme() == "dark"
    await chat.page.reload()
    assert await scheme() == "dark"
    await expect(chat.page.get_by_role("radio", name="Dark")).to_be_checked()


async def test_backend_outage_is_shown_and_ends(chat: ChatPage) -> None:
    status = chat.page.locator("#backend-status")
    notice = chat.page.get_by_role("alert")
    await expect(status).to_have_text("Online")
    await expect(notice).to_be_hidden()

    await chat.page.route("**/api/health", lambda route: route.abort())
    await expect(status).to_have_text("Unavailable")
    await expect(notice).to_contain_text("cannot be reached")
    # The last known state must not look current.
    await expect(chat.page.locator("#device-links .status")).to_have_text("Unknown")

    await chat.page.unroute("**/api/health")
    await expect(status).to_have_text("Online")
    await expect(notice).to_be_hidden()
    await expect(chat.page.locator("#device-links .status")).to_have_text("Online")


async def test_device_activity_is_shown_beside_the_chat(chat: ChatPage) -> None:
    activity = chat.page.locator("#device-links .activity dd")
    await expect(activity).to_have_text(
        ["No requests received yet", "Never", re.compile(r"\d:\d\d")]
    )

    async def receive(route: Route) -> None:
        response = await route.fetch()
        [device] = await response.json()
        device["audio"] |= {
            "capturing": True,
            "pipeline_requests": 1,
            "last_pipeline_request": "2020-01-02T12:00:00Z",
        }
        await route.fulfill(json=[device])

    await chat.page.route("**/api/devices", receive)
    await expect(activity.nth(0)).to_have_text("Receiving")
    await expect(activity.nth(1)).to_contain_text("2020")  # Not today, so with its date.
    await expect(chat.input).to_be_visible()

    # An outage must not leave it looking as if audio still arrived.
    await chat.page.unroute("**/api/devices")
    await chat.page.route("**/api/devices", lambda route: route.abort())
    await expect(activity.nth(0)).to_have_text("Unknown")


async def test_renewed_connection_is_not_shown_as_offline(chat: ChatPage) -> None:
    """Nexus renews it on purpose, for example after an experiment."""
    report = {"state": "reconnecting", "last_error": "gone", "last_communication": "2026-01-02"}

    async def change(route: Route) -> None:
        response = await route.fetch()
        [device] = await response.json()
        await route.fulfill(json=[device | report])

    state = chat.page.locator("#device-links .status")
    offline = chat.page.locator("#offline-count")
    report["last_error_at"] = "2026-01-01"  # Before the last contact.
    await chat.page.route("**/api/devices", change)
    await expect(state).to_have_text("Recovering")
    await expect(offline).to_be_hidden()

    report["last_error_at"] = "2026-01-03"
    await expect(state).to_have_text("Offline, reconnecting")
    await expect(offline).to_be_visible()


async def test_sidebar_is_a_menu_on_narrow_screens(chat: ChatPage) -> None:
    await chat.page.set_viewport_size({"width": 375, "height": 700})
    overview = chat.page.get_by_role("link", name="Overview")
    await expect(overview).to_be_hidden()
    await chat.page.get_by_role("button", name="Menu").click()
    await overview.click()
    await expect(overview).to_be_hidden()
    await expect(chat.page.locator("#devices article")).to_be_visible()
    assert await chat.page.evaluate("document.documentElement.scrollWidth <= innerWidth")


async def test_input_grows_with_its_text(chat: ChatPage) -> None:
    async def height() -> float:
        box = await chat.input.bounding_box()
        assert box is not None
        return box["height"]

    single = await height()
    await chat.input.fill("a\nb\nc")
    assert await height() > single
    await chat.input.fill("")
    assert await height() == single


async def test_long_chat_follows_new_text(chat: ChatPage) -> None:
    for number in range(8):
        await chat.say(f"echo {number}")
        await expect(chat.exchanges).to_have_count(number + 1)
        await chat.expect_status("Answered")
    await expect(chat.last.locator(".status")).to_be_in_viewport()
    await expect(chat.exchanges.first).not_to_be_in_viewport()
