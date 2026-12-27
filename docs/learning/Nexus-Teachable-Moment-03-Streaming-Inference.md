# Nexus Teachable Moment 03 — Streaming inference

**Date:** 2026-12-27  
**Milestone:** 03 — Inference & General Conversation  
**Checkpoint:** 03.1C — streaming wire-format study  
**Status:** Experimental learning record, corrected on 2026-12-27 after a documentation review; the recorded measurements are unchanged. Checkpoint 03.1C was accepted on the same day; the [specification](../specifications/milestone-03-inference.md) has its closure record.

## 1. What we are learning

In [Teachable Moment 01](Nexus-Teachable-Moment-01-Async-Harness.md), we studied how Nexus executes a run using an asynchronous generator, conversation ownership and lifecycle events. In [Teachable Moment 02](Nexus-Teachable-Moment-02-Raw-Inference.md), we called Ollama directly, constructed model context, measured inference and demonstrated cooperative concurrency.

Now we study what happens when inference produces a response incrementally rather than returning one completed object.

The questions are:

- What does an inference service actually send over the network?
- How do we reconstruct an answer without changing its text?
- How do we distinguish text, completion, truncation, usage and errors?
- How does a provider adapter translate these concepts without leaking vendor-specific details into the harness?
- When can Nexus consider a run successful and commit conversation history?

This is not an implementation of the inference adapter or an agentic loop.

### Baseline

Checkpoint 03.1A established provider-profile configuration and secret management. Checkpoint 03.1B established the raw-inference study and was closed at commit `675f9fa3f21ed0b63abb539a63d365f3fcfc61e8` on `feature/inference`. A supplementary model comparison, [EXP-001](experiments/EXP-001-Local-Model-Comparison.md), followed at `bc1182b`.

The Milestone 02 engine still routes a request and executes at most one skill. General conversation, provider adapters and model-response streaming are not yet integrated.

The authoritative requirements are in the [Milestone 03 specification](../specifications/milestone-03-inference.md). This document records experiments and engineering implications; it does not authorize implementation or change the specification.

## 2. Three different meanings of streaming

| Layer | What flows | Example |
|---|---|---|
| Model generation | Model output units, commonly called tokens | A word or part of a word |
| Inference service protocol | Serialized records containing text and metadata | Native Ollama NDJSON or OpenAI-compatible SSE |
| Nexus run protocol | Typed application events | `RunStarted`, future text deltas, `RunCompleted` |

TCP and HTTP transport carry bytes. A network read or HTTP chunk is not necessarily a complete JSON record, SSE event, word or token.

**NDJSON** (newline-delimited JSON) frames JSON objects using newlines. **SSE** (Server-Sent Events) frames textual events, commonly with `data:` fields and blank-line delimiters. Neither is the model's tokenizer.

Nexus already uses NDJSON between FastAPI and its browser. That does not require the inference service to use NDJSON too.

```text
Browser
   │  Nexus request / Nexus NDJSON events
   ▼
FastAPI conversation route
   │  RunRequest / RunEvent
   ▼
AgentEngine
   │  Future neutral inference contract
   ▼
Provider adapter
   │  Native NDJSON or OpenAI-compatible SSE
   ▼
Ollama inference service
```

The provider adapter will be responsible for translating the service's wire format. The engine will remain responsible for the run, including routing, ownership, failure handling and the completion boundary.

In these notes, the **provider contract** means the neutral interface used by Nexus; an **adapter** implements that contract; the **inference service** is the system that actually serves the model.

## 3. Experiment setup

The experiments were performed directly against the local Ollama service on the development Mac, from the Nexus inference worktree.

| Setting | Value |
|---|---|
| Model | `qwen3.5:4b` |
| Model ID observed in [EXP-001](experiments/EXP-001-Local-Model-Comparison.md) | `7f3251fa6878` |
| Endpoint | `http://localhost:11434` |
| System message | Respond in Italian. Use a single sentence. |
| User message | Explain why the sky is blue in one sentence. |
| Temperature | 0 |
| Seed | 42 |
| Thinking | Disabled in the requests |
| Normal output limit | 128 |
| Truncation experiment output limit | 8 |
| Native requested context length | 4096 |

The OpenAI-compatible requests did not supply the native `num_ctx` option. Model residency and cache state were not controlled across all experiments. Consequently, these are protocol and behavior experiments, not a controlled performance comparison between the two APIs.

No cloud service was contacted in these experiments. No API key was needed for the local service. The intentional loopback HTTP configuration is not a general recommendation for cloud endpoints; see [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md).

## 4. Experiment 1 — Native Ollama streaming

### Request

```bash
curl -N -sS --noproxy '*' http://localhost:11434/api/chat \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "qwen3.5:4b",
    "messages": [
      {"role": "system", "content": "Respond in Italian. Use a single sentence."},
      {"role": "user", "content": "Explain why the sky is blue in one sentence."}
    ],
    "stream": true,
    "think": false,
    "options": {
      "temperature": 0,
      "seed": 42,
      "num_predict": 128,
      "num_ctx": 4096
    }
  }'
```

`-N` disables curl's output buffering. We do not pipe the stream through `json.tool`, which expects a complete JSON document rather than this sequence of objects.

### Observed response

Selected records, copied from the terminal output:

```json
{"model":"qwen3.5:4b","created_at":"2026-12-27T08:03:07.125465Z","message":{"role":"assistant","content":"Il"},"done":false}
{"model":"qwen3.5:4b","created_at":"2026-12-27T08:03:07.136872Z","message":{"role":"assistant","content":" cielo"},"done":false}
{"model":"qwen3.5:4b","created_at":"2026-12-27T08:03:07.148469Z","message":{"role":"assistant","content":" appare"},"done":false}
```

The remaining records arrive in the same format, ending with:

```json
{"model":"qwen3.5:4b","created_at":"2026-12-27T08:03:07.697489Z","message":{"role":"assistant","content":"."},"done":false}
{"model":"qwen3.5:4b","created_at":"2026-12-27T08:03:07.719343Z","message":{"role":"assistant","content":""},"done":true,"done_reason":"stop","total_duration":1436714667,"load_duration":725006917,"prompt_eval_count":37,"prompt_eval_cached_count":0,"prompt_eval_duration":93345333,"eval_count":50,"eval_duration":604823167}
```

There were 50 nonempty text records followed by one terminal record. The original curl command did not capture HTTP headers.

The full sequence of text fragments (excluding the empty terminal content) is:

```json
[
  "Il", " cielo", " appare", " blu", " perché", " la", " luce",
  " solare", " viene", " diffusa", " dall", "'", "atmosfera",
  " terrestre", ",", " e", " le", " mole", "cole", " di",
  " az", "oto", " e", " oss", "igen", "o", " disper", "d",
  "ono", " prefer", "enz", "ial", "mente", " i", " lung",
  "hez", "ze", " d", "'", "onda", " più", " corte", ",",
  " che", " corrispond", "ono", " al", " colore", " blu", "."
]
```

Reconstructing the response by concatenation gives:

> Il cielo appare blu perché la luce solare viene diffusa dall'atmosfera terrestre, e le molecole di azoto e ossigeno disperdono preferenzialmente i lunghezze d'onda più corte, che corrispondono al colore blu.

The central scientific explanation is reasonable, but the Italian contains a grammatical mistake: it should be *le lunghezze*, not *i lunghezze*. The response is preserved as generated. This experiment evaluates streaming, not overall answer quality.

### Lesson: preserve the fragments exactly

The leading spaces are intentional. The fragments `" prefer"`, `"enz"`, `"ial"` and `"mente"` form one word.

Use ordinary concatenation, such as `"".join(fragments)`, not `" ".join(fragments)`. Do not strip whitespace from each piece.

In this particular run, the count of text fragments equals the reported output-token count. That is an observation, not an interface guarantee.

### Timing and usage

Ollama's native duration fields in these records are in nanoseconds.

| Measurement | Observed value |
|---|---:|
| Total service duration | 1436.715 ms |
| Model load duration | 725.007 ms |
| Prompt evaluation duration | 93.345 ms |
| Generation duration | 604.823 ms |
| Prompt tokens | 37 |
| Cached prompt tokens | 0 |
| Output tokens | 50 |
| Generation rate (50 / 0.604823167) | 82.67 tokens/s |
| First-to-last text record, server timestamps | 572.024 ms |
| First text to terminal record, server timestamps | 593.878 ms |

The server timestamps do not measure client-perceived time to first text. They tell us when the service stamped the records, not when curl or our harness received them.

Notice that the terminal record is not another word. It supplies the completion reason and usage metadata. The answer is not established as complete merely because text has stopped appearing.

## 5. Experiment 2 — Consume the stream with Python

The next step was to consume the native stream with an asynchronous HTTP client, print fragments as they arrive, reconstruct the answer, and measure elapsed time.

The following standalone teaching script reproduces the experiment's behavior. It is not a production adapter or an assertion that the historical script was saved verbatim.

```bash
uv run python - <<'PY'
import asyncio
import json
import time

import httpx


async def main():
    fragments = []
    first_text = None
    final_record = None
    payload = {
        "model": "qwen3.5:4b",
        "messages": [
            {"role": "system", "content": "Respond in Italian. Use a single sentence."},
            {"role": "user", "content": "Explain why the sky is blue in one sentence."},
        ],
        "stream": True,
        "think": False,
        "options": {
            "temperature": 0,
            "seed": 42,
            "num_predict": 128,
            "num_ctx": 4096,
        },
    }

    async with httpx.AsyncClient(
        timeout=30.0, trust_env=False, follow_redirects=False
    ) as client:
        started = time.monotonic()
        async with client.stream(
            "POST", "http://localhost:11434/api/chat", json=payload
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                record = json.loads(line)
                fragment = record["message"]["content"]
                if fragment:
                    if first_text is None:
                        first_text = time.monotonic()
                    fragments.append(fragment)
                    print(fragment, end="", flush=True)
                if record["done"]:
                    final_record = record
        finished = time.monotonic()

    if final_record is None:
        raise RuntimeError("Stream ended without a terminal record")

    print("\n\n--- Statistics ---")
    if first_text is not None:
        print(f"TTFT: {first_text - started:.3f}s")
    print(f"Client elapsed: {finished - started:.3f}s")
    print(f"Provider elapsed: {final_record['total_duration'] / 1e9:.3f}s")
    print("Fragments:", len(fragments))
    print("Output tokens:", final_record["eval_count"])
    print("Completion:", final_record["done_reason"])
    print("Reconstructed answer:", "".join(fragments))


asyncio.run(main())
PY
```

### Actual recorded result

The text was identical to Experiment 1. Kenneth recorded:

```text
--- Statistics ---
TTFT: 0.851s
Client elapsed: 1.444s
Provider elapsed: 1.424s
Fragments: 50
Output tokens: 50
Completion: stop
```

The two client figures differ by **593 ms**: the first nonempty text fragment was recorded that long before the measured end of the response.

Here, TTFT (time to first token) is operationally defined as time to first nonempty visible text fragment. It is not a measurement of the first internal model token or hidden reasoning. Nexus routing, context construction and browser rendering were not involved.

**The start of the client measurement is uncertain.** The script above starts its timer after it has constructed the HTTP client. The original script has not been recovered, so we do not know whether its timer started before or after that step. [Teachable Moment 02](Nexus-Teachable-Moment-02-Raw-Inference.md) measured about 22 ms for constructing the first client in a process, so the choice could matter here.

The client and service durations differ by approximately 20 ms. That is not a measurement of network latency. Client construction, if it was included, HTTP handling, buffering, decoding and local execution could all contribute.

```text
Client elapsed                                    1.444 s
0                  0.851 s                            │
├─────────────────────┼───────────────────────────────┤
Timer starts          First visible text              Response ends
                      └──── remaining 0.593 s ────────┘
```

### Hypothesis: this was a cold start

The model was probably not loaded when this request arrived. This has not been verified, because the run's `load_duration` was not recorded.

| Run | Service duration |
|---|---:|
| Experiment 1, model loaded for the request | 1.437 s |
| EXP-001, model loaded for the request | 1.433 s |
| **This run** | **1.424 s** |
| EXP-001, model already loaded | 0.689–0.700 s |

All runs used the same model, messages, sampling options and output limit. The EXP-001 runs did not stream, and one of its warm runs used the default context length. In the two runs known to be cold, loading took about 0.72 s. If the hypothesis holds, loading also made up most of the 0.851 s before the first text. The TTFT is a valid observation of this run, but it should not be used as a typical or warm value.

### Why this matters to Nexus

`async for line in response.aiter_lines()` can suspend while waiting for the next line. While this task is suspended, the event loop can execute other runnable tasks. This is the same cooperative concurrency principle demonstrated with the heartbeat experiment in Teachable Moment 02.

There is no requirement to create a new thread for each model fragment. Nor does an asynchronous iterator guarantee fairness: blocking operations or long CPU-bound processing on the event-loop thread can still delay other tasks.

Streaming improves the opportunity to show text early; these experiments do not establish that it reduces total inference time. The future voice pipeline could benefit from early text, but no speech generation or audio latency was measured.

### What the teaching script does not guarantee

It checks for the presence of a native terminal record, but it does not implement full validation. For example, it does not reject duplicate terminal records, content after termination, unsupported completion reasons, oversized output or every malformed response. It would print a truncated answer and its reason without enforcing Nexus's commit policy. An error record inside the stream, such as `{"error": "..."}`, would end it with an unhelpful `KeyError`.

An application-owned, long-lived HTTP client, validated records, sanitized failure translation and deterministic cleanup belong in later implementation checkpoints. The 30-second HTTPX timeout used here must not be confused with a complete run deadline.

### Finding: `aiter_lines()` is not a strict NDJSON parser

NDJSON separates records with `\n`. HTTPX's `aiter_lines()` follows Python's `str.splitlines()`, which also splits at other characters. Three of them may appear unescaped inside a JSON string: U+0085 (next line), U+2028 (line separator) and U+2029 (paragraph separator).

*Reproduced during the documentation review* with HTTPX 0.29.0 and the script above, pointed at a local stub server instead of Ollama:

| Synthetic stream | Result |
|---|---|
| The 50 fragments of Experiment 1, sent 7 bytes at a time | Text reconstructed exactly |
| Text containing an unescaped U+0085 | `JSONDecodeError`: the record was cut in two |
| Text containing an unescaped U+2028 | `JSONDecodeError`: the record was cut in two |
| No terminal record | Rejected by the script's own check |
| An error record after the first fragment | `KeyError` |

Whether Ollama ever sends these characters unescaped is unknown; none of the recorded responses shows it.

**Requirement for 03.2B:** the adapter must split native records only at `\n`, and a regression test must cover U+0085, U+2028 and U+2029 inside text. An SSE parser needs the same care, because SSE lines end only at CR, LF or CRLF. The script keeps `aiter_lines()` because it illustrates the recorded experiment; an adapter should not copy it.

## 6. Experiment 3 — OpenAI-compatible streaming

Ollama also exposes an OpenAI-compatible Chat Completions endpoint. This is an opportunity to study a second wire format using the same local inference service, without purchasing cloud inference.

### Request

```bash
curl -N -sS -i --noproxy '*' \
  http://localhost:11434/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "qwen3.5:4b",
    "messages": [
      {"role": "system", "content": "Respond in Italian. Use a single sentence."},
      {"role": "user", "content": "Explain why the sky is blue in one sentence."}
    ],
    "stream": true,
    "stream_options": {"include_usage": true},
    "reasoning_effort": "none",
    "temperature": 0,
    "seed": 42,
    "max_tokens": 128
  }'
```

Here, the output limit is named `max_tokens` instead of `options.num_predict`. The thinking option also differs. These are service/API-specific request mappings, not details that should enter the AgentEngine.

The `-i` option includes response headers.

### Observed response

```http
HTTP/1.1 200 OK
Content-Type: text/event-stream
Transfer-Encoding: chunked
```

Selected SSE events below omit repeated envelope metadata (such as the ID, model and creation timestamp). Blank lines are significant: they separate events.

```text
data: {"choices":[{"index":0,"delta":{"role":"assistant","content":"Il"},"finish_reason":null}]}

data: {"choices":[{"index":0,"delta":{"content":" cielo"},"finish_reason":null}]}

data: {"choices":[{"index":0,"delta":{"content":" appare"},"finish_reason":null}]}
```

The remaining text arrives incrementally. The observed end sequence was:

```text
data: {"choices":[{"index":0,"delta":{"content":"."},"finish_reason":null}]}

data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}

data: {"choices":[],"usage":{"prompt_tokens":37,"prompt_tokens_details":{"cached_tokens":33},"completion_tokens":50,"total_tokens":87},"timings":{"prompt_n":37,"prompt_ms":66,"prompt_per_token_ms":1.7837837837837838,"prompt_per_second":560.6060606060606,"predicted_n":50,"predicted_ms":606,"predicted_per_token_ms":12.12,"predicted_per_second":82.50825082508251}}

data: [DONE]
```

In this run there were 50 text events, one finish-reason event, one usage event and one stream-ending marker. The reconstructed text was again identical to Experiment 1. The counts and the comparison come from the study session; the excerpt above is too short to check them.

The usage event was requested with `stream_options.include_usage`. What the service sends without that option was not tested.

The usage record has an empty `choices` array. The marker `[DONE]` is not JSON. A parser that blindly extracts `choices[0].delta.content` or calls a JSON parser for every SSE data field will fail on this legitimate response.

The distinction between finish reason and end of stream matters. The model's reported outcome arrives before usage, and the final sentinel follows both. Stopping consumption as soon as the finish reason appears would lose the observed usage record.

### Native versus compatible

| Concept | Native Ollama | Observed Ollama OpenAI-compatible API |
|---|---|---|
| Text location | `message.content` | `choices[0].delta.content` |
| Framing | Newline-delimited JSON | SSE |
| Generation outcome | `done_reason` | `finish_reason` |
| Normal generation outcome | `stop` | `stop` |
| Stream termination signal | `done: true` | `data: [DONE]` |
| Usage | Native terminal record | Separate usage event, as requested in this run |
| Prompt tokens | `prompt_eval_count` | `usage.prompt_tokens` |
| Output tokens | `eval_count` | `usage.completion_tokens` |
| Timing | Native nanosecond duration fields | Observed Ollama-specific `timings` extension |

Both APIs reported 37 prompt tokens and 50 output tokens. The compatible API also reported 33 cached prompt tokens and a generation rate of approximately 82.51 tokens/s. The native run reported 0 cached tokens because of a different cache state; this is not a difference between the APIs.

No client TTFT or complete service duration was captured for the compatible run. Its timing extension is not assumed to be a universal OpenAI-compatible field.

The experiment shows that **this Ollama installation** exposes two usable streaming interfaces for this request. It does not show that OpenAI, OpenRouter, Anthropic or another inference service supports identical options, termination rules, usage fields or error behavior.

## 7. Experiment 4 — A valid stream can contain an incomplete answer

Repeat Experiment 3, changing only `"max_tokens": 128` to `"max_tokens": 8`.

The response was HTTP 200 with the following reconstructed text:

> Il cielo appare blu perché la luce solare

It stopped mid-sentence after eight text fragments. The observed final events, with repeated envelope metadata omitted, were:

```text
data: {"choices":[{"index":0,"delta":{},"finish_reason":"length"}]}

data: {"choices":[],"usage":{"prompt_tokens":37,"prompt_tokens_details":{"cached_tokens":33},"completion_tokens":8,"total_tokens":45},"timings":{"prompt_n":37,"prompt_ms":54,"prompt_per_token_ms":1.4594594594594594,"prompt_per_second":685.1851851851852,"predicted_n":8,"predicted_ms":103,"predicted_per_token_ms":12.875,"predicted_per_second":77.66990291262135}}

data: [DONE]
```

| Property | Normal run | Truncation run |
|---|---|---|
| HTTP result | 200 | 200 |
| Text fragments | 50 | 8 |
| Reported output tokens | 50 | 8 |
| Finish reason | stop | length |
| Usage received | Yes | Yes |
| End marker received | Yes | Yes |
| Answer complete under Nexus policy | Yes, assuming remaining validation succeeds | No |

**Transport success is not generation success, and generation termination is not necessarily a successful Nexus run.**

This is a central harness engineering distinction. The HTTP request succeeded; the SSE protocol terminated normally; the model hit its configured output limit.

The Milestone 03 specification already requires that truncation, malformed streams, provider failure and cancellation must not commit an incomplete turn. Therefore, a `length` outcome must not become a completed conversational turn simply because `[DONE]` arrived.

How truncation is represented in neutral types, which lifecycle failure category is emitted, and how the frontend presents partial text are implementation decisions. This learning note does not settle them.

Usage is still meaningful for an unsuccessful run. The truncated generation consumed eight reported output tokens. With paid providers, failed or truncated user-visible requests may still incur charges; the billing policy is provider-specific. We did not test billing.

A native non-streaming `done_reason: length` outcome was observed in Teachable Moment 02. Native streaming truncation was not separately exercised in this study.

## 8. Experiment 5 — Errors before streaming begins

We requested a deliberately nonexistent model at both endpoints.

```bash
for endpoint in api/chat v1/chat/completions; do
  curl -N -sS -i --noproxy '*' \
    "http://localhost:11434/$endpoint" \
    -H 'Content-Type: application/json' \
    -d '{
      "model": "nexus-nonexistent-test-model:latest",
      "messages": [{"role": "user", "content": "Hello"}],
      "stream": true
    }'
  printf '\n'
done
```

This loop reproduces the two separately executed requests.

### Native endpoint

```http
HTTP/1.1 404 Not Found
Content-Type: application/json; charset=utf-8
Content-Length: 65
```

```json
{"error":"model 'nexus-nonexistent-test-model:latest' not found"}
```

### OpenAI-compatible endpoint

```http
HTTP/1.1 404 Not Found
Content-Type: application/json
Content-Length: 128
```

```json
{"error":{"message":"model 'nexus-nonexistent-test-model:latest' not found","type":"not_found_error","param":null,"code":null}}
```

Both requests returned an ordinary HTTP error response, not a stream of model fragments. The bodies differ in structure.

The adapter should distinguish unsuccessful HTTP status from ordinary streaming data, translate known errors to neutral safe categories, and avoid exposing raw service error messages, request headers or credentials. A synthetic model name is harmless in this example; arbitrary service-supplied strings may contain sensitive input.

The observed requests returned no usage record. This means usage is unknown from the responses, not that every 404 or failed request necessarily incurs zero work or cost.

Other important failures remain untested here:

- An error event after the service has already returned HTTP 200.
- EOF or a network disconnect before the expected terminal signal.
- A malformed JSON record or SSE payload.
- An unsupported completion reason.
- Duplicate or contradictory terminal records.
- Cancellation during inference.
- A service that cannot be reached, or that refuses a request because it is busy.
- Streams with thinking enabled, including where the thinking text appears.

Most of these are valuable deterministic test cases. Cancellation has two parts that belong to different checkpoints:

| Part | Responsibility | Checkpoint |
|---|---|---|
| Adapter | When its consumer is cancelled or stops early, close the HTTP stream, release the connection and let the cancellation propagate | 03.2B |
| `AgentEngine` | End the run, commit nothing, release the conversation and keep the terminal-event guarantees | 03.4 |

This follows the specification's rule that a component's reliability is implemented with that component.

## 9. Relating the experiments to Nexus's current engine

### The important seam

Today the engine effectively does this:

```text
RunStarted
    │
    ▼
Deterministic router
    ├── skill matched ─► SkillStarted ─► execute skill ─► SkillFinished
    └── no match ──────► unsupported response
    │
    ▼
Commit complete turn
    │
    ▼
RunCompleted
```

Model inference will eventually occupy the unmatched-request branch, if inference is enabled. It must not replace the deterministic fast path.

A conceptual future model-assisted path is:

```text
RunStarted
    │
    ▼
Router returns no skill
    │
    ▼
Construct model context
    │
    ▼
Invoke neutral inference contract
    │
    ├── text fragments ─────► provisional application response updates
    ├── usage and timing ───► safe observability
    └── terminal outcome
          │
          ├── valid complete response ─► commit turn ─► RunCompleted
          └── truncation / error ──────► no commit ────► failure
```

This is a proposed execution shape, not an already implemented branch or an approved new event schema.

### Why two streams are needed

The inference stream describes what the model service is producing. The Nexus run stream describes what the application is doing.

A provider's `stop` does not itself commit history. Two checks come first: the adapter validates the protocol, such as record order and the terminal signal, and the engine decides whether the reported outcome is acceptable for the run. A provider's `[DONE]` must never be directly forwarded as a Nexus `RunCompleted`.

The application must also distinguish provisional text from an accepted final answer. A browser may have received partial text before a failure, even though no conversation turn should be committed.

### Ownership and the completion boundary

The current `AgentEngine.open_run()` claims the conversation and uses `aclosing` to close the execution generator. Its consuming task owns the run. The engine creates no background tasks.

In `harness/engine.py`, the successful completion boundary remains synchronous:

```python
lease.commit(Turn(context.text, response.text))
terminal = RunCompleted(run_id, response)
```

The conversation lease is then released before the terminal event is yielded, with no intervening await. A new inference path must preserve the established guarantee, rather than committing individual fragments as they arrive. The specification also requires the provider's cleanup to finish before this boundary, because closing a stream involves awaiting and nothing may await between the commit and the terminal event.

Closing a local HTTP stream and cancelling the consuming task are not, by themselves, proof that a remote model has stopped generating. Service-side cancellation and resource release need separate validation.

### Backpressure and deadlines

Pulling from an async generator naturally makes the consumer part of the execution path. **Backpressure** means a slow downstream consumer can slow upstream progress when buffers fill. It is a useful property, but does not mean buffering is absent.

A slow browser may delay the engine's next request for a provider fragment. ADR 0002 already records a slow-consumer concern that has not been validated over a real connection.

The current engine's `_limit()` wraps one awaited operation. A streaming provider presents a sequence of awaited reads and outward event yields. These are different timeout problems:

| Concern | What we need to reason about |
|---|---|
| Provider inactivity | A model stops sending data |
| Overall inference deadline | A provider keeps responding but takes too long |
| Slow consumer | A browser or downstream client stops consuming promptly |

A timeout context around an outward generator yield can unintentionally include consumer time and cancel the consuming task while it is outside the generator's step. We should not simply wrap the entire streaming generator with the existing awaitable helper.

No queue or background task is required by these experiments alone. Ownership and timeout policy must be designed explicitly before harness integration.

See [ADR 0001](../adr/0001-http-streaming-for-conversations.md) and [ADR 0002](../adr/0002-harness-execution-architecture.md).

## 10. Our first inference observability measurements

The experiments distinguish several measurements that are often collapsed into a single number called latency.

| Metric | Measurement boundary |
|---|---|
| Run latency | Harness run start to terminal outcome |
| Inference client latency | Service request start to stream completion |
| Time to first visible text | Service request start to first nonempty text delta |
| Generation duration | Service-reported generation work, where available |
| Model-load duration | Service-reported model loading |
| Prompt/output tokens | Service-reported usage, when available |
| Cache usage | Service-specific prompt-cache accounting |
| Completion outcome | Normal, truncated, failed, cancelled, or another supported category |

An OpenAI-compatible usage event and a native Ollama terminal record may yield equivalent neutral measurements without sharing identical JSON.

Missing data must remain distinguishable from zero. Keep service measurements separate from client-measured durations. Cost is a separate concern: local inference has resource costs even without an API charge, while cloud billing may use provider-specific rates and token categories.

This suggests a useful first observability record for later design: run identity, configured provider/model identity, invocation duration, first-text latency, outcome and available token counts. It does not justify adding a tracing framework or a complete telemetry subsystem now.

The tests should also prove that observability does not disclose prompts, credentials, raw service errors or headers by accident. Observability policy and sensitive-data handling must be intentional.

## 11. What is settled, what is suggested, and what remains open

### Already required by the accepted architecture and milestone specification

The experiments illustrate some of these requirements, but are not their source.

| Requirement | Where |
|---|---|
| Deterministic phrase routing remains first | Specification, section 3 |
| The harness stays independent of transports and vendors; adapters live outside it | Specification, sections 3 and 4 |
| **Native Ollama is the initial adapter**, unless a later decision changes it | Specification, section 3 |
| A provider yields text fragments and an explicit completion signal; EOF alone is not success | Specification, section 7 |
| Truncated, malformed, failed or cancelled generations do not commit a turn | Specification, sections 4 and 7 |
| Provider cleanup finishes before the synchronous commit boundary | Specification, section 7 |
| At most one concurrent generation initially, with a controlled busy response | Specification, section 7 |
| Credentials and private provider error bodies stay out of logs, events and responses | Specification, section 4 |
| Time to first visible text, duration, usage and failures are measured; missing usage is unknown, not zero | Specification, section 7 |
| Ordinary tests use deterministic fake providers | Specification, section 7 |
| Conversation ownership, isolation and terminal-event guarantees remain in force | Specification, section 4; ADR 0002 |
| The frontend never automatically resends a message with an unknown outcome | Specification, section 4 |
| Each adapter defines and tests its redirect and proxy behaviour, and never logs request headers | ADR 0003 |

### Suggested by these experiments

- Preserve exact fragment text and do not infer token counts from fragment counts.
- Let the completion signal carry a reason that separates a normal end from a length limit.
- Make validation of the service's termination sequence the adapter's responsibility.
- Continue reading after the finish reason where usage or an end marker may follow.
- Use small text streams as deterministic wire-protocol fixtures.

The OpenAI-compatible endpoint is supplementary research for future provider integration. It offers the possibility of reuse across services, but each service would still need its own validation and capability decisions.

### Design input for checkpoint 03.2A

**This is a decision from the architectural discussion of 2026-12-27. It is not a result of these experiments, and no contract has been designed or implemented.** It has since been approved as a requirement in section 7 of the [specification](../specifications/milestone-03-inference.md), whose wording is authoritative.

- Nexus should support both streaming and non-streaming inference services through a single asynchronous streaming provider contract.
- A native non-streaming response may be normalized into one text fragment followed by completion.
- Consumers that require a complete response may collect and validate that stream.
- Artificial token-by-token playback of an already completed response is not required.

```text
Streaming service       fragment, fragment, ... completion ──┐
                                                             ├─► one async stream
Non-streaming service   one fragment, completion ────────────┘
```

The exact types, event structure, completion semantics and error contract remain subject to the 03.2A design review.

### Still open for design review

- The exact provider contract, including how it represents the terminal outcome, optional usage and errors (03.2A).
- How unknown completion reasons and late or missing usage are handled (03.2A and 03.2B).
- What completion validation each supported protocol needs (03.2B for native Ollama).
- Inference deadlines, provider inactivity and slow consumers (before integration in 03.4).
- Exact lifecycle-event additions (03.4) and the frontend treatment of partial answers (03.5).
- Which observability fields are exposed and where they live (03.2C).

## 12. Deterministic test fixtures for the next checkpoints

We do not need a real model to produce the same answer each time in order to verify stream handling. The recorded streams can inform later tests, but this note holds only excerpts with repeated metadata removed. Unless the full terminal output is recovered, **fixtures based on it are partly synthetic and must be labelled so.**

The table separates what was observed from what Nexus should do. No Nexus behaviour was tested in this study.

| Fixture | Evidence for the input | Proposed Nexus behaviour |
|---|---|---|
| Native successful stream | Observed; all fragments recorded, most metadata not | Concatenate exact text; capture completion and usage |
| SSE successful stream | Observed; excerpt recorded | Decode text, finish reason, usage and sentinel |
| Empty `choices` in the usage event | Observed | No indexing failure |
| SSE truncation | Observed; excerpt recorded | No conversation commit |
| Native and compatible HTTP 404 | Observed | Safe neutral failure; not parsed as a text stream |
| Accented characters, leading spaces and subwords | Observed | Exact reconstructed text |
| Native streaming truncation | Synthetic; observed only without streaming | No conversation commit |
| U+0085, U+2028 and U+2029 inside text | Synthetic; first two reproduced with a stub | Records split only at `\n` |
| Records split across arbitrary network reads | Synthetic; reproduced with a stub | Correct framing; no dependence on packet boundaries |
| Stream ends without a terminal signal | Synthetic; reproduced with a stub | Failure, never success |
| Error record after HTTP 200 | Synthetic; reproduced with a stub | Safe neutral failure |
| Malformed or contradictory records | Synthetic | Rejected; nothing committed |
| Missing usage | Synthetic | Unknown, not zero |
| Consumer cancelled during a stream | Synthetic | Adapter closes its stream (03.2B); the run commits nothing and releases the conversation (03.4) |

"Reproduced with a stub" refers to the teaching script and the results in section 5, not to an adapter.

For a real-service smoke test, retain checks of shape, completion, nonempty answer and plausibility rather than making an exact model-generated sentence a mandatory regression assertion. The full answer was identical in every recorded run of this model with temperature zero and a fixed seed. We did not test whether those settings caused it, and it is not guaranteed across runtime versions, model revisions or hardware.

## 13. Knowledge check

1. Why can't we extract text by splitting the response into network packets?
2. Why should each fragment not be stripped or joined with spaces?
3. Is every fragment a token? What evidence do we have?
4. Why is receiving HTTP 200 and `[DONE]` insufficient to establish a successful run?
5. Why does the compatible stream continue after `finish_reason: stop`?
6. What does the measured TTFT of 0.851 s mean? What does it not mean?
7. Where do vendor field names belong, and why?
8. Can the engine commit text to history as soon as the browser displays it?
9. Does waiting for Ollama block all other Nexus connections?
10. Why is the current step-timeout helper not automatically suitable for a streaming response?
11. Does Ollama's compatible API prove that every cloud provider can use the same implementation?
12. How can we test these failure cases without inference charges?

### Answer key

1. Transport delivers bytes and may split or combine protocol records. Parse the framing before decoding complete messages.
2. Spaces and subword boundaries are part of the original text. Concatenate exactly.
3. No general equivalence is established. Here, 50 text fragments happened to match 50 reported output tokens.
4. The truncation experiment returned both HTTP 200 and the sentinel, but the generation ended because of the length limit. A complete protocol exchange can contain an incomplete answer.
5. The finish event describes the model's outcome. In the observed stream, a usage event and end sentinel follow it. An adapter must consume and validate the required protocol sequence.
6. It is client-measured elapsed time to first nonempty visible text in one run. The exact start of the measurement is uncertain, and the run was probably a cold start. It does not measure an internal token, browser paint, voice output or total run latency.
7. In the provider adapter. The engine consumes neutral concepts so that its control flow does not depend on Ollama or OpenAI JSON.
8. No. The text is provisional. The full turn is committed only at the successful engine completion boundary.
9. Not when the client is awaiting asynchronous I/O cooperatively. Other runnable tasks can progress. Blocking CPU or synchronous I/O can still stall the event loop.
10. The current helper limits one awaited result, and a time limit held across a `yield` can cancel the consumer's own code. Streaming introduces multiple reads, generator suspension, overall deadlines and downstream backpressure.
11. No. It establishes this service's behavior for the tested requests. Other services need explicit conformance and capability checks.
12. Use deterministic fake providers and captured or synthetic protocol records, including missing terminals, truncation and errors. Keep live smoke tests separate.

## 14. Evidence, limitations and references

### Evidence

This record is based on the terminal output supplied by Kenneth on 2026-12-27: native curl streaming, a Python client timing result, OpenAI-compatible SSE success and truncation, and the two nonexistent-model responses.

The examples retain the observed values and explicitly omit repeated envelope fields where noted. The Python example is a reproducible teaching reconstruction. Neither the commands nor measurements were independently rerun during preparation of this document. The full terminal output and the original Python script are not in the repository.

A documentation review by Claude Code on the same day recalculated the figures, checked the internal links and compared the note with the source, the specification and the ADRs. It ran the teaching script only against a local stub server and did not contact Ollama. The results marked as reproduced come from that review; its temporary scripts were not kept in the repository.

These are small, illustrative experiments against one local model and service. No controlled throughput comparison, load test, cost benchmark, remote-host test, model quality evaluation, or cancellation test was performed. No Nexus application code was changed.

### Supplementary official documentation

The following Ollama documentation pages or relevant excerpts were consulted during the streaming study:

- [Streaming](https://docs.ollama.com/capabilities/streaming)
- [OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility)
- [OpenAI-compatible Chat Completions](https://docs.ollama.com/api/openai-chat-completions)
- [Thinking](https://docs.ollama.com/capabilities/thinking)

They provide background for the request options and streaming concepts. The recorded terminal output remains the evidence for the observed behavior. These pages were not all read in full, and licenses were not checked for this note. The documentation review did not open them.

### Nexus documents

- [Teachable Moment 01 — Async harness](Nexus-Teachable-Moment-01-Async-Harness.md)
- [Teachable Moment 02 — Raw inference](Nexus-Teachable-Moment-02-Raw-Inference.md)
- [EXP-001 — Local model comparison](experiments/EXP-001-Local-Model-Comparison.md)
- [Milestone 03 specification](../specifications/milestone-03-inference.md)
- [ADR 0001 — HTTP streaming for conversations](../adr/0001-http-streaming-for-conversations.md)
- [ADR 0002 — Harness execution architecture](../adr/0002-harness-execution-architecture.md)
- [ADR 0003 — Inference configuration and secret management](../adr/0003-inference-configuration-and-secret-management.md)
- [References and provenance](../references.md)

## 15. What comes next

Checkpoint 03.1C was a study of the wire protocols. Its acceptance covers this study, not a provider contract or an adapter.

The next design checkpoint, 03.2A, requires separate authorization. It is where we should define the neutral inference contract and examine how text, usage, completion and failures are expressed in Python, starting from the design input in section 11. Implementing adapters, context construction, engine integration and frontend rendering should remain separate reviewable steps.

The lesson is not simply how to print tokens as they arrive. It is how to turn an external, fallible stream into a correctly owned and observable harness run without mistaking partial output for a successful result.
