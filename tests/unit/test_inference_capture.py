"""Capturing responses, and turning reviewed captures into fixtures."""

import asyncio
import json
from collections.abc import Callable
from contextlib import aclosing
from pathlib import Path
from typing import Any

import httpx
import inference_capture
import inference_probe
import promote_capture
import pytest
from fixtures.inference import Pause
from fixtures.ollama import PROFILE, REQUEST, SECRET, STARTED, Body, Step, end, line, text
from fixtures.tasks import running
from inference_capture import CapturingTransport, Recording, ServiceInfo
from promote_capture import PromotionError, approval_code, promote, read_candidate

from hic_svnt_nexus.harness.inference import InferenceError, InferenceEvent, TextDelta
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider

ANSWER = (
    line(text("Caffè ")) + line(text("", thinking="hm")) + b"\r\n" + line(end(eval_count=2))[:-1]
)
MISSING = b'{"error":"model \'x\' not found"}'


def capturing(body: Body, status: int = 200, limit: int = 1024 * 1024) -> CapturingTransport:
    headers = {"Content-Type": "application/x-ndjson", "Set-Cookie": SECRET, "X-Other": SECRET}
    transport = httpx.MockTransport(
        lambda request: httpx.Response(status, headers=headers, stream=body)
    )
    return CapturingTransport(transport, limit)


async def collect(transport: httpx.AsyncBaseTransport) -> list[InferenceEvent | str]:
    """The events of one invocation, and its error code."""
    received: list[InferenceEvent | str] = []
    async with inference_probe.build_client(PROFILE, transport) as client:
        try:
            async for event in OllamaProvider(client, PROFILE).stream(REQUEST):
                received.append(event)
        except InferenceError as err:
            received.append(err.code)
    return received


# The copy


@pytest.mark.parametrize("size", [1, 7, 10_000])
async def test_copy_is_exact_and_changes_nothing(size: int) -> None:
    pieces = [ANSWER[i : i + size] for i in range(0, len(ANSWER), size)]
    transport = capturing(Body(*pieces))
    events = await collect(transport)
    plain = httpx.MockTransport(lambda request: httpx.Response(200, stream=Body(*pieces)))
    assert events == await collect(plain)
    recording = transport.recording
    assert recording.body == ANSWER
    assert [length for _, length in recording.pieces] == [len(piece) for piece in pieces]
    assert recording.state == "complete"
    assert recording.headers == {"content-type": "application/x-ndjson"}


async def test_pieces_are_passed_on_at_once() -> None:
    pause = Pause()
    transport = capturing(Body(line(text("a")), pause, line(end())))
    async with (
        asyncio.timeout(5),
        inference_probe.build_client(PROFILE, transport) as client,
        aclosing(OllamaProvider(client, PROFILE).stream(REQUEST)) as events,
    ):
        assert await anext(events) == STARTED
        assert await anext(events) == TextDelta("a")
        assert not pause.open.is_set()
        assert transport.recording.state == "partial"


async def test_interruption_leaves_a_partial_copy_and_closes_the_response() -> None:
    pause = Pause()
    body = Body(line(text("a")), pause)
    transport = capturing(body)
    async with running(collect(transport), pause.entered) as task:
        task.cancel()
        await asyncio.wait([task], timeout=5)
        assert task.cancelled()
    assert body.closed
    assert transport.recording.state == "partial"
    assert transport.recording.body == line(text("a"))


@pytest.mark.parametrize(
    ("steps", "status", "state"),
    [
        ([line(text("a")), httpx.ReadError("lost")], 200, "partial"),
        ([line(text("a"))], 200, "complete"),
        ([b"not read"], 500, "unread"),
        ([MISSING], 404, "complete"),
    ],
)
async def test_state_of_other_bodies(steps: list[Step], status: int, state: str) -> None:
    transport = capturing(Body(*steps), status)
    await collect(transport)
    assert transport.recording.state == state


async def test_oversized_body_is_still_delivered() -> None:
    transport = capturing(Body(line(text("a")), line(end())), limit=len(line(text("a"))))
    assert len(await collect(transport)) == 3
    assert transport.recording.state == "oversized"
    assert transport.recording.body == line(text("a"))


async def test_a_capture_holds_one_request() -> None:
    transport = capturing(Body(ANSWER))
    await collect(transport)
    with pytest.raises(RuntimeError, match="one request"):
        await collect(transport)


def test_unknown_request_fields_are_not_copied() -> None:
    described = inference_capture._describe_request(b'{"model":"m","key":"%b"}' % SECRET.encode())
    assert described == {"model": "m", "other_fields": 1}


# Metadata


async def read_info(handle: Callable[[httpx.Request], httpx.Response]) -> ServiceInfo:
    async with inference_probe.build_client(PROFILE, httpx.MockTransport(handle)) as client:
        return await inference_capture.read_service_info(client, PROFILE)


async def test_service_info() -> None:
    requested: list[str] = []
    answers = {
        "/api/version": {"version": "0.19.0"},
        "/api/tags": {
            "models": [
                {"name": "private", "digest": "b" * 64},
                {"name": PROFILE.model, "digest": "a" * 64},
            ]
        },
    }

    def handle(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, stream=Body(json.dumps(answers[request.url.path]).encode()))

    assert await read_info(handle) == ServiceInfo("0.19.0", "a" * 64)
    assert requested == ["http://localhost:11434/api/version", "http://localhost:11434/api/tags"]


@pytest.mark.parametrize(
    ("status", "step"),
    [
        (302, b""),
        (200, b"[]"),
        (200, b"x" * (1024 * 1024 + 1)),
        (200, b'{"version":"two words","models":[null,{"name":1}]}'),
        (200, httpx.ReadTimeout("silence")),
    ],
    ids=["redirect", "not an object", "too long", "odd values", "timeout"],
)
async def test_service_info_may_be_unknown(status: int, step: Step) -> None:
    hosts: set[str] = set()

    def handle(request: httpx.Request) -> httpx.Response:
        hosts.add(request.url.host)
        headers = {"Location": "http://elsewhere.invalid/"}
        return httpx.Response(status, headers=headers, stream=Body(step))

    assert await read_info(handle) == ServiceInfo()
    assert hosts == {"localhost"}


async def test_service_info_has_a_time_limit() -> None:
    async def handle(request: httpx.Request) -> httpx.Response:
        await asyncio.Event().wait()
        raise AssertionError

    profile = PROFILE.model_copy(update={"overall_timeout": 0.01})
    async with (
        asyncio.timeout(5),
        inference_probe.build_client(profile, httpx.MockTransport(handle)) as client,
    ):
        assert await inference_capture.read_service_info(client, profile) == ServiceInfo()


# The stored capture


@pytest.fixture
def captures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Store captures elsewhere, from a service that knows only this answer."""
    directory = tmp_path / "captures"
    save = inference_capture.save_capture
    monkeypatch.setattr(
        inference_probe,
        "save_capture",
        lambda *args, **kwargs: save(*args, **kwargs, directory=directory),
    )
    return directory


async def capture(
    monkeypatch: pytest.MonkeyPatch, *steps: Step, status: int = 200, scenario: str = "answer"
) -> Path:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(500)
        return httpx.Response(status, headers={"X-Other": SECRET}, stream=Body(*steps))

    monkeypatch.setattr(inference_probe, "build_transport", lambda: httpx.MockTransport(handle))
    _, _, target = await inference_probe.run_capture(PROFILE, scenario, {"commit": "abc"})
    return target


def read(target: Path) -> dict[str, Any]:
    return json.loads((target / "capture.json").read_bytes())


async def test_stored_capture(captures: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = await capture(monkeypatch, ANSWER)
    assert target.parent == captures
    assert (target / "body.ndjson").read_bytes() == ANSWER
    stored = read(target)
    assert stored["body"]["state"] == "complete"
    assert stored["body"]["longest_record"] == max(map(len, ANSWER.split(b"\n")))
    assert stored["outcome"] == {"reason": "stop", "fragments": 1, "answer_complete": True}
    assert stored["request"]["options"]["num_predict"] == 128
    assert stored["service"]["version"] is None
    everything = (target / "capture.json").read_text()
    for private in (SECRET, "localhost", "11434", "user-agent", "base_url"):
        assert private not in everything.lower()


async def test_interrupted_capture_is_stored_as_such(
    captures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pause = Pause()
    async with running(capture(monkeypatch, line(text("a")), pause), pause.entered) as task:
        task.cancel()
        await asyncio.wait([task], timeout=5)
        assert task.cancelled()
    (target,) = captures.iterdir()  # noqa: ASYNC240 - a test may block
    assert read(target)["body"]["state"] == "partial"
    assert read(target)["outcome"] == {"interrupted": True, "answer_complete": False}
    with pytest.raises(PromotionError, match="not complete: partial"):
        read_candidate(target)


def test_captures_are_ignored_by_git() -> None:
    assert inference_capture.CAPTURES.relative_to(inference_capture.ROOT) == Path("data/captures")
    assert (inference_capture.ROOT / "data/.gitignore").read_text().startswith("*\n")


def test_empty_recording_has_no_longest_record() -> None:
    assert inference_capture.longest_record(Recording().body) == 0


# Promotion


@pytest.fixture
async def candidate(captures: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return await capture(monkeypatch, ANSWER[:20], ANSWER[20:])


async def test_approved_capture_becomes_a_fixture(candidate: Path, tmp_path: Path) -> None:
    files = read_candidate(candidate)
    target = promote(files, "short-answer", approval_code(files), tmp_path / "fixtures")
    assert (target / "body.ndjson").read_bytes() == ANSWER
    assert (target / "capture.json").read_bytes() == (candidate / "capture.json").read_bytes()
    expected = json.loads((target / "expected.json").read_bytes())
    assert expected["pieces"] == ["Caffè "]
    assert expected["usage"]["output_tokens"] == 2
    assert (target / "approved.sha256").read_text().strip() == approval_code(files)


@pytest.mark.parametrize("name", ["body.ndjson", "capture.json", "expected.json"])
async def test_approval_covers_every_file(candidate: Path, tmp_path: Path, name: str) -> None:
    files = read_candidate(candidate)
    approval = approval_code(files)
    files[name] += b" "
    with pytest.raises(PromotionError, match="not for this content"):
        promote(files, "answer", approval, tmp_path)
    assert not (tmp_path / "answer").exists()


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        "../up",
        "/tmp/x",
        "a/b",
        "a\\b",
        "A",
        "a_b",
        "-a",
        "a--b",
        "a\n",
        "è",
        "a" * 65,
    ],
)
async def test_unsafe_names_are_refused(candidate: Path, tmp_path: Path, name: str) -> None:
    files = read_candidate(candidate)
    with pytest.raises(PromotionError, match="a name has"):
        promote(files, name, approval_code(files), tmp_path / "fixtures")
    assert not (tmp_path / "fixtures").exists()


@pytest.mark.parametrize("existing", ["directory", "file", "dangling link"])
async def test_nothing_is_overwritten(candidate: Path, tmp_path: Path, existing: str) -> None:
    target = tmp_path / "answer"
    if existing == "directory":
        target.mkdir()
    elif existing == "file":
        target.write_text("kept")
    else:
        target.symlink_to(tmp_path / "nowhere")
    files = read_candidate(candidate)
    with pytest.raises(PromotionError, match="exists"):
        promote(files, "answer", approval_code(files), tmp_path)
    assert not (tmp_path / "nowhere").exists()
    assert target.is_symlink() or target.is_file() or not list(target.iterdir())


async def test_missing_model_can_become_a_fixture(
    captures: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = read_candidate(await capture(monkeypatch, MISSING, status=404))
    assert json.loads(files["expected.json"]) == {
        "error": "model_not_found",
        "answer_complete": False,
    }


@pytest.mark.parametrize(
    ("body", "status"),
    [(line(text("a")), 200), (b"", 200), (line({"error": "x"}), 200), (b"{}", 404), (b"", 500)],
)
async def test_other_responses_are_refused(
    captures: Path, monkeypatch: pytest.MonkeyPatch, body: bytes, status: int
) -> None:
    with pytest.raises(PromotionError):
        read_candidate(await capture(monkeypatch, body, status=status))


async def test_changed_files_are_refused(candidate: Path) -> None:
    (candidate / "body.ndjson").write_bytes(ANSWER.replace(b"hm", b"HM"))
    with pytest.raises(PromotionError, match="not the one that was captured"):
        read_candidate(candidate)


async def test_disagreement_with_the_adapter_is_refused(candidate: Path) -> None:
    stored = read(candidate)
    stored["outcome"]["fragments"] = 9
    (candidate / "capture.json").write_text(json.dumps(stored))
    with pytest.raises(PromotionError, match="another outcome"):
        read_candidate(candidate)


async def test_review_stores_nothing_and_shows_what_matters(
    captures: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fixtures = tmp_path / "fixtures"
    monkeypatch.setattr(promote_capture, "FIXTURES", fixtures)
    target = await capture(
        monkeypatch, line(text("Caf\x1b", thinking="hm")) + line(end(done_reason="length"))
    )
    assert promote_capture.main([str(target), "cut-off"]) == 0
    shown = capsys.readouterr().out
    assert "message.thinking" in shown
    assert "--- THINKING\nhm" in shown
    assert "NOT a complete conversational answer" in shown
    assert "\x1b" not in shown
    assert f"--approve {approval_code(read_candidate(target))}" in shown
    assert not fixtures.exists()
