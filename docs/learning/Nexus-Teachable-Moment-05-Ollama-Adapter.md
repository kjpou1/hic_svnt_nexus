# Nexus Teachable Moment 05 — Building the Ollama adapter

**Date:** 2026-12-27  
**Milestone:** 03 — Inference & General Conversation  
**Checkpoint:** 03.2B — Native Ollama adapter  
**Status:** Living learning document, extended as each stage is completed. Stages 03.2B.1 to 03.2B.4 were accepted on 2026-12-27. See the closure records for [03.2B.1](../specifications/milestone-03-inference.md#closure-record-for-032b1), [03.2B.2](../specifications/milestone-03-inference.md#closure-record-for-032b2), [03.2B.3](../specifications/milestone-03-inference.md#closure-record-for-032b3) and [03.2B.4](../specifications/milestone-03-inference.md#closure-record-for-032b4). The [specification](../specifications/milestone-03-inference.md#64-checkpoint-032b--native-ollama-adapter) is authoritative.

| Stage | Subject | Here |
|---|---|---|
| 03.2B.1 | Options, request translation, NDJSON parsing | [Section 2](#2-stage-032b1--foundations-without-a-network) |
| 03.2B.2 | Streaming adapter and error normalization | [Section 3](#3-stage-032b2--the-streaming-adapter) |
| 03.2B.3 | Admission, timeouts, cancellation and cleanup | [Section 4](#4-stage-032b3--limits-cancellation-and-cleanup) |
| 03.2B.4 | Live experiments, fixture capture and replay | [What the live experiments added](#stage-032b4--what-the-live-experiments-added); [EXP-005](experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md), [EXP-006](experiments/EXP-006-Admission-Control-and-Concurrent-Generation.md), [EXP-007](experiments/EXP-007-Cancellation-and-Timeout-Recovery.md) |
| 03.2B.5 | Observability and optional LangSmith integration | Not started; follows directly after minimal integration |

> **The overarching lesson is that an agent harness is as much about resource and execution lifecycle management as it is about interacting with language models.**
>
> [Section 5](#5-the-overarching-lesson) explains how the adapter demonstrates this, and what it does not demonstrate.

## 1. Where we are

[Teachable Moment 03](Nexus-Teachable-Moment-03-Streaming-Inference.md) showed what Ollama sends. [Teachable Moment 04](Nexus-Teachable-Moment-04-Inference-Provider-Contract.md) defined what the harness wants to receive. The adapter connects the two:

```text
InferenceRequest --> translate --> HTTP --> bytes --> records --> interpret --> InferenceEvent
                     03.2B.1     03.2B.2            03.2B.1    03.2B.2
```

The first stage builds the two parts that need no network. They are ordinary functions of their input, so tests can cover them completely without a server, a clock or a model.

## 2. Stage 03.2B.1 — Foundations without a network

### Three kinds of settings, three owners

| Setting | Changes | Owner |
|---|---|---|
| Model, endpoint | Per deployment | `InferenceProfile` |
| `max_output_tokens`, `temperature`, `seed` | Per request | `GenerationOptions`, neutral |
| `think`, `num_ctx` | Per deployment, and only Ollama's native API has them in this form | `OllamaOptions`, part of the profile |

Putting `num_ctx` into `GenerationOptions` would have been quick. Every other adapter would then have to explain why it ignores the option. The neutral contract stays small because it holds only what every service can understand.

A profile for another adapter that has `ollama_options` is refused. Ignoring it would be friendlier for a moment and confusing for much longer.

### What a type annotation does not do

`think: bool` looks strict. Pydantic, however, converts by default: `think = 1` becomes `True`, and `num_ctx = true` becomes a context window of 1. Strict mode would refuse these, but also `"false"` from an environment variable, which can only hold text. So two small validators refuse conversions between booleans and numbers, and leave text to Pydantic.

There are two layers of safety, and they catch different mistakes:

| Layer | Catches | Misses |
|---|---|---|
| Pyright | `OllamaOptions(num_predict=1)` in our code | Anything read from a file or variable |
| Pydantic | Wrong values from any source | Nothing at construction, but only when the program runs |

Immutability is checked only at runtime here. Pyright does not see that our settings are frozen, because the shared base class declares it in a way that Pyright does not read.

### Absent, zero and false

This program uses the real translation function. It removes the messages before printing.

```python
import json

from hic_svnt_nexus.core.config import OllamaOptions
from hic_svnt_nexus.harness.inference import GenerationOptions, InferenceRequest, Message
from hic_svnt_nexus.inference.llm.ollama import _build_payload

question = (Message("user", "Why is the sky blue?"),)
silent = InferenceRequest(question, GenerationOptions(max_output_tokens=64))
explicit = InferenceRequest(
    question, GenerationOptions(max_output_tokens=64, temperature=0, seed=0)
)

for request, options in [
    (silent, OllamaOptions()),
    (explicit, OllamaOptions(think=False, num_ctx=4096)),
]:
    payload = _build_payload("qwen3.5:4b", request, options)
    del payload["messages"]
    print(json.dumps(payload))
```

Output:

```text
{"model": "qwen3.5:4b", "stream": true, "options": {"num_predict": 64}}
{"model": "qwen3.5:4b", "stream": true, "options": {"num_predict": 64, "temperature": 0, "seed": 0, "num_ctx": 4096}, "think": false}
```

`None` means "I have no opinion", so the field is absent and Ollama decides. Zero and `False` are opinions. The common shortcut `if value:` treats all three alike. It would silently drop `temperature: 0`, which our experiments relied on, and `think: false`, which would let a thinking model think.

Tests have the same trap: `0 == False` in Python, so comparing dictionaries cannot tell them apart. One test therefore compares JSON text.

### Bytes, chunks, lines, records

A network delivers chunks of bytes. Their boundaries depend on buffers and timing, not on meaning. A chunk may hold half a record, three records, or one byte of `è`.

This program uses the real parser. The separator in the second record is U+2028.

```python
import asyncio
from collections.abc import AsyncIterator

from hic_svnt_nexus.inference.protocols.ndjson import NdjsonError, read_ndjson

STREAM = '{"text":"caffè"}\n{"text":"a\u2028b"}\n{"done":true}\n'.encode()


async def in_pieces(data: bytes, size: int) -> AsyncIterator[bytes]:
    for start in range(0, len(data), size):
        yield data[start : start + size]


async def show(title: str, data: bytes, size: int, limit: int = 100) -> None:
    print(title)
    try:
        async for record in read_ndjson(in_pieces(data, size), max_record_bytes=limit):
            print("  record:", record)
        print("  end of input")
    except NdjsonError as error:
        print("  error:", error)


async def main() -> None:
    print("splitlines():", len(STREAM.decode().splitlines()), "pieces for 3 records")
    await show("one byte at a time", STREAM, 1)
    await show("cut off after the second record", STREAM[:-14], 7)
    await show("cut off inside the last record", STREAM[:-4], 7)
    await show("a limit of 16 bytes", STREAM, 7, limit=16)


asyncio.run(main())
```

Output:

```text
splitlines(): 4 pieces for 3 records
one byte at a time
  record: {'text': 'caffè'}
  record: {'text': 'a\u2028b'}
  record: {'done': True}
  end of input
cut off after the second record
  record: {'text': 'caffè'}
  record: {'text': 'a\u2028b'}
  end of input
cut off inside the last record
  record: {'text': 'caffè'}
  record: {'text': 'a\u2028b'}
  error: the stream ended inside a record
a limit of 16 bytes
  error: a record is too long
```

What to notice:

- **Split first, decode later.** In UTF-8, the byte `\n` never occurs inside another character. Splitting bytes is therefore safe, and each complete line can be decoded at once. Decoding chunks would need extra care for characters cut in two.
- **The second case has no error.** The text stops between two records, and every record is valid. Only the missing `done` shows that the answer is incomplete, and only the adapter knows what `done` means. Framing and completion are separate questions.
- **Without a limit, a line without an end fills the memory.** The parser checks before it copies, so it never keeps more than the limit. See [the review](#corrections-from-the-independent-review) for how the first version got this wrong.
- **The result does not depend on the chunks.** Records before an error are always delivered. A function that returned a list for each chunk would lose them if they happened to share a chunk with the error.

### Why `json.loads()` is not strict enough

Trying it with Python 3.12 showed:

| Input | `json.loads()` | Our parser |
|---|---|---|
| Bytes in UTF-16, or with a byte order mark | Accepted | Refused; the bytes are decoded as UTF-8 first |
| `NaN`, `Infinity` | Accepted, although they are not JSON | Refused |
| `{"done":false,"done":true}` | Accepted; the last value wins | Refused |
| 50,000 nested objects | `RecursionError`, which is not a `ValueError` | Refused like other malformed records |

A `JSONDecodeError` also keeps the whole record in its `doc` attribute. The parser raises its own error after leaving the `except` block, so that no conversation text travels with it. This is the same lesson as in Teachable Moment 04.

### A generator or an object?

The parser could have been an object with `feed()` and `finish()`. That is easier to use without `asyncio`, but a caller can forget `finish()`, and a truncated record would then go unnoticed. A generator reaches the end of its input by itself, and after an error it is over.

The price is one more generator to close. The adapter owns the HTTP response, so the adapter must close it. Closing the parser does not.

### Corrections from the independent review

The review and an experiment by Kenneth, [EXP-003](experiments/EXP-003-Request-Translation-and-NDJSON-Framing.md), found two defects in the first version. Both had passed all tests.

**A check that came too late.** The first version called `_extend(line, chunk[start:end], limit)`, and `_extend` checked the length. This looks like "check, then store". But Python evaluates arguments first, and a slice of `bytes` is a copy. With a limit of 64 bytes and an input of 8 MiB, the review measured 8,389,613 bytes of additional allocation, and Kenneth 8,390,077. The record was refused correctly, after it had been copied.

The corrected version passes the positions and slices only after the check. The regression test measures memory with `tracemalloc`, because the result alone never showed the problem. It also covers an oversized record that follows a valid one. A chunk that consists only of the oversized record, without `\n`, did not show the defect: Python returns the same object for a slice of a whole `bytes` object.

After the correction, Kenneth ran the same script again and measured 1,468 bytes.

The limit applies to what the parser copies. The network library has already allocated the chunk.

**A record with two answers.** `{"done":false,"done":true}` is accepted by Python, which keeps the last value. Another program may keep the first. For the field that decides whether an answer is complete, guessing is not acceptable. The parser now refuses repeated keys at any depth, also when one is written with an escape, such as `"\u0061"` for `"a"`.

### What this stage does not show

- No request was sent. The payload matches the one recorded in Teachable Moment 03, but its variants were not tried with Ollama.
- The parser was tested with synthetic input. Whether Ollama sends blank lines, unescaped separators or a last line without `\n` is unknown.
- Half of a character, written as the escape `"\ud83d"`, passes the parser, although the text cannot be encoded as UTF-8 later. The adapter must reject such text before it yields a `TextDelta`; that belongs to 03.2B.2 and is now implemented there.
- Nothing here interprets a record, maps an error, limits concurrency or releases a connection.

### Knowledge check

1. Why does `think` belong to the profile and `temperature` to the request?
2. The stream ends without an error, but the answer is incomplete. Who notices, and how?
3. Why is it safe to search for the byte `\n` before decoding UTF-8?
4. What would go wrong if the payload were built with `if value:`?
5. Why does the size check come before the bytes are stored?

## 3. Stage 03.2B.2 — The streaming adapter

`OllamaProvider` connects the two parts from section 2 through HTTP. It is the first real `InferenceProvider`. Nothing in Nexus uses it yet.

### From request to events

```text
consumer: async for event in provider.stream(request)
   |
   |  1. build the HTTP request             nothing sent
   |  2. yield InferenceStarted             nothing sent
   |  3. send it, receive the status        not 200 --> InferenceError
   |  4. bytes --> read_ndjson --> record   malformed --> InferenceError
   |  5. _interpret(record)
   |        visible text   --> yield TextDelta, back to 4
   |        thinking       --> dropped, back to 4
   |        done: true     --> remember the outcome, back to 4
   |  6. the response ends                  no outcome --> InferenceError
   |  7. close the response
   |  8. yield InferenceFinished
```

Step 5 does not finish when it sees `done: true`. It keeps the outcome and reads on, because a response that continues after its own end contradicts itself. Only the end of the response makes the outcome final.

### Buffering that nobody asked for

`read_ndjson` accepts chunks of any size, so asking HTTPX for a moderate size looks harmless: `response.aiter_raw(chunk_size=65536)`. HTTPX then collects data until it has that much. A short answer would arrive all at once at its end, and streaming would be gone without any error.

Without a size, HTTPX passes on what each read from the network returns. One test sends a first record, holds back the rest, and expects the first text to arrive already.

Compression has a similar effect, so the request asks for none.

### Who owns what

| Resource | Owner | Lives for |
|---|---|---|
| HTTP client and its connections | Whoever created it, later the runtime | Many invocations |
| Response | One call of `stream()` | One invocation |
| Text, outcome | Local variables of that call | One invocation |

The provider itself holds settings that do not change and, since 03.2B.3, a count of active invocations. Two invocations can therefore run at the same time, and cancelling one does not touch the other.

The response is closed on every path. The order matters on the successful one: first close, then `InferenceFinished`. Otherwise the engine could commit an answer while its connection is still in use.

Closing can itself fail. If that happens while the invocation is being cancelled, the new error would replace the cancellation, as an experiment in Teachable Moment 04 showed. The adapter logs the type of the second error and lets the first one continue.

### One record, three questions

`_interpret` is a pure function, like the translation of the request. It asks:

1. **Is it an error?** Ollama can report one after HTTP 200, when the status can no longer change.
2. **Is there visible text?** Thinking arrives in its own field and is dropped at once. It is neither logged nor counted as text. Half of a character is refused here, before anyone sees it.
3. **Is this the end?** Only `done: true` with a known reason is, and only `done: false` without a reason is not. Everything else is ambiguous and refused.

A strict adapter may refuse a harmless oddity one day. A lenient one may store half an answer as a whole one. The first mistake is visible, the second is not.

Measurements are treated the other way round. A missing or absurd token count becomes "unknown", because it does not make the answer wrong.

### `stop` is not "good", `length` is not "failed"

| What happened | Outcome | Who decides what it is worth |
|---|---|---|
| The model ended its answer | `InferenceFinished("stop")` | The engine; the text may still be empty |
| The output limit was reached | `InferenceFinished("length")` | The engine; it must not commit it |
| All of the limit went into thinking | `InferenceFinished("length")` without any text | The engine |
| The connection broke | `InferenceError("unavailable")` | Nobody; there is no outcome |

### Translating errors without carrying content

HTTPX errors refer to the request, which holds the conversation. The adapter therefore notes only a code in the `except` block and raises `InferenceError` after it.

Error bodies are not read, with one exception. The first version reported every HTTP 404 as `model_not_found`. The review refused that: a wrong path in `base_url` also gives 404, and the message would send the operator looking for a model that is installed. The status alone does not hold the answer, so for 404 the adapter now looks at the body:

- It keeps at most 4096 bytes. A chunk that has already arrived may be larger; the limit is for what we retain, and reading stops there. It counts the whole body, because `read_ndjson` limits each line, and a body of endless blank lines would never reach that.
- It looks for the one sentence we recorded in Teachable Moment 03, `model '...' not found`.
- It parses the body as strictly as a record. In `{"error":"x","error":"model 'a' not found"}`, Python alone would see a missing model.
- Everything else is `provider_error`, which claims no more than we know. Since 03.2B.3, silence within the body is the exception: it is a `timeout`, as everywhere else.
- The text decides between two codes and goes no further.

Recognizing a sentence is fragile, because Ollama may change it. It then fails in the safe direction: the code becomes less specific, not wrong.

Errors that the adapter does not know, such as a `RuntimeError`, pass through unchanged. They are defects, and hiding one behind `provider_error` would blame Ollama for it.

### Two lessons from the review: truthiness again

Section 2 warned about `if value:` in the payload. The first version of the adapter made the same mistake twice, elsewhere:

| First version | What slipped through |
|---|---|
| `profile.ollama_options or OllamaOptions()` | `{}` and `False` became the defaults. A nonempty dictionary was accepted, and failed only at the first request |
| `if message.get("tool_calls"):` | `false`, `0` and `""` counted as "no tool calls" |

Truthiness answers "is there something?". The questions here were "is it absent?" and "is it well-formed?". Both checks now ask for `None` first and for the type second. Text is a valid shape for thinking, and a list of objects for tool calls. `42` is neither thinking nor nothing: it is a sign that we misunderstand the protocol.

The configuration had already validated the options. But `model_copy(update=...)` skips validation, so a type annotation on the profile is no proof. The adapter checks again where a mistake would otherwise surface late.

### Try it

**Not run by Claude against Ollama**, only against a local stub server with another port. Kenneth ran a longer version against Ollama; see [the first real responses](#the-first-real-responses). It needs a running Ollama with `qwen3.5:4b`. Run it from the repository, for example as a temporary file with `uv run python example.py`.

```python
import asyncio
from contextlib import aclosing

import httpx

from hic_svnt_nexus.core.config import InferenceProfile
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceFinished,
    InferenceRequest,
    InferenceStarted,
    Message,
    TextDelta,
)
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider

PROFILE = InferenceProfile.model_validate(
    {
        "provider": "ollama",
        "adapter": "ollama_native",
        "base_url": "http://localhost:11434",
        "model": "qwen3.5:4b",
        "ollama_options": {"think": False, "num_ctx": 4096},
    }
)
REQUEST = InferenceRequest(
    (
        Message("system", "Respond in Italian. Use a single sentence."),
        Message("user", "Explain why the sky is blue in one sentence."),
    ),
    GenerationOptions(max_output_tokens=128, temperature=0, seed=42),
)


async def main() -> None:
    timeout = httpx.Timeout(10, read=30)
    async with httpx.AsyncClient(trust_env=False, timeout=timeout) as client:
        async with aclosing(OllamaProvider(client, PROFILE).stream(REQUEST)) as events:
            async for event in events:
                match event:
                    case InferenceStarted():
                        print(f"[{event.provider}, {event.model}]")
                    case TextDelta():
                        print(event.text, end="", flush=True)
                    case InferenceFinished():
                        print(f"\n[{event.reason}]\n{event.usage}\n{event.timings}")


asyncio.run(asyncio.wait_for(main(), timeout=120))
```

Things to observe:

- The text appears in pieces, not at once.
- With `"think": True`, there is probably a pause before the first text. With a small output limit, there may be no text at all.
- With `max_output_tokens=8`, the last event says `length`.
- With an unknown model, the program should end with `InferenceError: model_not_found`.

The example has two time limits. `read=30` ends a silence of 30 seconds, and `wait_for(..., timeout=120)` ends the whole attempt. Since 03.2B.3, the adapter has both limits itself, with the same defaults, and its own read timeout replaces the one of the client. The outer limit remains useful as a guard for the whole program.

The first run may have to load the model, during which Ollama may be silent. If it ends with `InferenceError: timeout`, run it again and note both times: this is evidence for the first limit.

### The first real responses

In [EXP-004](experiments/EXP-004-Live-Ollama-Adapter-and-Normalized-Inference-Performance.md), Kenneth ran the adapter against his local Ollama: one cold request and two warm ones with the same input. All three ended with `stop`, 50 pieces of text and complete measurements.

| | Cold | Warm 1 | Warm 2 |
|---|---:|---:|---:|
| First text | 1347 ms | 140 ms | 37 ms |
| Whole invocation, measured by the client | 1938 ms | 736 ms | 633 ms |
| Model load, reported by Ollama | 1218 ms | 1 ms | 1 ms |

This is a different kind of evidence from the automated tests. The tests prove that the adapter follows its rules, also in situations that are hard to provoke. They cannot prove that Ollama sends what we scripted. The experiment shows that it does, for one successful kind of request. It says nothing about truncation, thinking, errors or cancellation.

The example above and the script of EXP-004 define their own profile. Future live inference and capture scripts should instead consume the existing configuration through `load_settings()`, so that an experiment uses the same validated settings as Nexus.

The normalized timings already explain something: the cold request was slow because of loading, not because of generation, which took about 0.6 s each time.

### What is implemented, and what is not

| Subject | Now | Later |
|---|---|---|
| Request, stream, outcome, errors | Implemented; tested with scripted responses, and the successful path also live (EXP-004) | Real responses are replayed since 03.2B.4 ([EXP-005](experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md)) |
| Closing the response | On every path, limited in time; an error at the normal end is translated (03.2B.3) | |
| Time limits | Read inactivity (30 s) and whole invocation (120 s), both configurable (03.2B.3) | A cold start succeeded with the default ([EXP-007](experiments/EXP-007-Cancellation-and-Timeout-Recovery.md)) |
| Credentials | Profiles with `api_key_env` are refused | Not planned yet |
| Concurrent invocations | Independent, with a limit and `busy` (03.2B.3) | Observed live, with one unexplained serialized run ([EXP-006](experiments/EXP-006-Admission-Control-and-Concurrent-Generation.md)) |
| Measurements | Passed on as Ollama reports them | Own measurements: 03.2B.5 |
| Use by Nexus | None; the runtime still refuses inference | 03.4 |

### Knowledge check

1. Why does the adapter read on after `done: true`?
2. A test with a complete answer passes with `aiter_raw(chunk_size=65536)`. Which kind of test does not, and why?
3. Why must the response be closed before `InferenceFinished`, rather than right after it?
4. An answer has no text and ends with `length`. What may have happened?
5. Why is a limit of 4096 bytes for each line not enough for an error body?
6. Why does an invalid token count not fail the answer, while an invalid `done` does?

## 4. Stage 03.2B.3 — Limits, cancellation and cleanup

The adapter now refuses work it has no room for, ends work that takes too long, and gives everything back afterwards. All of this happens in the task that consumes the events. There is no background task that watches over an invocation, and this explains most of what follows.

### One invocation, from admission to release

```text
place free? --no--> busy, nothing sent
   | yes: take it, and note the deadline as a point in time
   v
InferenceStarted ........ consumer holds the event: nothing is limited
   v
send, wait for headers    limited step
   v
read one record           limited step  <--+
   v                                       |
TextDelta ............... consumer ........+
   v  end of the response, valid outcome
close the response        cleanup limit, then: still before the deadline?
   v
give the place back
   v
InferenceFinished ....... nothing is held any more
```

The deadline is only a number. A timeout object cannot stay open across a `yield`, but a point in time can be compared again in every step.

### Engineering discoveries

We found these by reading the installed libraries and by running a prototype **before** the implementation. They describe Python 3.12.1, HTTPX 0.29.0 and httpcore 1.0.9, and could change with other versions. They explain why the code looks as it does. The acceptance tests, listed further below, are something else: they check that our code keeps its rules.

**1. Cancellation is cooperative.** `task.cancel()` does not stop a task. It raises `CancelledError` where the task is waiting, once. The task may then run cleanup code that waits again, and that wait is not interrupted by the same request. Code that never waits is not interrupted at all.

**2. A timeout is not necessarily a hard bound on elapsed time.** `asyncio.timeout()` is a cancellation at a certain time, so it inherits all of this. In the prototype, a transport hung while it reacted to the expired deadline. The deadline had done its work, and the invocation waited until the test gave up. The adapter therefore puts a second, slightly later limit around each step, which interrupts once more. Code that ignores that as well, or blocks the event loop, still cannot be stopped from within the same task.

**3. An expired timeout may not fire if nothing waits.** This program enters a timeout whose deadline is already in the past:

```python
import asyncio


async def buffered():
    yield "a record that has already arrived"


async def main() -> None:
    expired = asyncio.get_running_loop().time() - 1
    async with asyncio.timeout_at(expired):
        print(await anext(buffered()))


asyncio.run(main())
```

Output:

```text
a record that has already arrived
```

`await` does not mean "wait here". `anext()` had its result at once, so the event loop never got the chance to interrupt anything. A slow consumer with a full buffer would thus receive text long after the deadline. The adapter compares the clock before and after every step, and once more before it reports success.

**4. HTTPX closes a response by itself, and says so too early.** `aiter_raw()` closes the response at the end of the body. It marks the response as closed *before* it tries. If closing then fails, a second `aclose()` does nothing and reports no error. Our explicit call looked like a safeguard and could never have noticed the problem. The adapter now reads `response.stream`, which yields the same bytes and leaves closing to us: once, in one place, with its own limit.

**5. Interrupted cleanup leaves something behind.** If closing is interrupted, HTTPX's connection pool still counts the connection as busy, and does not try again. Limiting cleanup is therefore a trade: we prefer a lost connection to an invocation that never ends. Later requests use another connection, as long as the client may open one. If this happens again and again, the client runs out of connections, and every request fails. That must be solved before inference is activated. We must not close the client to repair this, because other invocations are using it.

**6. A generator that is suspended at a `yield` does nothing.** No timer runs in it, and cancelling the consumer's task does not reach it, because the task is waiting somewhere else. Time passes, but only the next step notices. Until then, the connection and the place stay taken. With a limit of one, a single stalled consumer blocks all inference of the provider. This is a known limitation, not a solved problem: it belongs to the work on slow consumers, before inference is activated.

*Added later:* [EXP-008](experiments/EXP-008-HTTP-Backpressure-and-Stalled-Consumers.md) reproduced this over a real connection. An **execution deadline** limits how long the answer may take to produce, and works only while the provider waits for the service. A client that does not read needs a **delivery deadline**, held by the code that sends to it. Neither replaces the other. [Teachable Moment 06](Nexus-Teachable-Moment-06-From-Model-to-Browser.md) continues from here.

### Decisions that follow

| Question | Decision | Reason |
|---|---|---|
| Does a pause of the consumer count towards the deadline? | Yes | A deadline that stops counting is not absolute. The price: a slow consumer may get `timeout` from a healthy service |
| May an answer succeed if only closing passed the deadline? | No | The extra time for cleanup is for giving back resources, not for success |
| Does the deadline interrupt closing at the normal end? | No | It would leave a dead connection and gain nothing. Closing keeps its own limit, and the result is `timeout` |
| What if closing fails after a complete answer? | `unavailable` or `timeout` | We do not know whether the resources were released, so we do not claim success |
| Why a counter and not a semaphore? | Nobody ever waits for a place | Without an `await` between check and change, no other task can come in between |

### Corrections from the independent review

The review of the first version, `75277f8`, found three defects that all tests had passed.

**A check that threw its result away.** The adapter validated a copied profile, and then used the original. Pydantic does not only check, it also converts: `"4"` is a valid limit because it becomes `4`. The validated profile was fine, and the one in use still held text. Validation returns a value, and that value is the one that was validated.

**Checking only at the entrance.** The adapter compared the clock before each step, but not after it. A step that never waits can start in time, end too late, and still deliver its text. Discovery 3 applies to the end of a step as much as to its beginning. The reviewer had shown this by running the method on its own, and reported that the same experiment passed after the correction.

The obvious correction, one more comparison, would have created a new defect. If the *response* arrives late, the step now fails after the response exists, at a point where nobody was responsible for closing it yet. The code that closes therefore had to be extended to cover the sending as well. Whoever adds a new way to fail must ask what is already held at that point.

**Tests that leave tasks behind.** The tests started tasks and awaited them at the end. If an assertion failed in between, the task went on without its test. Teachable Moment 04 had already taught this for the code under test, and it applies to tests too. A small context manager now ends every task on every way out. It cancels repeatedly, because discovery 1 also holds here: a task that hangs in its own cleanup survives one cancellation.

### What the acceptance tests show

`tests/unit/test_ollama_limits.py` uses scripted responses and moves the clock of the event loop, so that 120 seconds pass at once. `tests/integration/test_ollama_http.py` uses HTTPX's real transport with a small server on this computer.

To check the tests themselves, we removed one protection at a time from a copy of the adapter, such as the second limit or the comparison of the clock. At least one test failed each time. This check was done once and is not part of the suite.

**Not shown:** anything about Ollama. No request was sent to it in this stage. Whether 30 seconds are enough to load a model, whether Ollama stops computing when we disconnect, and how four real generations behave through the adapter are questions for 03.2B.4.

### Accepted, with open requirements

The stage was accepted with its limitations, not because it has none. Three of them must be addressed before Nexus activates inference: consumers that stall while they hold an event, a client that runs out of connections after repeated interrupted cleanups, and cancellation that works only if the interrupted code cooperates. The [closure record](../specifications/milestone-03-inference.md#closure-record-for-032b3) has the details.

### Knowledge check

1. Why does the adapter store a point in time instead of keeping one timeout open?
2. The deadline has passed, and the next record is already in memory. What happens without the comparison of the clock?
3. Why does each step have two limits?
4. An answer is complete, but closing fails. Why is this not a success?
5. A consumer stops reading for an hour. Which resources are held, and who can release them?

### Stage 03.2B.4 — what the live experiments added

This stage was accepted on 2026-12-27. It changed nothing in the adapter. It added a [probe](../../scripts/inference_probe.py), a way to capture real responses, and tests that replay five of them.

- **A valid stream may hold no answer.** In [EXP-005](experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md), thinking used up the output limit. The response was complete, and there was nothing to show.
- **Admitted does not mean served.** In [EXP-006](experiments/EXP-006-Admission-Control-and-Concurrent-Generation.md), four admitted requests once waited for each other at the service, and later ran together. We do not know why.
- **Letting go does not prove that the other side stops.** [EXP-007](experiments/EXP-007-Cancellation-and-Timeout-Recovery.md) could not decide whether Ollama goes on computing after a cancellation. An inconclusive result is a result, and is recorded as one.
- **An expected result needs its own source.** The replay tests compare the adapter with results that were derived without it. Otherwise it would only agree with itself.

Three questions remain open as issues [#5](https://github.com/kjpou1/hic_svnt_nexus/issues/5), [#6](https://github.com/kjpou1/hic_svnt_nexus/issues/6) and [#7](https://github.com/kjpou1/hic_svnt_nexus/issues/7), and all requirements before activation still apply. Next comes a minimal text integration with the engine and the frontend, then local telemetry and observability, together with these questions, and then enhanced context management.

## 5. The overarching lesson

> **The overarching lesson is that an agent harness is as much about resource and execution lifecycle management as it is about interacting with language models.**

The part of the adapter that knows Ollama's language is small: a pure function builds the request, and another one interprets a record. Most of the difficult decisions of 03.2B.3 would be the same if the service returned weather reports. Who may start? Who owns the work? When does it end, and what must be true before we say that it ended well?

The table separates a principle, which holds for many systems, from what we have actually seen in this one. A principle is not proven by our tests, and a passing test does not turn our solution into a general rule.

| Subject | General principle | Demonstrated here |
|---|---|---|
| **Admission control and resource contention** | Shared capacity is finite. Decide at the entrance who gets it, and refuse early rather than collect work that cannot be done | *Experiment:* in EXP-002, more simultaneous generations raised the total throughput and slowed each one down. *Tests:* a request over the limit gets `busy` without anything being sent, and every kind of ending frees exactly one place |
| **Cooperative scheduling and execution ownership** | In cooperative concurrency, work can only be interrupted where it waits. Every piece of work needs one owner | *Discovery:* a transport that waits again after its cancellation outlives a single timeout. *Tests:* the second limit ends it. The adapter creates no tasks, so the consuming task owns the invocation |
| **Streaming-safe deadlines** | A stream alternates between producer and consumer. A limit must survive the change without interrupting the wrong side | *Tests:* a silent response, endless blank lines, a record that arrives late without any waiting, and buffered text after a pause all end with `timeout`. While the consumer holds an event, nothing is enforced |
| **Cancellation propagation** | A request to stop comes from someone who is waiting for it. It must not be mistaken for a failure | *Tests:* cancellation wins if it coincides with the deadline, the read timeout or the cleanup limit, in either order, and if it arrives during cleanup |
| **Bounded resource cleanup** | Cleanup is work too, and can fail or hang. Limiting it means accepting that something may be left behind | *Tests:* a hanging close ends after its limit, and a failed one never becomes a success. *Discovery:* the interrupted connection stays in the pool |
| **Shared connection management** | A shared resource must not be sacrificed to repair one user's problem | *Tests, on loopback:* successful requests reuse one connection. After an interrupted cleanup, later requests work on another one and the client stays open. Once interruptions have used up all connections that the client may open, they fail with `timeout` instead |
| **Failure isolation** | The failure of one piece of work should cost the others as little as possible | *Tests:* of two simultaneous invocations, one is cancelled and the other finishes. Two providers have separate limits. The isolation has a gap: a stalled consumer keeps its place |
| **Correct completion boundaries** | "The last data arrived" and "the work is done" are different statements. Report success only when nothing can go wrong any more | *Tests:* `InferenceFinished` comes after a valid outcome, the end of the response, a successful close, a check of the deadline and the release of the place |

What we have **not** demonstrated:

- The tests use scripted responses and a local stub server. Live experiments followed in 03.2B.4, and left open why Ollama once served requests one after another ([EXP-006](experiments/EXP-006-Admission-Control-and-Concurrent-Generation.md)), and whether it stops computing after a cancellation ([EXP-007](experiments/EXP-007-Cancellation-and-Timeout-Recovery.md)).
- The engine does not use the adapter yet. That a failed invocation commits no conversation turn, and leaves deterministic requests and devices alone, is a requirement for 03.4 and not a result.
- One adapter is not evidence for a general design. Whether these rules fit another service will show when there is a second one.
