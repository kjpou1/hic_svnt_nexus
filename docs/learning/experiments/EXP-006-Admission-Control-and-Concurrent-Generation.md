# EXP-006 — Admission Control and Concurrent Generation

- **Date:** 2026-12-27
- **Checkpoint:** Milestone 03, stage 03.2B.4
- **Status:** Live investigation concluded. **The cause of the serialization is not established.** Acceptance of the checkpoint is recorded in the [specification](../../specifications/milestone-03-inference.md#closure-record-for-032b4), and does not resolve this.
- **Operator:** Kenneth Pouncey. Analysis: Claude, without further requests.
- **Evidence:** [Terminal evidence](EXP-006-007-Terminal-Evidence.txt), sections 1, 4 and 6: a consolidated copy of the output, not a direct shell log. The revision of these runs was not printed.

## 1. Research question

Are requests that Nexus admits really generated together, and is the one over the limit refused without disturbing them?

Automated tests cover the admission counter. They cannot show what Ollama does with admitted requests.

## 2. Method

| Setting | Value |
|---|---|
| Ollama, model | 0.40.21, `qwen3.5:4b` |
| Admission limit | 4 |
| Long requests | Different prompts, 256 tokens each |

- **Through Nexus:** the `concurrency` experiment of [`scripts/inference_experiments.py`](../../../scripts/inference_experiments.py) exercises the adapter, its admission limit, one shared HTTPX client and Ollama. Each of three rounds sends five long requests at once, and a short one when the first place is free.
- **Direct control:** a separate script sent four of the same long requests to Ollama over HTTP. It used the configuration and the adapter's request translation, but not `OllamaProvider.stream()`, and had its own client, no fifth request and no short one. It is not a matched benchmark of the adapter.

All long answers end with `length`, which is intended here. They are truncated and would not be complete answers in a conversation.

## 3. Results

The runs in the order of the evidence. Between the first and the second, the model was unloaded for [EXP-007](EXP-007-Cancellation-and-Timeout-Recovery.md); between the second and the third, it was unloaded again and loaded by a cold request.

| | 1. Nexus, initial | 2. Direct control | 3. Nexus, after reload |
|---|---:|---:|---:|
| Rounds | 3 | 1 | 3 |
| **Text streams at once** | **1** | **4** | **4** |
| First text, first request | 0.10–0.18 s | 0.86 s | 0.12–0.15 s |
| First text, last request | **10.3–12.2 s** | 1.20 s | 0.48–0.62 s |
| All four finished after | 14.3–16.0 s | 8.2 s | 7.7–9.2 s |
| Tokens/s per request, reported | 63–85 | – | 29–36 |
| Tokens/s together | 64–72 | about 126 | 112–134 |
| Fifth request | `busy`, under 1 ms | – | `busy`, under 1 ms |
| First text, short request in a free place | **11.2–12.1 s** | – | 0.14–0.16 s |

"Together" is 4 × 256 tokens divided by the time until all four finished. The short request is not counted, although it may have run in the same period. For the control, 256 tokens per answer are inferred from the limit and `length`.

In the first run, each answer began 0.11 to 0.16 s after the previous one had ended, in all three rounds. In the third run, the four overlapped almost completely.

## 4. Analysis

**Nexus did its part in both runs.** In all six rounds, exactly one request was refused at once, the four admitted ones finished, and a freed place was used again.

**Admission is not parallel service.** In the first run, three invocations were active in Nexus while one produced text. The others waited in silence. That silence counts towards `read_timeout`: the longest lasted 12.2 s, well within 30 s, but longer answers or more requests could exceed it.

**Parallel generation is a trade.** With four at once, each request was slower, but all finished sooner, and the last user waited about half a second instead of more than ten.

**The cause is unknown.** Model residency and context, transport, the connection pool and scheduling at the service are hypotheses, not findings:

- Both overlapping runs came after the model had been unloaded, so the control was not made in the state of the first run. It shows that overlap was possible later, not that Nexus caused the serialization.
- The third run used the same Nexus experiment and did overlap. The adapter therefore does not always serialize. This does not exclude that it contributed.
- That overlap returned *after* a reload does not prove that it returned *because* of it.
- The state of Ollama before the first run was not recorded.

The first cancellation comparison in EXP-007, made directly after the first run, shows the same waiting.

## 5. Consequences

- The approved limit of four stays. It is an upper bound for what Nexus sends, not a promise.
- Nothing may depend on parallel generation. Deterministic requests do not use the model.
- A short spoken request may have to wait for long answers. This is what integration must tolerate, and what later telemetry should make visible.

## 6. Limitations

- One computer, one model, one session, and only one round of the control.
- The serialization was not reproduced deliberately.
- Times include local processing and terminal output. The runs are not a controlled benchmark.

## 7. Follow-up

After text integration, with telemetry: reproduce the serialization and record Ollama's state while it happens. See [issue #5](https://github.com/kjpou1/hic_svnt_nexus/issues/5), and F1 in the [register of deferred work](../../roadmap/deferred-work.md#follow-up-investigations). Earlier measurements of parallel generation are in [EXP-002](EXP-002-Local-Inference-Concurrency-and-Mixed-Workloads.md).
