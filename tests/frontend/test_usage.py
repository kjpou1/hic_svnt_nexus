"""Usage & Cost of one request: which model calls used how many tokens, on the page and in copies."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from fixtures.records import SEARCH
from playwright.async_api import Locator, expect
from test_execution import (
    MODEL,
    NAMES,
    NO_PHRASE,
    NOT_UNDERSTOOD,
    REFUSED,
    STOPPED,
    WORDS,
    ExecutionPage,
    call,
    cancelled_conversation,
    cancelled_routing,
    conversation,
    deterministic,
    failed_conversation,
    failed_routing,
    llm,
    searched,
    translation,
    turn,
    view,
)
from test_view_export import (
    DONKEY,
    as_json,
    copy,
    look,
    open_request,
    open_turn,
    searched_turn,
)

from hic_svnt_nexus.core.config import CostConfig
from hic_svnt_nexus.harness.inference import InferenceFinished, TokenUsage
from hic_svnt_nexus.harness.records import ModelCallRecord, RunRecord, ToolCallRecord
from hic_svnt_nexus.observability.jsonl import to_json

__all__ = ["view"]  # The fixture of the other file.

pytestmark = pytest.mark.asyncio(loop_scope="session")

NAME = "Usage & Cost"
COUNTS = ("input_tokens", "cached_input_tokens", "output_tokens")
UNSENT: dict[str, Any] = {"provider": None, "model": None, **STOPPED}


def used(*counts: int | None) -> InferenceFinished:
    """Input, cached input and output."""
    read, cached, written = counts
    return InferenceFinished("stop", TokenUsage(read, written, cached))


def counted(letter: str = "3", **changes: Any) -> RunRecord:
    """Routing, two rounds of the answer and two tools, each with numbers of its own."""
    asked = call("1", "routing", 0.0, 1.1, reported=used(900, 800, 20))
    first = call("3", "conversation", 1.11, 1.0, reported=used(300, 0, 40))
    last = call("4", "conversation", 3.1, 0.8, reported=used(1500, 250, 60))
    known: dict[str, Any] = {
        "route_attempts": (NO_PHRASE, llm("no_match", "chain_ended", asked)),
        "earlier_model_calls": (first,),
        "model_call": last,
    }
    return searched(letter, **(known | changes))


def busy(letter: str) -> ModelCallRecord:
    return call(letter, "conversation", 3.01, 0.01, outcome="busy", **UNSENT)


def tokens(data: Any) -> list[int | None]:
    return [data[name]["tokens"] for name in COUNTS]


def complete(data: Any) -> list[bool]:
    return [data[name]["complete"] for name in COUNTS]


def states(data: Any) -> list[str]:
    return [each["usage"] for group in data["by_purpose"] for each in group["calls"]]


def cost_of(*estimated: Any, complete: bool = False, **counts: int) -> dict[str, Any]:
    names = ("zero_metered_model_calls", "unknown_model_calls", "not_recorded_model_calls")
    zeros = dict.fromkeys((*names, "unknown_tool_calls"), 0)
    return {"estimated": list(estimated), **zeros, **counts, "complete": complete}


async def rows(root: Locator, table: int = 0) -> dict[str, list[str]]:
    """The name of each row of a table, and its numbers."""
    found: list[list[str]] = (
        await root.locator(".usage-table")
        .nth(table)
        .locator("tbody tr")
        .evaluate_all(
            "rows => rows.map(row => [row.querySelector('th span').textContent, "
            "...[...row.querySelectorAll('td')].map(cell => cell.textContent)])"
        )
    )
    return {name: numbers for name, *numbers in found}


async def usage_of(view: ExecutionPage, letter: str) -> tuple[Any, str]:
    """What is copied as JSON and as text."""
    root = await open_request(view, letter, NAME)
    data = await as_json(view, root, NAME)
    return data, (await copy(view, root, NAME, "text")).decode()


async def store_raw(view: ExecutionPage, record: RunRecord, change: Any) -> None:
    stored: Any = to_json(record, NAMES, datetime.now(UTC))
    change(stored)
    view.write(stored)
    await view.page.locator("#activity-refresh").click()


@pytest.mark.parametrize("opened", ["request", "turn"])
async def test_every_call_is_in_one_group_from_both_sides(view: ExecutionPage, opened: str) -> None:
    await view.store(counted("3", **DONKEY), turns=[searched_turn()])
    root = await (open_request if opened == "request" else open_turn)(view, "3", NAME)
    panel = root.get_by_role("tabpanel", name=NAME)
    await expect(panel).to_contain_text("Speech recognition and speech synthesis are not counted")
    assert await rows(panel) == {
        "Routing": ["900", "800", "20"],
        "LLMRouter": ["900", "800", "20"],
        "Answer": ["1,800", "250", "100"],
        "Model call 1": ["300", "0", "40"],
        "Tool call 1 · web__search": [],
        "Tool call 2 · web__search": [],
        "Model call 2": ["1,500", "250", "60"],
    }
    # Cached input is a part of the input, and not added to it.
    await expect(panel.locator(".timing-summary dd:not(.note)")).to_have_text(
        ["2,700", "1,050", "120"]
    )
    await expect(panel.locator(".timing-summary .note")).to_have_text(
        ["From 3 of 3 model calls"] * 3
    )
    await expect(panel).to_contain_text(f"ollama · {MODEL}")
    await expect(panel).to_contain_text("3 model calls not recorded then · 1 tool call not known")
    await expect(panel).not_to_contain_text("≥")

    data = await as_json(view, root, NAME)
    usage = data["usage"]
    assert (tokens(usage["total"]), complete(usage["total"])) == ([2700, 1050, 120], [True] * 3)
    groups = usage["by_purpose"]
    assert [group["purpose"] for group in groups] == ["routing", "conversation"]
    for number, name in enumerate(COUNTS):
        calls = [each[name] for group in groups for each in group["calls"]]
        assert sum(calls) == sum(tokens(group)[number] or 0 for group in groups)
        assert sum(calls) == usage["total"][name]["tokens"]
    identifiers = [each["call_id"][0] for group in groups for each in group["calls"]]
    assert identifiers == ["1", "3", "4"]
    [service] = usage["by_provider_and_model"]
    assert (service["provider"], service["model"], tokens(service)) == (
        "ollama",
        MODEL,
        [2700, 1050, 120],
    )
    # These records are from before costs. One of the two tools was not executed.
    assert data["cost"] == cost_of(not_recorded_model_calls=3, unknown_tool_calls=1)
    assert data["duration_seconds"] > 0
    text = (await copy(view, root, NAME, "text")).decode()
    assert "Total: input 2,700 (cached 1,050), output 120" in text
    assert "Routing: input 900 (cached 800), output 20" in text
    assert "Cost: 3 model calls not recorded then · 1 tool call not known" in text


async def test_tools_have_relations_and_no_tokens(view: ExecutionPage) -> None:
    await view.store(counted())
    root = await open_request(view, "3", NAME)
    panel = root.get_by_role("tabpanel", name=NAME)
    await expect(panel).to_contain_text("2 (1 completed, 1 not executed)")
    await expect(panel).to_contain_text("Asked for by model call 1, result given to model call 2")
    await expect(panel).to_contain_text("Asked for by model call 1, no model call got its result")
    data, text = await usage_of_open(view, root)
    tools = data["usage"]["tool_calls"]
    assert (tools["count"], tools["by_outcome"]) == (2, {"completed": 1, "not_executed": 1})
    assert [(each["requested_by"], each["result_sent_to"]) for each in tools["calls"]] == [
        ("3" * 32, "4" * 32),
        ("3" * 32, None),
    ]
    assert not [name for each in tools["calls"] for name in each if "token" in name]
    # Nobody had configured credits. The other one was not executed.
    assert text.count("no credits recorded.") == text.count("no credits used.") == 1
    assert "no tokens of its own" not in text
    assert "web: no credits recorded, 1 call" in text


async def usage_of_open(view: ExecutionPage, root: Locator) -> tuple[Any, str]:
    return await as_json(view, root, NAME), (await copy(view, root, NAME, "text")).decode()


async def test_a_skill_has_a_group_of_its_own(view: ExecutionPage) -> None:
    asked = call("2", "skill", 1.112, 0.25, reported=used(120, 100, 9))
    await view.store(translation(model_call=asked), deterministic())
    data, text = await usage_of(view, "b")
    routing, skill = data["usage"]["by_purpose"]
    assert (skill["purpose"], tokens(skill)) == ("skill", [120, 100, 9])
    assert skill["calls"][0]["purpose"] == "skill"
    assert tokens(data["usage"]["total"]) == [338 + 120, 316 + 100, 48 + 9]
    assert tokens(routing) == [338, 316, 48]
    assert "Skill translation: input 120 (cached 100), output 9" in text

    # No model was asked, which is known, so it is zero.
    data, text = await usage_of(view, "a")
    assert data["usage"]["by_purpose"] == []
    assert (tokens(data["usage"]["total"]), complete(data["usage"]["total"])) == (
        [0, 0, 0],
        [True] * 3,
    )
    assert "No model was called." in text


async def test_several_models_are_told_apart(view: ExecutionPage) -> None:
    asked = call("1", "routing", 0.0, 1.1, model="llm", reported=used(900, 800, 20))
    await view.store(counted(route_attempts=(NO_PHRASE, llm("no_match", "chain_ended", asked))))
    root = await open_request(view, "3", NAME)
    table = root.get_by_role("table", name="Model", exact=True)
    await expect(table.locator("tbody tr")).to_have_count(2)
    data, text = await usage_of_open(view, root)
    services = data["usage"]["by_provider_and_model"]
    assert [(each["model"], tokens(each)) for each in services] == [
        ("llm", [900, 800, 20]),
        (MODEL, [1800, 250, 100]),
    ]
    assert f"ollama · {MODEL}: input 1,800 (cached 250), output 100" in text


# Zero and unknown


async def test_a_call_that_was_never_sent_used_nothing(view: ExecutionPage) -> None:
    asking = counted().earlier_model_calls
    refused = replace(counted("5"), outcome="failed", failure="model_busy", response=None)
    await view.store(
        counted("3", earlier_model_calls=(*asking, busy("a"))),
        # All calls for the answer: 0 is right then, and not unknown.
        replace(refused, earlier_model_calls=(), tool_calls=(), model_call=busy("b")),
    )
    data, text = await usage_of(view, "3")
    total = data["usage"]["total"]
    assert (tokens(total), complete(total)) == ([2700, 1050, 120], [True] * 3)
    assert (total["model_calls"], total["model_calls_never_sent"]) == (4, 1)
    assert states(data["usage"]) == ["reported", "reported", "not_sent", "reported"]
    assert "from 3 of 4 model calls, 1 never sent" in text
    assert "≥" not in text
    data, _ = await usage_of(view, "5")
    answer = data["usage"]["by_purpose"][1]
    assert (tokens(answer), complete(answer)) == ([0, 0, 0], [True] * 3)
    # The table and Diagnostics say the same.
    await view.page.keyboard.press("Escape")
    cells = view.page.locator("#activity-rows tr", has_text="333333").locator("td")
    assert "1,800" in await cells.all_inner_texts()
    await open_request(view, "3", "Diagnostics")
    await expect(view.detail).to_contain_text("1,800, from 2 of 3 model calls. 1 never sent")
    await expect(view.detail).to_contain_text("never sent, so no tokens · busy")


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (failed_conversation("a"), ["reported", "not_reported"]),
        (cancelled_conversation("a"), ["reported", "not_reported"]),
        (failed_routing("a"), ["not_reported"]),
        (cancelled_routing("a"), ["not_reported"]),
        # Without a provider, but its outcome does not prove that nothing was sent.
        (
            conversation(
                "a", model_call=call("3", "conversation", 1, 1, outcome="defect", **UNSENT)
            ),
            ["reported", "not_reported"],
        ),
        # Sent, and refused by the service.
        (
            conversation(
                "a", model_call=call("3", "conversation", 1, 1, outcome="busy", **STOPPED)
            ),
            ["reported", "not_reported"],
        ),
    ],
    ids=["failed", "cancelled", "routing-timeout", "routing-cancelled", "defect", "sent"],
)
async def test_missing_usage_stays_unknown(
    view: ExecutionPage, record: RunRecord, expected: list[str]
) -> None:
    await view.store(record)
    data, text = await usage_of(view, "a")
    usage = data["usage"]
    assert states(usage) == expected
    assert complete(usage["total"]) == [False] * 3
    assert tokens(usage["total"]) == ([338, 316, 48] if "reported" in expected else [None] * 3)
    assert usage["by_purpose"][-1]["calls"][-1]["input_tokens"] is None
    assert "Not reported, so not known" in text
    assert ("input ≥ 338 (cached ≥ 316), output ≥ 48" in text) == ("reported" in expected)
    assert "input not known (cached not known), output not known" in text
    assert "output 0" not in text


async def test_each_count_has_its_own_coverage(view: ExecutionPage) -> None:
    partly = call("4", "conversation", 3.1, 0.8, reported=used(1500, None, 60))
    invalid = call(
        "3",
        "conversation",
        1.11,
        1.0,
        outcome="invalid_response",
        report_verified=False,
        reported=used(300, 0, 40),
    )
    await view.store(
        counted("3", model_call=partly),
        counted("5", earlier_model_calls=(invalid,)),
    )
    data, text = await usage_of(view, "3")
    assert states(data["usage"]) == ["reported", "reported", "incomplete"]
    assert tokens(data["usage"]["total"]) == [2700, 800, 120]
    assert complete(data["usage"]["total"]) == [True, False, True]
    assert "Total: input 2,700 (cached ≥ 800), output 120" in text
    # What an invalid answer has reported is shown, and in no sum.
    data, text = await usage_of(view, "5")
    first = data["usage"]["by_purpose"][1]["calls"][0]
    assert (first["usage"], first["input_tokens"]) == ("not_verified", None)
    assert first["unverified"]["input_tokens"] == 300
    assert tokens(data["usage"]["total"]) == [2400, 1050, 80]
    assert "Not verified, and in no sum · input 300 (cached 0), output 40" in text


# Earlier records


async def test_earlier_records_say_what_was_not_recorded(view: ExecutionPage) -> None:
    def before_tools(stored: Any) -> None:
        del stored["earlier_model_calls"], stored["tool_calls"]
        for name in ("call_id", "purpose", "prompt", "answer_schema"):
            del stored["model_call"][name]

    def before_attempts(stored: Any) -> None:
        before_tools(stored)
        for name in ("outcome", "attempts", "interrupted_model_calls"):
            del stored["measured_by_nexus"]["route"][name]

    def without_router_call(stored: Any) -> None:
        del stored["measured_by_nexus"]["route"]["attempts"][1]["model_call"]

    await store_raw(view, conversation("a"), before_tools)
    await store_raw(view, translation("b"), before_attempts)
    await store_raw(view, conversation("c"), without_router_call)

    data, text = await usage_of(view, "a")
    usage = data["usage"]
    assert (tokens(usage["total"]), complete(usage["total"])) == ([676, 632, 96], [False] * 3)
    assert usage["tool_calls"] is None  # And not none.
    assert "Tool calls: Not recorded then" in text
    assert "Whether there were more model calls for the answer was not recorded then" in text

    data, text = await usage_of(view, "b")
    routing, skill = data["usage"]["by_purpose"]
    assert (tokens(routing), routing["calls"]) == ([None] * 3, [])
    # Its purpose was not recorded, but the record has its skill.
    assert (skill["purpose"], skill["calls"][0]["purpose"]) == ("skill", None)
    assert "The model calls of routing were not recorded then" in text

    data, _ = await usage_of(view, "c")
    assert data["usage"]["total"]["input_tokens"] == {
        "tokens": 338,
        "reported_by_calls": 1,
        "complete": False,
    }


# Without a request


async def test_what_has_no_record_of_a_request_is_not_zero(view: ExecutionPage) -> None:
    await view.store(REFUSED, turns=[searched_turn(), turn("4", **NOT_UNDERSTOOD)])
    root = await open_turn(view, "3", NAME)
    await expect(root).to_contain_text("Without it, they are not known")
    data, _ = await usage_of_open(view, root)
    assert data["usage"] is None
    assert "not among the stored ones" in data["not_complete_because"]
    root = await open_turn(view, "4", NAME)
    await expect(root).to_contain_text("never reached the harness, so no language model")
    assert "never reached" in (await as_json(view, root, NAME))["no_usage_because"]
    await view.page.locator("#activity-rows tr").click()
    await view.show(NAME)
    await expect(view.detail.get_by_role("tabpanel")).to_contain_text("refused before it ran")
    await look(view, await copy(view, view.detail, NAME, "image"))

    # It is found later.
    await view.page.keyboard.press("Escape")
    await view.store(counted("3", **DONKEY))
    root = view.page.locator(f'#history-turns [data-turn="{"3" * 32}"]')
    await root.get_by_role("button", name="Look again").click()
    await expect(root.get_by_role("tabpanel", name=NAME)).to_contain_text("2,700")


# Copies and layout


async def test_copies_have_nothing_that_was_said(view: ExecutionPage) -> None:
    await view.store(counted("3", **DONKEY), turns=[searched_turn()])

    async def with_words(route: Any) -> None:
        response = await route.fetch()
        body = await response.json()
        for each in body["requests"]:
            record = each["record"]
            record["text"] = WORDS
            for item in (record["model_call"], *record["tool_calls"]):
                item |= {"submitted": WORDS, "arguments": WORDS, "answer": WORDS}
        await route.fulfill(response=response, json=body)

    await view.page.route("**/api/activity?*", with_words)
    root = await open_turn(view, "3", NAME)
    await expect(root.get_by_role("tabpanel", name=NAME)).to_contain_text("Tool call 1")
    view.asked.clear()
    data = (await copy(view, root, NAME, "JSON")).decode()
    text = (await copy(view, root, NAME, "text")).decode()
    assert WORDS not in data + text + await root.inner_text()
    assert not [url for url in view.asked if "/api/" in url and "run=" in url]
    assert not [url for url in view.asked if "/api/inference" in url]


@pytest.mark.parametrize("theme", ["light", "dark"])
async def test_the_image_is_complete_in_both_themes(view: ExecutionPage, theme: Any) -> None:
    await view.page.emulate_media(color_scheme=theme)
    await view.store(counted("3", **DONKEY), turns=[searched_turn()])
    sizes = []
    for width, height in ((1600, 1000), (390, 500)):
        await view.page.set_viewport_size({"width": width, "height": height})
        await view.page.reload()
        root = await open_turn(view, "3", NAME)
        await expect(root.get_by_role("tabpanel", name=NAME)).to_contain_text("Tool call 1")
        found = await look(view, await copy(view, root, NAME, "image"))
        sizes.append((found["width"], found["height"]))
    assert sizes[0] == sizes[1]
    assert sizes[0][0] == 1120
    assert sizes[0][1] > 1500


@pytest.mark.parametrize("view", [1600, 1100, 390, 320], indirect=True)
async def test_usage_fits_its_place(view: ExecutionPage) -> None:
    large = call("4", "conversation", 3.1, 0.8, reported=used(1_234_567, 1_234_000, 98_765))
    await view.store(
        counted("3", model_call=large, **DONKEY), turns=[replace(searched_turn(), run_id="3" * 32)]
    )
    await open_request(view, "3", NAME)
    await expect(view.detail.get_by_role("tabpanel")).to_contain_text("1,235,767")
    wide = await view.detail.evaluate(
        "e => [e, ...e.querySelectorAll('*')].filter(x => !x.closest('svg, .visually-hidden') && "
        "x.scrollWidth > x.clientWidth + 1 && getComputedStyle(x).display !== 'inline')"
        ".map(x => `${x.tagName} ${x.className} ${x.scrollWidth} ${x.clientWidth}`)"
    )
    assert wide == []


# All requests of the page


async def totals(view: ExecutionPage) -> tuple[Locator, dict[str, Any], dict[str, Any]]:
    """The section, its numbers by purpose, and those by model."""
    section = view.page.locator("#activity-usage")
    await section.locator("summary").click()
    await expect(section.locator(".usage-table")).to_have_count(2)
    return section, await rows(section, 0), await rows(section, 1)


async def test_totals_of_the_page_are_those_of_its_requests(view: ExecutionPage) -> None:
    await view.store(counted("3"))
    root = await open_request(view, "3", NAME)
    own = await rows(root.get_by_role("tabpanel", name=NAME))
    section, purposes, models = await totals(view)
    assert purposes == {
        "Routing": own["Routing"],
        "Answer": own["Answer"],
        "All": ["2,700", "1,050", "120"],
    }
    assert models == {MODEL: ["2,700", "1,050", "120"]}
    await expect(section.locator("summary")).to_contain_text("2,700 in · 120 out, with routing")
    await expect(view.page.locator("#activity-summary")).to_contain_text("1,800 in")
    await expect(view.page.locator("#activity-summary")).to_contain_text("Without routing")

    # It stays open, and follows new requests.
    await view.store(counted("5"))
    await expect(section.locator("summary")).to_contain_text("5,400 in")
    await expect(section).to_have_attribute("open", "")


async def test_totals_of_the_page_keep_unknown_and_never_sent_apart(view: ExecutionPage) -> None:
    refused = counted("4", earlier_model_calls=(), tool_calls=(), model_call=busy("b"))
    await view.store(counted("3"), refused)
    section, purposes, models = await totals(view)
    assert purposes["Answer"] == ["1,800", "250", "100"]
    assert models["No model named"] == ["0", "0", "0"]
    await expect(section).to_contain_text("3 model calls · 1 never sent")
    await expect(section).not_to_contain_text("≥")
    await expect(view.page.locator("#activity-summary")).to_contain_text(
        "of 3 model calls, 1 never sent"
    )

    await view.store(failed_conversation("5"))
    await expect(section.locator("summary")).to_contain_text("≥")
    await expect(section).to_contain_text("at least these")


@pytest.mark.parametrize("width", [1600, 390])
async def test_totals_of_the_page_fit(view: ExecutionPage, width: int) -> None:
    await view.page.set_viewport_size({"width": width, "height": 1000})
    await view.store(counted("3"))
    section, _, _ = await totals(view)
    assert await section.evaluate("box => box.scrollWidth <= box.clientWidth")


# Costs


PRICES = CostConfig.model_validate(
    {
        "basis": "estimated",
        "currency": "USD",
        "input_per_million": 2,
        "output_per_million": 10,
        "prices_of": "2027-01-02",
    }
)


async def store_with(view: ExecutionPage, record: RunRecord, cost: CostConfig | None) -> None:
    """As Nexus does it, with what the configuration says about the model."""
    costs = {("ollama", MODEL): cost} if cost else {}
    view.write(to_json(record, NAMES, datetime.now(UTC), costs))
    await view.page.locator("#activity-refresh").click()


async def test_cost_of_a_local_model_is_zero_metered(view: ExecutionPage) -> None:
    await store_with(view, counted("3", tool_calls=()), CostConfig(basis="zero_metered"))
    data, text = await usage_of(view, "3")
    assert data["cost"] == cost_of(zero_metered_model_calls=3, complete=True)
    assert "Cost: 3 model calls zero metered" in text
    assert "Electricity and hardware are not included" in text
    line = view.page.locator("#activity-usage summary")
    await expect(line).to_contain_text("Cost: 3 model calls zero metered")


async def test_estimated_cost_is_the_same_everywhere(view: ExecutionPage) -> None:
    await store_with(view, counted("3", tool_calls=()), PRICES)
    data, text = await usage_of(view, "3")
    # 2,700 tokens of input and 120 of output.
    [estimate] = data["cost"]["estimated"]
    assert (estimate["currency"], estimate["model_calls"]) == ("USD", 3)
    assert estimate["amount"] == pytest.approx(0.0066)
    assert data["cost"]["complete"]
    each = [call["cost"] for group in data["usage"]["by_purpose"] for call in group["calls"]]
    assert sum(cost["amount"] for cost in each) == pytest.approx(0.0066)
    assert "Cost: 0.0066 USD estimated, from 3 model calls" in text
    assert "with prices of 2027-01-02" in text
    assert "and no bill" in text
    section, _, _ = await totals(view)
    await expect(section.locator("summary")).to_contain_text("0.0066 USD estimated")

    # What is not known makes the sum a lower limit, and is never 0.
    await store_with(view, counted("5", tool_calls=()), None)
    await expect(section.locator("summary")).to_contain_text(
        "≥ 0.0066 USD estimated, from 3 model calls · 3 model calls not known"
    )


async def test_cost_is_not_claimed_without_a_request(view: ExecutionPage) -> None:
    await view.store(turns=[searched_turn()])
    root = await open_turn(view, "3", NAME)
    await expect(root).to_contain_text("Not known without the record of the request")


def credited(name: str, credits: float | None, outcome: Any = "completed") -> ToolCallRecord:
    return replace(SEARCH, name=name, outcome=outcome, configured_credits=credits)


async def test_configured_credits_of_a_request_and_of_the_page(view: ExecutionPage) -> None:
    calls = (
        credited("tavily__tavily_search", 1),
        credited("tavily__tavily_search", 1, "failed"),
        credited("maps__find", 0.5),
        credited("maps__find", None),
        credited("maps__find", None, "not_executed"),
    )
    await view.store(counted("3", tool_calls=calls), counted("5", tool_calls=calls[:1]))
    root = await open_request(view, "3", NAME)
    panel = root.get_by_role("tabpanel", name=NAME)
    await expect(panel).to_contain_text("Completed · 1 credit, configured")
    await expect(panel).to_contain_text("Completed · 0.5 credits, configured")
    await expect(panel).to_contain_text("Completed · no credits recorded")
    await expect(panel).to_contain_text("Not executed · no credits used")
    sums = "maps: ≥ 0.5 credits, from 1 of 2 calls · tavily: 2 credits, from 2 calls"
    await expect(panel).to_contain_text(sums)
    await expect(panel).to_contain_text("configured by you, and not reported by the service")
    data, text = await usage_of_open(view, root)
    assert sums in text
    tools = data["usage"]["tool_calls"]
    assert [each["configured_credits"] for each in tools["calls"]] == [1, 1, 0.5, None, None]
    maps, tavily = tools["configured_credits_by_server"]
    assert (maps["credits"], maps["complete"]) == (0.5, False)
    assert tavily == {
        "server": "tavily",
        "credits": 2,
        "credited_calls": 2,
        "tool_calls": 2,
        "complete": True,
    }
    # The totals are the sum of the requests.
    section, *_ = await totals(view)
    await expect(section).to_contain_text("Configured credits by MCP server")
    await expect(section.locator(".facts dt")).to_have_text(["maps", "tavily"])
    await expect(section.locator(".facts dd")).to_have_text(
        ["≥ 0.5 credits, from 1 of 2 calls", "3 credits, from 3 calls"]
    )


async def test_credits_are_shown_for_a_tool_that_was_called_by_hand(view: ExecutionPage) -> None:
    by_hand = replace(credited("tavily__tavily_search", 1), requested_by=None, result_sent_to=None)
    record = counted(
        "3", tool_calls=(by_hand,), earlier_model_calls=(), model_call=None, route=None
    )
    await view.store(replace(record, route_attempts=(), origin="experiment"))
    section = view.page.locator("#activity-usage")
    await expect(section.locator("summary")).to_contain_text("tavily: 1 credit, from 1 call")
