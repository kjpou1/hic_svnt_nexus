# Nexus Teachable Moment 05 — Building the Ollama adapter

**Date:** 2026-12-27  
**Milestone:** 03 — Inference & General Conversation  
**Checkpoint:** 03.2B — Native Ollama adapter  
**Status:** Living learning document, extended as each stage is completed. Stages 03.2B.1 and 03.2B.2 were accepted on 2026-12-27; see the closure records for [03.2B.1](../specifications/milestone-03-inference.md#closure-record-for-032b1) and [03.2B.2](../specifications/milestone-03-inference.md#closure-record-for-032b2). The [specification](../specifications/milestone-03-inference.md#64-checkpoint-032b--native-ollama-adapter) is authoritative.

| Stage | Subject | Here |
|---|---|---|
| 03.2B.1 | Options, request translation, NDJSON parsing | [Section 2](#2-stage-032b1--foundations-without-a-network) |
| 03.2B.2 | Streaming adapter and error normalization | [Section 3](#3-stage-032b2--the-streaming-adapter) |
| 03.2B.3 | Admission, timeouts, cancellation and cleanup | Not started |
| 03.2B.4 | Live experiments, fixture capture and replay | Not started |
| 03.2B.5 | Observability and optional LangSmith integration | Not started |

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

The provider itself holds only settings that do not change. Two invocations can therefore run at the same time, and cancelling one does not touch the other.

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
- Everything else is `provider_error`, which claims no more than we know.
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

The example has two time limits. `read=30` ends a silence of 30 seconds, and `wait_for(..., timeout=120)` ends the whole attempt. These are the defaults proposed for 03.2B.3. Here, the program sets them itself, around its own loop and not inside a generator.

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
| Request, stream, outcome, errors | Implemented; tested with scripted responses, and the successful path also live (EXP-004) | Captured real responses and failures: 03.2B.4 |
| Closing the response | On every path; an error while closing at the normal end is not translated yet | Translated and limited in time, both mandatory: 03.2B.3 |
| Time limits | Network timeouts of the client | Read inactivity (30 s proposed) and whole invocation (120 s proposed): 03.2B.3 |
| Credentials | Profiles with `api_key_env` are refused | Not planned yet |
| Concurrent invocations | Independent, without a limit | Limit and `busy`: 03.2B.3 |
| Measurements | Passed on as Ollama reports them | Own measurements: 03.2B.5 |
| Use by Nexus | None; the runtime still refuses inference | 03.4 |

### Knowledge check

1. Why does the adapter read on after `done: true`?
2. A test with a complete answer passes with `aiter_raw(chunk_size=65536)`. Which kind of test does not, and why?
3. Why must the response be closed before `InferenceFinished`, rather than right after it?
4. An answer has no text and ends with `length`. What may have happened?
5. Why is a limit of 4096 bytes for each line not enough for an error body?
6. Why does an invalid token count not fail the answer, while an invalid `done` does?
