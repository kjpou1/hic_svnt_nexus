# EXP-005 — Thinking, Truncation and Captured Responses

- **Date:** 2026-12-27
- **Checkpoint:** Milestone 03, stage 03.2B.4
- **Status:** Captures performed, reviewed and approved as fixtures by Kenneth. Acceptance of the checkpoint is recorded in the [specification](../../specifications/milestone-03-inference.md#closure-record-for-032b4).
- **Operator:** Kenneth Pouncey. Analysis: Claude, from the stored captures and without further requests.
- **Revision:** `65fcb7eb1812b873a0410b5ff1a71c58aab63e74`, clean working tree, recorded by the capture tool
- **Evidence:** [`tests/fixtures/captures/ollama/`](../../../tests/fixtures/captures/ollama/), with the exact body bytes and their provenance

## 1. Research questions

1. How does Ollama stream thinking, and how long does a user see nothing meanwhile?
2. How does a native stream end when the output limit is reached, with and without thinking?
3. Does the adapter interpret real responses as the synthetic tests assume?

This is a study of the protocol, **not a comparison of thinking modes**; see [section 6](#6-limitations).

## 2. Setup

The [probe](../../../scripts/inference_probe.py) sent one tracked scenario per run through the real adapter, HTTPX and a local Ollama, and copied the response while the adapter read it.

| Common setting | Value |
|---|---|
| Ollama | 0.40.21 |
| Model | `qwen3.5:4b`, digest `7f3251fa6878…`; `no-such-model` for the missing model |
| Sampling | Temperature 0, seed 42 |
| Limits | `read_timeout` 30 s, `overall_timeout` 120 s |

The captures differ in more than one setting:

| Capture | Prompt | `think` | `num_predict` | `num_ctx` |
|---|---|---|---:|---:|
| `answer` | System message, and why the sky is blue | false | 128 | **not sent** |
| `truncated` | Why the sky is blue | false | 8 | 4096 |
| `thinking` | 17 + 25, number only | true | 2048 | 4096 |
| `thinking-truncated` | 17 + 25, number only | true | 32 | 4096 |
| `missing-model` | As `answer` | false | 128 | 4096 |

`answer` was taken about three minutes before the others. As a fixture, it also covers a request without `num_ctx`.

## 3. Results

| | `answer` | `truncated` | `thinking` | `thinking-truncated` | `missing-model` |
|---|---:|---:|---:|---:|---:|
| HTTP status | 200 | 200 | 200 | 200 | 404 |
| Reason or error | `stop` | `length` | `stop` | `length` | `model_not_found` |
| **Complete answer** | yes | **no** | yes | **no** | **no** |
| Records | 51 | 9 | 159 | 29 | 1 |
| … with visible text | 50 | 8 | 2 | 0 | – |
| … with thinking | 0 | 0 | 156 | 28 | – |
| Output tokens | 50 | 8 | 198 | 32 | – |
| Input tokens (cached) | 37 (0) | 23 (1) | 26 (1) | 26 (22) | – |
| First thinking | – | – | 0.113 s | 0.107 s | – |
| First visible text | 0.186 s | 0.139 s | 2.410 s | never | – |
| End of the body | 0.775 s | 0.230 s | 2.443 s | 0.481 s | 0.016 s |
| Model load, reported | 1.1 ms | 1.4 ms | 1.4 ms | 1.3 ms | – |
| Body, bytes | 6671 | 1351 | 22556 | 4273 | 43 |
| Largest record, bytes | 320 | 320 | 322 | 322 | 43 |

Times count from sending the HTTP request until the piece arrived from HTTPX. The probe's own TTFT starts slightly earlier. Record sizes exclude the newline.

## 4. Observations

**Thinking arrives long before the answer.** In `thinking`, the service was active from 0.113 s, but the visible answer, `42`, began at 2.410 s. The adapter drops thinking, so its consumer received nothing in between. A time to first *visible* text alone cannot tell this from a slow service.

**Thinking has its own field.** Thinking records had `message.thinking` and an empty `message.content`. Records with visible text had no `thinking` field. No record had both. The adapter also accepts other combinations, which only synthetic tests cover.

**Thinking spends the same budget as the answer.** In `thinking-truncated`, all 28 records before the terminal one were thinking. The limit of 32 tokens was reached first, so there was no visible text. The HTTP response and the stream were still complete and valid.

**Tokens are not records.** `answer` and `truncated` had one text record per output token. `thinking` reported 198 tokens in 158 records with text or thinking, and `thinking-truncated` 32 in 28. The cause was not investigated. Counting `TextDelta` events is therefore no substitute for reported usage.

**The completion reason is not the completeness of an answer.** Three things must be kept apart:

| Question | Known from | `thinking-truncated` |
|---|---|---|
| Did the whole response arrive? | HTTP and the terminal record | Yes |
| Why did generation end? | `done_reason` | `length` |
| Can it be an answer in a conversation? | `stop`, and some visible text | **No** |

This rule in the tooling is a minimum. The engine's rule for committing a turn belongs to 03.4.

**Records were small.** The largest had 322 bytes, and in every stream it was the terminal one. The provisional limit of 1 MiB is over 3000 times larger. These short answers do not establish a maximum, so they do not justify a lower limit.

**The missing model was reported as assumed:** HTTP 404 with `{"error":"model 'no-such-model' not found"}`, as one JSON object without a newline.

No unexpected fields or protocol violations were found.

## 5. From captures to tests

`tests/unit/test_ollama_replay.py` replays the five responses without a service. Each one is delivered as captured, whole, in single bytes, in pieces of 7 bytes, and split before every newline. The events must match an expected result that was derived from the bytes *without* the adapter and approved by Kenneth. The tests also check that:

- the files are the approved ones;
- the adapter still builds the captured request;
- a real answer without its end is `invalid_response`;
- thinking reaches neither events nor logs.

The synthetic tests remain. Malformed records, errors within a stream, tool calls, silence and failed cleanup are not covered by these captures.

## 6. Limitations

- **No comparison of thinking modes.** Prompts, output limits and cache states differ between the captures with and without thinking, and each ran once. The figures do not show what thinking costs, or whether it improves answers. That needs the same prompts in both modes, with repetitions.
- **No cold start.** The model was already loaded for every generation. [EXP-007](EXP-007-Cancellation-and-Timeout-Recovery.md) records a cold start with the default `read_timeout`.
- One model, one computer, one version of Ollama, and very short answers.
- A prompt that exceeds the context window was not tested.
- The answers were not judged for quality.

## 7. Other investigations in 03.2B.4

- [EXP-006](EXP-006-Admission-Control-and-Concurrent-Generation.md): admission control and concurrent generation
- [EXP-007](EXP-007-Cancellation-and-Timeout-Recovery.md): cancellation and recovery after a timeout

Related: [EXP-004](EXP-004-Live-Ollama-Adapter-and-Normalized-Inference-Performance.md), [Teachable Moment 05](../Nexus-Teachable-Moment-05-Ollama-Adapter.md), [Milestone 03 specification](../../specifications/milestone-03-inference.md#64-checkpoint-032b--native-ollama-adapter).
