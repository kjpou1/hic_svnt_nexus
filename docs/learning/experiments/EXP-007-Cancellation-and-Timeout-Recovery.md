# EXP-007 — Cancellation and Timeout Recovery

- **Date:** 2026-12-27
- **Checkpoint:** Milestone 03, stage 03.2B.4
- **Status:** Live investigation concluded. **Whether Ollama stops computing after a cancellation is not established, and recovery on the same client was not demonstrated.** Acceptance of the checkpoint is recorded in the [specification](../../specifications/milestone-03-inference.md#closure-record-for-032b4), and does not resolve this.
- **Operator:** Kenneth Pouncey. Analysis: Claude, without further requests.
- **Evidence:** [Terminal evidence](EXP-006-007-Terminal-Evidence.txt), sections 2, 3, 5 and 7: a consolidated copy of the output, not a direct shell log. The revision of these runs was not printed.

## 1. Research questions

- **A. Cancellation:** does Ollama stop computing when Nexus closes the connection?
- **B. Recovery:** what happens to requests after a timeout while the model loads?

Automated tests show that the adapter closes its connection, frees its place and reports `timeout`. They cannot show what the service does.

## 2. Method

Both use [`scripts/inference_experiments.py`](../../../scripts/inference_experiments.py) with the real adapter, HTTPX, and Ollama 0.40.21 with `qwen3.5:4b`.

**A.** Ollama does not report whether a cancelled generation goes on. The experiment therefore measures the same short request in three situations: on an idle service, beside a long answer of 512 tokens, and directly after cancelling such an answer. This evidence is indirect in every case.

**B.** With the model unloaded and a `read_timeout` of 0.3 s, one client repeats a short request until it succeeds, at most 20 times. Nexus itself does not retry. A second part, with an `overall_timeout` during an answer, follows only after a success.

## 3. Cancellation

### First attempt: no comparison

| Request | First text | Elapsed |
|---|---:|---:|
| Idle | 0.038 s | 0.401 s |
| Beside a long answer | **5.515 s** | 5.962 s |

The experiment stopped: when the short request finished, the long answer had ended too. The short one had not run beside it but had waited, as in the serialized run of [EXP-006](EXP-006-Admission-Control-and-Concurrent-Generation.md) just before. No cancellation took place. The output was pasted twice and counts as one run.

### Second attempt: five rounds

Made after the run in EXP-006 in which four answers overlapped. Medians, with the range in brackets:

| Short request | First text | Elapsed | Tokens/s, reported |
|---|---:|---:|---:|
| Idle | 0.091 s (0.040–0.096) | 0.455 s (0.400–0.459) | 79.9 (79.8–81.2) |
| Beside a long answer | 0.070 s (0.070–0.073) | 0.664 s (0.652–0.719) | 49.5 (45.3–50.4) |
| After a cancellation | 0.075 s (0.073–0.082) | 0.534 s (0.528–0.543) | 63.3 (62.4–65.2) |

**Verdict: inconclusive.** The three ranges do not overlap. After a cancellation, the short request was faster than beside a long answer and slower than on an idle service, in every round.

This would fit work that continues briefly and then stops, but also other after-effects of the long answer. The experiment cannot tell them apart:

| Statement | Status |
|---|---|
| Nexus ends its own work, closes the connection and frees its place | Shown by automated tests |
| New requests succeed directly after a cancellation | Observed, 5 of 5 |
| Ollama stops computing | **Not established** |

## 4. Recovery

### A read timeout of 0.3 s

All 20 attempts ended with `timeout`, after 0.304 to 0.315 s each and 6.1 s in total. None succeeded. The limit itself worked as designed.

**No conclusion about loading is justified.** Whether it continued, began again or was blocked by earlier requests was not observed. The second part did not run, so an `overall_timeout` during a real answer remains untested live.

### A cold start with the default of 30 s

`ollama ps` listed no model before this run of the [probe](../../../scripts/inference_probe.py).

| Measurement | Value |
|---|---:|
| Completion | `stop`, 50 fragments |
| First text | 0.846 s |
| Elapsed | 1.441 s |
| Model load, reported | 0.717 s |
| Input tokens (cached) | 37 (0) |

This settles the open check from 03.2B.3 for this model and computer. It is one observation, and no guarantee for larger models, slower disks or a Raspberry Pi.

**It is not a recovery of the first client.** The timeout, the program and its HTTP client were all different.

## 5. Consequences

- A `read_timeout` needs room for loading the model and for waiting behind other answers. EXP-006 observed 12 s of such waiting. The default of 30 s stays.
- A freed place in Nexus must not be taken as free capacity at the service.
- Nexus still does not retry automatically. Twenty immediate repetitions did not help here.
- The requirements before activation in the [specification](../../specifications/milestone-03-inference.md#closure-record-for-032b3) remain, in particular for the exhaustion of a client's connections.

## 6. Limitations

- One computer, one model, one session.
- Indirect evidence for A. No log, GPU activity or state of Ollama was recorded.
- Cancellation while the model loads or processes the prompt was not examined.

## 7. Follow-up

After text integration, with telemetry:

- Obtain direct evidence about upstream computation, and measure how throughput recovers over time. See [issue #6](https://github.com/kjpou1/hic_svnt_nexus/issues/6), and F2 in the [register of deferred work](../../roadmap/deferred-work.md#follow-up-investigations).
- Repeat a request on the *same* client after a timeout, with a sufficient `read_timeout`, while recording whether the model is loaded. See [issue #7](https://github.com/kjpou1/hic_svnt_nexus/issues/7), and F3.
