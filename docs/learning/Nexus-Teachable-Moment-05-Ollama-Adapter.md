# Nexus Teachable Moment 05 — Building the Ollama adapter

**Date:** 2026-12-27  
**Milestone:** 03 — Inference & General Conversation  
**Checkpoint:** 03.2B — Native Ollama adapter  
**Status:** Living learning document, extended as each stage is completed. Stage 03.2B.1 was accepted on 2026-12-27; see its [closure record](../specifications/milestone-03-inference.md#closure-record-for-032b1). The [specification](../specifications/milestone-03-inference.md#64-checkpoint-032b--native-ollama-adapter) is authoritative.

| Stage | Subject | Here |
|---|---|---|
| 03.2B.1 | Options, request translation, NDJSON parsing | [Section 2](#2-stage-032b1--foundations-without-a-network) |
| 03.2B.2 | Streaming adapter and error normalization | Not started |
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
- Half of a character, written as the escape `"\ud83d"`, passes the parser, although the text cannot be encoded as UTF-8 later. The adapter must reject such text before it yields a `TextDelta`; that belongs to 03.2B.2.
- Nothing here interprets a record, maps an error, limits concurrency or releases a connection.

### Knowledge check

1. Why does `think` belong to the profile and `temperature` to the request?
2. The stream ends without an error, but the answer is incomplete. Who notices, and how?
3. Why is it safe to search for the byte `\n` before decoding UTF-8?
4. What would go wrong if the payload were built with `if value:`?
5. Why does the size check come before the bytes are stored?
