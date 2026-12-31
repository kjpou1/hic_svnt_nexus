"""Tool calls between the harness and a provider. Nothing is executed, and no network is used."""

import json
import logging
from contextlib import aclosing
from typing import Any

import httpx
import pytest
from fixtures.inference import ScriptedProvider, check_finished_stream
from fixtures.ollama import PROFILE, SECRET, Body, Service, end, line, text

from hic_svnt_nexus.core.config import OllamaOptions
from hic_svnt_nexus.harness.context import (
    LOCAL_USER,
    ClientId,
    RunContext,
    RunId,
    RunRequest,
    Turn,
)
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.events import AnswerDelta, ModelStarted, RunFailed, RunFailure
from hic_svnt_nexus.harness.generation import GenerationPolicy, ModelCall, build_request
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceError,
    InferenceEvent,
    InferenceFinished,
    InferenceRequest,
    InferenceStarted,
    Message,
    TextDelta,
    ToolCall,
)
from hic_svnt_nexus.harness.records import RunClock
from hic_svnt_nexus.harness.router import PhraseRouter
from hic_svnt_nexus.harness.tools.contract import ToolDefinition
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider, _build_payload
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.skills.registry import SkillRegistry

OPTIONS = GenerationOptions(max_output_tokens=64)
SCHEMA = {"type": "object", "properties": {"days": {"type": "integer"}}, "required": ["days"]}
CLOCK = ToolDefinition("clock", "Tells the time.", {"type": "object", "properties": {}})
ADD = ToolDefinition("add_days", "Adds days.", SCHEMA)
ASK = Message("user", "What day is it in two days?")
OFFER = InferenceRequest((ASK,), OPTIONS, tools=(CLOCK, ADD))
STARTED = InferenceStarted("local", "small")
STOP = InferenceFinished("stop")
A, B = ToolCall("a", "clock", {}), ToolCall("b", "add_days", {"days": 2})


def result(id: str, content: str = "done") -> Message:
    return Message("tool", content, tool_call_id=id)


def asked(*calls: ToolCall, content: str = "") -> Message:
    return Message("assistant", content, calls)


# The contract


def test_all_calls_and_the_text_beside_them_are_represented() -> None:
    messages = (ASK, asked(A, B, content="Let me see."), result("a"), result("b"))
    request = InferenceRequest(messages, OPTIONS, tools=(CLOCK, ADD))
    assert request.messages[1].tool_calls == (A, B)
    assert request.messages[1].content == "Let me see."
    # Several rounds, whose ids need not differ. The last one may offer no tools.
    InferenceRequest((*messages, asked(A), result("a")), OPTIONS)
    InferenceRequest((*messages, Message("assistant", "Friday."), ASK), OPTIONS)


@pytest.mark.parametrize(
    "messages",
    [
        pytest.param((asked(A, B), result("a")), id="one call dropped"),
        pytest.param((asked(A, B), result("a"), ASK), id="dropped before a question"),
        pytest.param((asked(A), ASK), id="all dropped"),
        pytest.param((asked(A, B), result("b"), result("a")), id="other order"),
        pytest.param((asked(A), result("a"), result("a")), id="answered twice"),
        pytest.param((asked(A), result("x")), id="unknown id"),
        pytest.param((result("a"),), id="without a call"),
        pytest.param((asked(A, A), result("a"), result("a")), id="same id twice"),
        pytest.param((asked(A),), id="ends with a call"),
    ],
)
def test_each_call_needs_its_result(messages: tuple[Message, ...]) -> None:
    with pytest.raises(ValueError, match="message"):
        InferenceRequest((ASK, *messages), OPTIONS)


def test_values_that_mean_nothing_are_refused() -> None:
    for id, name in (("", "clock"), ("a", "")):
        with pytest.raises(ValueError, match="needs an id and a name"):
            ToolCall(id, name, {})
    for role, id in (("tool", None), ("tool", ""), ("user", "a"), ("assistant", "a")):
        with pytest.raises(ValueError, match="it is a result"):
            Message(role, "x", tool_call_id=id)  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError, match="only a message of the assistant"):
        Message("user", "x", (A,))
    with pytest.raises(ValueError, match="names of the tools"):
        InferenceRequest((ASK,), OPTIONS, tools=(CLOCK, CLOCK))


# One call of a model


def model_call(*script: InferenceEvent, request: InferenceRequest = OFFER) -> ModelCall:
    provider = ScriptedProvider(*script)
    return ModelCall(provider, request, RunId("r"), RunClock.start(), "conversation")


async def consume(call: ModelCall) -> list[object]:
    async with aclosing(call.events()) as events:
        return [event async for event in events]


async def test_a_model_may_ask_for_tools_without_text() -> None:
    call = model_call(STARTED, A, B, STOP)
    # A call is no event of the run: nothing has happened yet.
    assert await consume(call) == [ModelStarted(RunId("r"), "local", "small")]
    assert (call.answer, call.tool_calls) == ("", (A, B))
    assert call.record is not None and call.record.outcome == "completed"


async def test_text_and_calls_of_one_answer_are_both_kept() -> None:
    call = model_call(STARTED, TextDelta("Let "), A, TextDelta("me see."), B, STOP)
    events = await consume(call)
    assert events[1:] == [AnswerDelta(RunId("r"), "Let "), AnswerDelta(RunId("r"), "me see.")]
    assert (call.answer, call.tool_calls) == ("Let me see.", (A, B))


@pytest.mark.parametrize(
    ("script", "request_", "code"),
    [
        pytest.param(
            (STARTED, A, STOP), InferenceRequest((ASK,), OPTIONS), "model_failed", id="no"
        ),
        pytest.param((STARTED, A, A, STOP), OFFER, "model_failed", id="same id"),
        pytest.param((A, STARTED, STOP), OFFER, "model_failed", id="before the start"),
        pytest.param((STARTED, STOP, A), OFFER, "model_failed", id="after the end"),
        pytest.param((STARTED, STOP), OFFER, "model_failed", id="neither text nor call"),
        pytest.param(
            (STARTED, A, InferenceFinished("length")), OFFER, "answer_truncated", id="cut off"
        ),
    ],
)
async def test_answers_that_cannot_be_used(
    script: tuple[InferenceEvent, ...], request_: InferenceRequest, code: str
) -> None:
    with pytest.raises(RunFailure) as caught:
        await consume(model_call(*script, request=request_))
    assert caught.value.code == code


async def test_calls_and_results_do_not_count_as_history() -> None:
    before = (Message("system", "S"), Message("user", "hi"), Message("assistant", "hey"))
    messages = (*before, ASK, asked(A), result("a", "x" * 99))
    call = model_call(STARTED, TextDelta("x"), STOP, request=InferenceRequest(messages, OPTIONS))
    await consume(call)
    assert call.record is not None
    assert (call.record.history_turns_sent, call.record.history_characters_sent) == (1, 5)


async def test_runs_offer_no_tools_and_commit_nothing_if_a_call_arrives() -> None:
    provider = ScriptedProvider(STARTED, TextDelta("Let me see."), A, STOP)
    store = InMemoryConversationStore()
    policy = GenerationPolicy("Be brief.")
    engine = AgentEngine(
        PhraseRouter({}), SkillRegistry(), store, provider=provider, generation=policy
    )
    id = store.create()
    async with engine.open_run(RunRequest(id, ClientId("test"), "Hello")) as events:
        last = [event async for event in events][-1]
    assert isinstance(last, RunFailed) and last.code == "model_failed"
    assert store.claim(id).history == ()
    context = RunContext(RunId("r"), id, ClientId("t"), LOCAL_USER, "x", (Turn("a", "b"),))
    for request in (*provider.requests, build_request(context, policy)):
        assert request.tools == ()
        assert not any(message.tool_calls or message.tool_call_id for message in request.messages)


# Ollama: what is sent


def test_definitions_calls_and_results_are_translated() -> None:
    messages = (ASK, asked(A, B, content="Hm."), result("a", "noon"), result("b", "Friday"))
    request = InferenceRequest(messages, OPTIONS, tools=(ADD,))
    payload = _build_payload("m", request, OllamaOptions())
    assert payload["tools"] == [
        {
            "type": "function",
            "function": {"name": "add_days", "description": "Adds days.", "parameters": SCHEMA},
        }
    ]
    assert payload["messages"] == [
        {"role": "user", "content": ASK.content},
        {
            "role": "assistant",
            "content": "Hm.",
            "tool_calls": [
                {"id": "a", "function": {"index": 0, "name": "clock", "arguments": {}}},
                {"id": "b", "function": {"index": 1, "name": "add_days", "arguments": {"days": 2}}},
            ],
        },
        {"role": "tool", "content": "noon", "tool_name": "clock", "tool_call_id": "a"},
        {"role": "tool", "content": "Friday", "tool_name": "add_days", "tool_call_id": "b"},
    ]


def test_a_request_without_tools_is_sent_byte_for_byte_as_before() -> None:
    """Compared with the bytes of the version before tools, including the order of the keys."""
    request = InferenceRequest(
        (
            Message("system", "S è"),
            Message("user", "a"),
            Message("assistant", "b"),
            Message("user", "c "),
        ),
        GenerationOptions(7, 0.5, 3, 1.5),
        {"type": "object"},
    )
    payload = _build_payload("m", request, OllamaOptions(think=True, num_ctx=9))
    assert httpx.Request("POST", "http://x", json=payload).content.decode() == (
        '{"model":"m","messages":[{"role":"system","content":"S è"},{"role":"user","content":"a"},'
        '{"role":"assistant","content":"b"},{"role":"user","content":"c "}],"stream":true,'
        '"options":{"num_predict":7,"temperature":0.5,"seed":3,"presence_penalty":1.5,"num_ctx":9},'
        '"think":true,"format":{"type":"object"}}'
    )


# Ollama: what arrives


async def receive(service: Service, request: InferenceRequest = OFFER) -> list[InferenceEvent]:
    async with aclosing(service.provider.stream(request)) as events:
        return [event async for event in events]


def called(name: object = "clock", arguments: object = None, **more: object) -> dict[str, object]:
    return {"function": {"name": name, "arguments": arguments or {}}, **more}


async def test_recorded_calls() -> None:
    """Shortened from EXP-019: two calls in two records, and ``stop`` as the reason."""
    service = Service(
        Body(
            b'{"message":{"role":"assistant","content":"","tool_calls":[{"id":"call_1phwly6g",'
            b'"function":{"index":0,"name":"get_current_datetime","arguments":{}}}]},"done":false}\n'
            b'{"message":{"role":"assistant","content":"","tool_calls":[{"id":"call_st98kqjw",'
            b'"function":{"index":1,"name":"add_days","arguments":{"date":"2023-10-25","days":2}}}]},'
            b'"done":false}\n'
            b'{"message":{"role":"assistant","content":""},"done":true,"done_reason":"stop"}\n'
        )
    )
    events = await receive(service)
    check_finished_stream(events)
    assert events[1:] == [
        ToolCall("call_1phwly6g", "get_current_datetime", {}),
        ToolCall("call_st98kqjw", "add_days", {"date": "2023-10-25", "days": 2}),
        STOP,
    ]


async def test_text_and_several_calls_in_one_record_and_in_the_last_one() -> None:
    first = text("Hm.", tool_calls=[called(id="a"), called("add_days", {"days": 2}, id="b")])
    last = end(message={"role": "assistant", "content": "", "tool_calls": [called(id="c")]})
    events = await receive(Service(Body(line(first) + line(last))))
    assert events[1:] == [TextDelta("Hm."), A, B, ToolCall("c", "clock", {}), STOP]


async def test_calls_without_an_id_get_one_that_can_be_answered() -> None:
    calls = [called(), called(id=None), called(id="")]
    service = Service(Body(line(text("", tool_calls=calls)) + line(end())))
    received = [event for event in await receive(service) if isinstance(event, ToolCall)]
    assert len({call.id for call in received}) == 3
    answers = [result(call.id) for call in received]
    InferenceRequest((ASK, asked(*received), *answers), OPTIONS)


@pytest.mark.parametrize(
    "call",
    [
        {},
        {"function": None},
        {"function": "clock"},
        {"function": {"arguments": {}}},
        {"function": {"name": "", "arguments": {}}},
        {"function": {"name": 1, "arguments": {}}},
        {"function": {"name": "clock"}},
        {"function": {"name": "clock", "arguments": None}},
        {"function": {"name": "clock", "arguments": "{}"}},
        {"function": {"name": "clock", "arguments": [1]}},
        {"id": 1, "function": {"name": "clock", "arguments": {}}},
        {"id": "\ud800", "function": {"name": "clock", "arguments": {}}},
        {"function": {"name": "\ud800", "arguments": {}}},
        {"function": {"name": "clock", "arguments": {"a": [{"b": "\udfff"}]}}},
        {"function": {"name": "clock", "arguments": {"\ud800": 1}}},
    ],
    ids=str,
)
async def test_malformed_calls_fail_without_their_content(
    call: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    body = Body(line(text(SECRET, tool_calls=[called(id="fine"), call])) + line(end()))
    service = Service(body)
    received: list[InferenceEvent] = []
    with pytest.raises(InferenceError, match="invalid_response") as caught:
        async for event in service.provider.stream(OFFER):
            received.append(event)
    # Not even the first call, which was right: the record as a whole cannot be trusted.
    assert len(received) == 1
    assert body.closed
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert SECRET not in caplog.text


async def test_an_endless_number_is_malformed() -> None:
    # Python reads it as infinity, which cannot be sent back.
    record = line(text("", tool_calls=[called(arguments={"a": 5})])).replace(b": 5}", b": 1e999}")
    assert b"1e999" in record
    with pytest.raises(InferenceError, match="invalid_response"):
        await receive(Service(Body(record + line(end()))))


async def test_names_and_arguments_that_make_no_sense_are_passed_on() -> None:
    """Whoever executes a call has to answer it, so that the model learns of its mistake."""
    odd = called("invented", {"days": "two", "x": None}, id="a")
    events = await receive(Service(Body(line(text("", tool_calls=[odd])) + line(end()))))
    assert events[1] == ToolCall("a", "invented", {"days": "two", "x": None})


async def test_two_rounds_over_http() -> None:
    """A call comes back to the service with its result, under the same id."""
    sent: list[dict[str, Any]] = []
    answers = [line(text("", tool_calls=[called(id="call_9")])), line(text("Noon."))]

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, stream=Body(answers[len(sent) - 1], line(end())))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = OllamaProvider(client, PROFILE)
        first = ModelCall(provider, OFFER, RunId("r"), RunClock.start(), "conversation")
        await consume(first)
        messages = (*OFFER.messages, asked(*first.tool_calls), result("call_9", "12:00"))
        # The last round may offer nothing, although there were calls before.
        request = InferenceRequest(messages, OPTIONS)
        second = ModelCall(provider, request, RunId("r"), RunClock.start(), "conversation")
        await consume(second)
    assert (second.answer, second.tool_calls) == ("Noon.", ())
    assert "tools" in sent[0] and "tools" not in sent[1]
    assert sent[1]["messages"][1]["tool_calls"][0]["id"] == "call_9"
    assert sent[1]["messages"][2]["tool_call_id"] == "call_9"
