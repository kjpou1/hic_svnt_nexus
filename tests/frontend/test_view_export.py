"""Copies of Execution and Performance, as text, as JSON and as an image."""

import base64
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from playwright.async_api import Locator, expect
from test_execution import (
    NAMES,
    NOT_UNDERSTOOD,
    REFUSED,
    STOPPED,
    WORDS,
    ExecutionPage,
    call,
    cancelled_conversation,
    conversation,
    deterministic,
    failed_conversation,
    prepared,
    searched,
    translation,
    turn,
    view,
)

from hic_svnt_nexus.harness.context import ClientId
from hic_svnt_nexus.harness.records import RunRecord, ToolCallRecord
from hic_svnt_nexus.observability.jsonl import to_json
from hic_svnt_nexus.voice.models import StageRecord, VoiceTurnRecord

__all__ = ["view"]  # The fixture of the other file.

pytestmark = pytest.mark.asyncio(loop_scope="session")

DONKEY: dict[str, Any] = {"client_id": ClientId("donkey")}
VIEWS = ("Execution", "Performance")
# The harness took long enough for the request with a search.
STAGES = (
    StageRecord("listening", 0.0, 5.84),
    StageRecord("stt", 5.84, 1.11),
    StageRecord("run", 6.95, 4.01),
    StageRecord("tts", 10.96, 2.26),
    StageRecord("playback", 13.22, 7.39),
)


def searched_turn(letter: str = "3") -> VoiceTurnRecord:
    return replace(turn(letter), seconds=20.63, stages=STAGES)


# Each browser has other permissions, and the real clipboard is shared with the whole computer.
CLIPBOARD = """() => {
  window.copies = [];
  const keep = async (blob) => {
    const bytes = new Uint8Array(await blob.arrayBuffer());
    window.copies.push([blob.type, btoa(Array.from(bytes, (b) => String.fromCharCode(b)).join(""))]);
  };
  const clipboard = {
    writeText: (text) => keep(new Blob([text], { type: "text/plain" })),
    write: async ([{ items }]) => { for (const made of Object.values(items)) await keep(await made); },
  };
  Object.defineProperty(navigator, "clipboard", { value: clipboard, configurable: true });
  window.ClipboardItem = class { constructor(items) { this.items = items; } };
}"""

# What is in an image: its size, its background, and whether anything is at its edges.
LOOK = """async (data) => {
  const image = new Image();
  image.src = `data:image/png;base64,${data}`;
  await image.decode();
  const canvas = document.createElement("canvas");
  [canvas.width, canvas.height] = [image.naturalWidth, image.naturalHeight];
  const context = canvas.getContext("2d");
  context.drawImage(image, 0, 0);
  const { width, height } = canvas;
  const background = [...context.getImageData(4, 4, 1, 1).data];
  const isEmpty = (x, y, w, h) => {
    const { data } = context.getImageData(x, y, w, h);
    return data.every((value, index) => Math.abs(value - background[index % 4]) <= 2);
  };
  return {
    width, height, background,
    margins: [isEmpty(0, 0, width, 20), isEmpty(0, height - 20, width, 20), isEmpty(0, 0, 20, height), isEmpty(width - 20, 0, 20, height)],
    hasEnd: !isEmpty(0, height - 120, width, 100),
  };
}"""


def copies(root: Locator, name: str) -> Locator:
    return root.get_by_role("group", name=f"Copy {name}", exact=True)


async def copy(
    view: ExecutionPage, root: Locator, name: str, form: str, feedback: str = ""
) -> bytes:
    """Press a button, and return what is in the clipboard then."""
    await view.page.evaluate(CLIPBOARD)
    group = copies(root, name)
    button = group.get_by_role("button", name=f"Copy {name} as {form}, without what was said")
    await button.click()
    await expect(group.get_by_role("status")).to_have_text(feedback or f"Copied as {form}")
    [[kind, data]] = await view.page.evaluate("window.copies")
    assert kind == ("image/png" if form == "image" else "text/plain")
    return base64.b64decode(data)


async def open_request(view: ExecutionPage, letter: str, name: str) -> Locator:
    await view.page.locator(f'#activity-rows tr[data-key^="{letter * 8}"]').click()
    await view.show(name)
    return view.detail


async def open_turn(view: ExecutionPage, letter: str, name: str) -> Locator:
    root = view.page.locator(f'#history-turns [data-turn="{letter * 32}"]')
    await root.locator("summary").first.click()
    await root.get_by_role("tab", name=name).click()
    return root


async def as_json(view: ExecutionPage, root: Locator, name: str) -> Any:
    return json.loads(await copy(view, root, name, "JSON"))


async def look(view: ExecutionPage, image: bytes) -> Any:
    found = await view.page.evaluate(LOOK, base64.b64encode(image).decode())
    # Nothing touches an edge, so nothing was cut off there, and the end is not empty.
    assert found["margins"] == [True] * 4, found
    assert found["hasEnd"], found
    return found


def labels(steps: list[Any]) -> list[str]:
    return [name for step in steps for name in (step["label"], *labels(step["steps"]))]


WHOLE_TURN = [
    "Wake word “alexa”",
    "Listening",
    "Speech recognition",
    "Harness",
    "PhraseRouter",
    "LLMRouter",
    "General question",
    "Model call 1",
    "Tool call 1 · web__search",
    "Tool call 2 · web__search",
    "Model call 2",
    "Speech synthesis",
    "Playback",
    "Answered",
]


# From both sides


@pytest.mark.parametrize("opened", ["request", "turn"])
async def test_a_voice_turn_is_the_same_from_both_sides(view: ExecutionPage, opened: str) -> None:
    await view.store(searched("3", **DONKEY), turns=[searched_turn()])
    opening = open_request if opened == "request" else open_turn
    root = await opening(view, "3", "Execution")
    await expect(root.locator(".flow").first).to_contain_text("Tool call 1")
    await expect(root.locator(".flow").first).to_contain_text("Playback")
    assert await root.locator(".flow strong").all_inner_texts() == WHOLE_TURN

    execution = await as_json(view, root, "Execution")
    assert labels(execution["steps"]) == WHOLE_TURN
    assert (execution["run_id"], execution["voice_turn"]["turn_id"]) == ("3" * 32, "3" * 32)
    assert execution["not_complete_because"] is None
    text = (await copy(view, root, "Execution", "text")).decode()
    text = text[text.index("Steps, in their order") :]
    places = [text.index(f" {label}") for label in WHOLE_TURN]
    assert places == sorted(places)

    await root.get_by_role("tab", name="Performance").click()
    panel = root.get_by_role("tabpanel", name="Performance")
    await expect(panel).to_contain_text("Waterfall")
    await expect(panel).to_contain_text("Tool call 1")
    performance = (await as_json(view, root, "Performance"))["measurements"]
    rows = performance["waterfall"]
    assert [row["kind"] for row in rows if row["depth"] == 0] == [
        "listening",
        "stt",
        "other",
        "tts",
        "playback",
    ]
    parts = performance["distribution"]["parts"]
    assert sum(part["seconds"] for part in parts) == pytest.approx(20.63)
    assert sum(part["share"] for part in parts) == pytest.approx(1)
    assert len(performance["reported_by_service"]) == 3
    text = (await copy(view, root, "Performance", "text")).decode()
    for title in (
        "Summary",
        "Duration of each stage",
        "Distribution of measured time",
        "Waterfall, 0 to 20.63 s",
        "Reported by the service",
    ):
        assert title in text


async def test_an_expired_request_is_told_and_not_taken_for_zero(view: ExecutionPage) -> None:
    await view.store(turns=[searched_turn()])
    root = await open_turn(view, "3", "Execution")
    await expect(root).to_contain_text("The request of this voice turn is not among the stored")
    execution = await as_json(view, root, "Execution")
    assert "not among the stored ones" in execution["not_complete_because"]
    assert execution["request"] is None
    assert execution["run_id"] == "3" * 32
    [harness] = [step for step in execution["steps"] if step["label"] == "Harness"]
    assert (harness["steps"], harness["seconds"]) == ([], 4.01)
    text = (await copy(view, root, "Execution", "text")).decode()
    assert "Not complete: The request of this voice turn is not among" in text

    await root.get_by_role("tab", name="Performance").click()
    panel = root.get_by_role("tabpanel", name="Performance")
    await expect(panel).to_contain_text("Harness, its steps not known")
    data = (await as_json(view, root, "Performance"))["measurements"]
    assert data["summary"]["request_in_harness_seconds"] is None
    assert data["reported_by_service"] is None  # And not an empty list, which would mean none.
    shares = {part["kind"]: part["seconds"] for part in data["distribution"]["parts"]}
    assert shares["harness"] == pytest.approx(4.01)
    await look(view, await copy(view, root, "Performance", "image"))

    # It is found later, such as after a slow disk.
    await view.store(searched("3", **DONKEY))
    await panel.get_by_role("button", name="Look again").click()
    await expect(panel).to_contain_text("Tool call 1")
    assert (await as_json(view, root, "Performance"))["not_complete_because"] is None


async def test_an_expired_turn_is_told_in_the_copies_of_its_request(view: ExecutionPage) -> None:
    await view.store(conversation("c", **DONKEY))
    root = await open_request(view, "c", "Execution")
    await expect(root.locator(".flow-status")).to_contain_text("No voice turn is stored")
    data = await as_json(view, root, "Execution")
    assert "No voice turn is stored" in data["not_complete_because"]
    assert data["voice_turn"] is None
    assert "Not complete: No voice turn" in (await copy(view, root, "Execution", "text")).decode()


async def test_requests_that_cannot_be_read_are_no_expired_ones(view: ExecutionPage) -> None:
    await view.page.route(
        "**/api/activity?period=all&run=*", lambda route: route.fulfill(status=503, json={})
    )
    await view.store(turns=[searched_turn()])
    root = await open_turn(view, "3", "Execution")
    await expect(root).to_contain_text("The request could not be looked up")
    data = await as_json(view, root, "Execution")
    assert "could not be looked up" in data["not_complete_because"]


async def test_a_turn_without_a_request_lacks_nothing(view: ExecutionPage) -> None:
    await view.store(turns=[turn("4", **NOT_UNDERSTOOD)])
    for name in VIEWS:
        root = view.page.locator(f'#history-turns [data-turn="{"4" * 32}"]')
        if name == "Execution":
            await open_turn(view, "4", name)
        else:
            await root.get_by_role("tab", name=name).click()
        data = await as_json(view, root, name)
        assert (data["run_id"], data["not_complete_because"]) == (None, None)
        assert "only 42% sure" in (await copy(view, root, name, "text")).decode()
        await look(view, await copy(view, root, name, "image"))
    assert not [url for url in view.asked if "period=all&run=" in url]


async def test_nothing_is_copied_before_the_other_record_was_looked_for(
    view: ExecutionPage,
) -> None:
    held: list[Any] = []
    await view.page.route("**/api/activity?period=all&run=*", lambda route: held.append(route))
    await view.store(searched("3", **DONKEY), turns=[searched_turn()])
    root = await open_turn(view, "3", "Execution")
    buttons = copies(root, "Execution").locator(".icon-button")
    await expect(buttons).to_have_count(3)
    for number in range(3):
        await expect(buttons.nth(number)).to_be_disabled()
    await held[0].continue_()
    for number in range(3):
        await expect(buttons.nth(number)).to_be_enabled()
    assert labels((await as_json(view, root, "Execution"))["steps"]) == WHOLE_TURN


# Content


@pytest.mark.parametrize("name", VIEWS)
async def test_copies_have_nothing_that_was_said(view: ExecutionPage, name: str) -> None:
    """Not even if a record had it: each field of a copy is named."""
    stored: Any = to_json(searched("3", **DONKEY), NAMES, datetime.now(UTC))
    await view.store(turns=[searched_turn()])
    view.write(stored)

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
    root = await open_turn(view, "3", name)
    await expect(root.get_by_role("tabpanel", name=name)).to_contain_text("Tool call 1")
    view.asked.clear()
    text = (await copy(view, root, name, "text")).decode()
    data = (await copy(view, root, name, "JSON")).decode()
    await copy(view, root, name, "image")
    assert WORDS not in text + data
    assert "contains nothing that was said" in text
    assert json.loads(data)["contains_conversation_text"] is False
    # A copy asks for nothing, and above all not for what was said.
    assert not [url for url in view.asked if "/api/" in url and "run=" in url]
    assert not [url for url in view.asked if "/api/inference" in url]


async def test_zero_unknown_and_not_started_are_told_apart(view: ExecutionPage) -> None:
    loaded = call("3", "conversation", 1.11, 0.0, first_text_seconds=0.0)
    await view.store(conversation("c", model_call=loaded))
    record: Any = to_json(searched("3"), NAMES, datetime.now(UTC))
    record["model_call"]["measured_by_nexus"]["seconds"] = None
    record["tool_calls"].append(
        record["tool_calls"][0]
        | {"outcome": "not_executed", "reason": "repeated", "offset_seconds": None, "seconds": None}
    )
    view.write(record)
    await view.page.locator("#activity-refresh").click()

    root = await open_request(view, "c", "Execution")
    steps = (await as_json(view, root, "Execution"))["steps"]
    [step] = [each for each in steps if each["label"] == "Conversation model"]
    assert (step["seconds"], step["timing"]) == (0, "measured")
    assert (
        "Conversation model · [done] · 0 ms"
        in (await copy(view, root, "Execution", "text")).decode()
    )

    root = await open_request(view, "3", "Execution")
    steps = (await as_json(view, root, "Execution"))["steps"]
    timing = {each["label"]: (each["seconds"], each["timing"]) for each in steps}
    assert timing["Model call 2"] == (None, "not_recorded")
    assert timing["Tool call 3 · web__search"] == (None, "not_started")
    assert timing["General question"] == (None, "not_applicable")
    text = (await copy(view, root, "Execution", "text")).decode()
    assert "Model call 2 · [done] · not recorded" in text
    assert "Tool call 3 · web__search · [unmatched] · Not started · The same call" in text

    await view.show("Performance")
    data = (await as_json(view, root, "Performance"))["measurements"]
    [row] = [each for each in data["stages"] if each["label"] == "Model call 2"]
    assert row["seconds"] is None
    assert [each["reason"] for each in data["tool_calls_not_started"]] == [
        "limit_reached",
        "repeated",
    ]
    assert "Model call 2: not recorded" in (await copy(view, root, "Performance", "text")).decode()


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (deterministic("a"), "DateTimeSkill"),
        (translation("a"), "Asked qwen3.5:9b: completed, 250 ms of it"),
        (failed_conversation("a"), "Ended at Conversation model"),
        (cancelled_conversation("a"), "Cancelled"),
        (prepared("a"), "Tool preparation"),
    ],
    ids=["skill", "skill-with-model", "failed", "cancelled", "preparation"],
)
async def test_every_kind_of_request_is_copied(
    view: ExecutionPage, record: RunRecord, expected: str
) -> None:
    await view.store(record)
    root = await open_request(view, "a", "Execution")
    assert expected in (await copy(view, root, "Execution", "text")).decode()
    shown = await root.locator(".flow strong").all_inner_texts()
    assert labels((await as_json(view, root, "Execution"))["steps"]) == shown
    await look(view, await copy(view, root, "Execution", "image"))
    await view.show("Performance")
    await look(view, await copy(view, root, "Performance", "image"))


async def test_a_refused_request_is_copied_as_not_measured(view: ExecutionPage) -> None:
    await view.store(REFUSED)
    await view.page.locator("#activity-rows tr").click()
    await view.show("Execution")
    assert labels((await as_json(view, view.detail, "Execution"))["steps"])[-1] == "Refused"
    await view.show("Performance")
    data = await as_json(view, view.detail, "Performance")
    assert data["measurements"] is None
    assert "refused before it ran" in data["not_measured"]
    await look(view, await copy(view, view.detail, "Performance", "image"))


# The image


@pytest.mark.parametrize("name", VIEWS)
async def test_the_image_is_complete_whatever_the_window_shows(
    view: ExecutionPage, name: str
) -> None:
    await view.store(searched("3", **DONKEY), turns=[searched_turn()])
    sizes = []
    for width, height in ((1600, 1000), (390, 500)):
        await view.page.set_viewport_size({"width": width, "height": height})
        await view.page.reload()
        root = await open_turn(view, "3", name)
        await expect(root.get_by_role("tabpanel", name=name)).to_contain_text("Tool call 1")
        found = await look(view, await copy(view, root, name, "image"))
        sizes.append((found["width"], found["height"]))
    # The same image in a small window, and much higher than that.
    assert sizes[0] == sizes[1]
    assert sizes[0][0] == 1120
    assert sizes[0][1] > 2000


# The longest line from top to bottom that stands out at the left side of the flowchart.
LEFT_BORDER = """async (data) => {
  const image = new Image();
  image.src = `data:image/png;base64,${data}`;
  await image.decode();
  const canvas = document.createElement("canvas");
  [canvas.width, canvas.height] = [image.naturalWidth, image.naturalHeight];
  const context = canvas.getContext("2d");
  context.drawImage(image, 0, 0);
  const background = context.getImageData(4, 4, 1, 1).data;
  let longest = 0;
  for (let x = 140; x < 152; x += 1) {
    const { data } = context.getImageData(x, 0, 1, canvas.height);
    let length = 0;
    for (let y = 0; y < canvas.height; y += 1) {
      const difference = [0, 1, 2].reduce((sum, i) => sum + Math.abs(data[y * 4 + i] - background[i]), 0);
      length = difference > 60 ? length + 1 : 0;
      longest = Math.max(longest, length);
    }
  }
  return longest;
}"""


@pytest.mark.parametrize("theme", ["light", "dark"])
async def test_the_image_has_the_frame_around_the_harness(view: ExecutionPage, theme: Any) -> None:
    """A browser does not return every border of its style sheets."""
    await view.page.emulate_media(color_scheme=theme)
    await view.store(searched("3", **DONKEY), turns=[searched_turn()])
    root = await open_turn(view, "3", "Execution")
    await expect(root.get_by_role("tabpanel", name="Execution")).to_contain_text("Tool call 1")
    image = base64.b64encode(await copy(root=root, view=view, name="Execution", form="image"))
    assert await view.page.evaluate(LEFT_BORDER, image.decode()) > 1000


async def test_attempts_at_a_busy_model_are_opened_in_every_copy(view: ExecutionPage) -> None:
    def busy_run(letter: str, count: int) -> RunRecord:
        attempts = [
            call(digit, "conversation", 3.01 + 0.1 * number, 0.01, outcome="busy", **STOPPED)
            for number, digit in enumerate("abcdef"[:count])
        ]
        asking = searched().earlier_model_calls or ()
        answering = call("4", "conversation", 3.8, 0.2)
        return searched(letter, earlier_model_calls=(*asking, *attempts), model_call=answering)

    await view.store(busy_run("3", 2), busy_run("5", 6))
    heights = []
    root = view.detail
    for letter in "35":
        await open_request(view, letter, "Execution")
        for name in VIEWS:
            await view.show(name)
            found = await look(view, await copy(view, root, name, "image"))
            heights.append(found["height"])
    # Four lines more, although the page has them folded.
    assert heights[2] - heights[0] > 4 * 2 * 15
    assert heights[3] - heights[1] > 4 * 2 * 15 * 2
    await view.show("Execution")
    text = (await copy(view, root, "Execution", "text")).decode()
    assert text.count(": 10 ms") == 6
    steps = (await as_json(view, root, "Execution"))["steps"]
    [busy] = [step for step in steps if step["label"] == "Model busy"]
    assert (busy["seconds"], busy["timing"], len(busy["calls"])) == (None, "not_recorded", 6)


@pytest.mark.parametrize("system", ["light", "dark"])
@pytest.mark.parametrize("chosen", ["auto", "light", "dark"])
async def test_the_image_has_the_theme_of_the_page(
    view: ExecutionPage, system: Any, chosen: str
) -> None:
    await view.page.emulate_media(color_scheme=system)
    await view.page.evaluate("theme => localStorage.setItem('nexus-theme', theme)", chosen)
    await view.page.reload()
    await view.store(translation("b"))
    root = await open_request(view, "b", "Performance")
    found = await look(view, await copy(view, root, "Performance", "image"))
    is_dark = (system if chosen == "auto" else chosen) == "dark"
    assert found["background"] == ([24, 29, 32, 255] if is_dark else [255, 255, 255, 255])


async def test_a_long_image_is_smaller_and_never_cut(view: ExecutionPage) -> None:
    """Beyond what a canvas can hold, with its own color at the very end."""
    found = await view.page.evaluate("""async () => {
      const { createImage } = await import("/js/activity/view-image.js");
      const block = (height, color) => {
        const element = document.createElement("div");
        element.style.cssText = `height: ${height}px; background: ${color}`;
        return element;
      };
      const content = [block(100, "rgb(255, 0, 0)"), block(24000, "rgb(0, 255, 0)"), block(100, "rgb(0, 0, 255)")];
      const { blob, scale } = await createImage("Long", [], content);
      const image = await createImageBitmap(blob);
      const canvas = document.createElement("canvas");
      [canvas.width, canvas.height] = [image.width, image.height];
      const context = canvas.getContext("2d");
      context.drawImage(image, 0, 0);
      const colors = [];
      for (let y = 0; y < image.height; y += 2) {
        const color = [...context.getImageData(image.width >> 1, y, 1, 1).data].slice(0, 3).join();
        if (["255,0,0", "0,255,0", "0,0,255"].includes(color) && colors.at(-1) !== color) colors.push(color);
      }
      return { scale, width: image.width, height: image.height, colors };
    }""")
    assert found["colors"] == ["255,0,0", "0,255,0", "0,0,255"]
    assert found["height"] <= 16384
    assert 0.3 < found["scale"] < 0.35
    assert found["width"] == pytest.approx(1120 * found["scale"], abs=1)


async def test_a_lower_resolution_is_told(view: ExecutionPage) -> None:
    record: Any = to_json(searched("3"), NAMES, datetime.now(UTC))
    skipped = {"outcome": "not_executed", "reason": "repeated", "offset_seconds": None}
    record["tool_calls"] += [record["tool_calls"][0] | skipped | {"seconds": None}] * 150
    view.write(record)
    await view.page.locator("#activity-refresh").click()
    root = await open_request(view, "3", "Execution")
    told = "Copied as image, complete but with a lower resolution because of its length"
    await look(view, await copy(view, root, "Execution", "image", told))


async def test_names_cannot_break_the_image(view: ExecutionPage) -> None:
    await view.store(turns=[turn("3", wake_word="<b>&amp;\x01 ]]> </style>", run_id=None)])
    root = await open_turn(view, "3", "Execution")
    await look(view, await copy(view, root, "Execution", "image"))


@pytest.mark.parametrize("problem", ["refused", "no-images", "no-clipboard"])
async def test_an_image_that_cannot_be_copied_is_offered_as_a_file(
    view: ExecutionPage, problem: str, tmp_path: Path
) -> None:
    await view.store(searched("3"))
    root = await open_request(view, "3", "Execution")
    await view.page.evaluate(CLIPBOARD)
    await view.page.evaluate(
        {
            "refused": "navigator.clipboard.write = async () => { throw new Error(); }; void 0",
            "no-images": "window.ClipboardItem = undefined; void 0",
            "no-clipboard": """() => Object.defineProperty(navigator, "clipboard",
                { value: undefined, configurable: true })""",
        }[problem]
    )
    downloads: list[Any] = []
    view.page.on("download", lambda download: downloads.append(download))
    group = copies(root, "Execution")
    offer = group.get_by_role("button", name="Download image")
    await expect(offer).to_be_hidden()
    await group.get_by_role("button", name="as image").click()
    await expect(group.get_by_role("status")).to_have_text(
        "Not copied: the browser did not allow it."
    )
    await expect(offer).to_be_visible()
    # Nothing becomes a file without this click.
    await view.page.wait_for_timeout(300)
    assert not downloads
    async with view.page.expect_download() as found:
        await offer.click()
    download = await found.value
    assert download.suggested_filename == "nexus-execution-33333333.png"
    path = tmp_path / "image.png"
    await download.save_as(path)
    await look(view, path.read_bytes())
    await expect(offer).to_be_hidden()
    await expect(group.get_by_role("status")).to_have_text("Download started as image")


async def test_an_image_that_cannot_be_drawn_is_not_offered(view: ExecutionPage) -> None:
    await view.store(searched("3"))
    root = await open_request(view, "3", "Execution")
    await view.page.evaluate(CLIPBOARD)
    await view.page.evaluate("HTMLCanvasElement.prototype.toBlob = (done) => done(null); void 0")
    group = copies(root, "Execution")
    await group.get_by_role("button", name="as image").click()
    await expect(group.get_by_role("status")).to_have_text(
        "Not copied: the image could not be drawn."
    )
    await expect(group.get_by_role("button", name="Download image")).to_be_hidden()


# A tool call of the Lab


def tried(letter: str = "7", **changes: Any) -> RunRecord:
    tool = ToolCallRecord("9" * 32, None, "web__search", "completed", None, 0.0, 0.9)
    known: dict[str, Any] = {
        "client_id": ClientId("lab"),
        "conversation_id": None,
        "origin": "experiment",
        "response": None,
        "route": None,
        "route_outcome": None,
        "route_attempts": (),
        "earlier_model_calls": (),
        "model_call": None,
        "tool_calls": (tool,),
        "tool_preparation": None,
        "seconds": 0.9,
        "conversation_held_seconds": None,
    }
    return replace(searched(letter), **(known | changes))


async def test_an_experiment_is_shown_as_what_it_was(view: ExecutionPage) -> None:
    await view.store(tried())
    root = await open_request(view, "7", "Execution")
    assert await view.path() == [
        ["Experiment", "start"],
        ["Tool call 1 · web__search", "done"],
        ["Completed", "done"],
    ]
    await expect(root).not_to_contain_text("not recorded")
    text = (await copy(view, root, "Execution", "text")).decode()
    assert "Origin: Experiment" in text
    for name in ("Execution", "Performance", "Usage & Cost"):
        await view.show(name)
        data = await as_json(view, root, name)
        assert (data["request"]["origin"], data["request"]["client_id"]) == ("experiment", "lab")
    await view.show("Performance")
    await expect(root).to_contain_text("From the call of the tool until")
    await expect(root).not_to_contain_text("onversation")
    await view.show("Usage & Cost")
    await expect(root).to_contain_text("Called by hand in the Lab, without a model")
    await view.show("Diagnostics")
    await expect(root).to_contain_text("A person, in the Lab")


async def test_a_failed_experiment_ended_at_its_tool(view: ExecutionPage) -> None:
    tool = ToolCallRecord(
        "9" * 32, None, "web__search", "not_executed", "invalid_arguments", 0.0, 0.01
    )
    await view.store(tried(outcome="failed", tool_calls=(tool,)))
    await open_request(view, "7", "Execution")
    await expect(view.flow).to_contain_text("The arguments were wrong")
    await expect(view.flow).to_contain_text("Ended at Tool call 1 · web__search")
