# EXP-007 — Cancellation and Timeout Recovery

- **Date:** 2026-12-27
- **Checkpoint:** Milestone 03, stage 03.2B.4
- **Status:** Live investigation concluded. **Whether Ollama stops computing after a cancellation is not established, and recovery on the same client was not demonstrated.** This record does not accept the checkpoint.
- **Operator:** Kenneth Pouncey. Record written by Claude, without further requests.
- **Evidence:** Kenneth's summary of the terminal output. The output itself was not available when this was written, so **individual timings and rates are missing** and are not estimated.

## 1. Research questions

- **A. Cancellation:** does Ollama stop computing when Nexus closes the connection?
- **B. Recovery:** what happens to requests after a timeout while the model loads?

Automated tests show that the adapter closes its connection, frees its place and reports `timeout`. They cannot show what the service does.

## 2. Method

Both use [`scripts/inference_experiments.py`](../../../scripts/inference_experiments.py).

**A.** Ollama does not report whether a cancelled generation goes on. The experiment therefore measures the generation rate of a short request in three situations: on an idle service, beside a long generation, and directly after cancelling one. The verdict is inconclusive if the two controls overlap, or if the rates after cancelling are not clearly like either. The evidence is indirect in every case.

**B.** With the model unloaded and a short `read_timeout`, one client repeats a short request until it succeeds, at most 20 times. The repetition belongs to the experiment: Nexus does not retry. A second part, with an `overall_timeout` during an answer, follows only after a success.

## 3. Observations

| Investigation | Result |
|---|---|
| A, first attempt | The comparison **could not proceed**, so it gave no answer |
| A, second attempt | All **five rounds** completed. Verdict about upstream computation: **inconclusive** |
| B, `read_timeout` of 300 ms | **All 20 attempts ended with an inactivity timeout** |
| Cold start with the normal `read_timeout` of 30 s | **Succeeded** |

## 4. Analysis

### Cancellation

Five complete rounds did not separate "stopped" from "still computing". This is a result about the method as much as about Ollama. It supports **neither** claim. Two things remain distinct:

| Statement | Status |
|---|---|
| Nexus ends its own work, closes the connection and frees its place | Shown by automated tests |
| Ollama stops computing | **Not established** |

If upstream work does continue, a freed place in Nexus does not mean free capacity at the service.

### Recovery

An attempt that times out has waited at least 300 ms, so the 20 attempts lasted at least 6 seconds in total. In [EXP-004](EXP-004-Live-Ollama-Adapter-and-Normalized-Inference-Performance.md), a cold load took 1.2 s, and a loaded model sent its first data within 0.2 s in [EXP-005](EXP-005-Thinking-Truncation-and-Captured-Responses.md). If loading had continued between the attempts, a success might have been expected.

This is *consistent with* loading that starts again after each disconnection. It does not prove it: the state of the model between attempts was not recorded, and a slower load, a queue of abandoned requests or a problem with the shared client would look the same.

The successful cold start used the normal timeout. The experiment closes its client when it gives up, so that success came from another client. **Two things changed at once**, and it is therefore not known whether the first client would have recovered.

The second part of B did not run, because it requires a success in the first. An `overall_timeout` during a real answer remains untested live.

### The default timeout

A cold start succeeded with the default of 30 s. This closes the question from 03.2B.3 for this model and computer. It is one observation and no guarantee for larger models, slower disks or a Raspberry Pi.

## 5. Consequences

- `read_timeout` must be longer than the time to load the model. A shorter one may not merely fail once: here, no attempt succeeded.
- The default of 30 s stays unchanged.
- Repeating a request immediately is not a recovery strategy. The absence of automatic retries in Nexus stays correct.
- The requirements before activation in the [specification](../../specifications/milestone-03-inference.md#closure-record-for-032b3) remain, in particular for the exhaustion of a client's connections.

## 6. Limitations

- One computer, one model, one session, and indirect evidence for A.
- Without the terminal output, this record cannot give rates, durations or the reason why the first comparison stopped.
- Cancellation while loading or while processing the prompt was not examined.

## 7. Follow-up

- Use direct evidence for upstream computation, such as Ollama's log or GPU activity, and measure how throughput recovers after a cancellation. See [issue #6](https://github.com/kjpou1/hic_svnt_nexus/issues/6), and F2 in the [register of deferred work](../../roadmap/deferred-work.md#follow-up-investigations).
- Repeat a request on the *same* client after a timeout, once with a longer `read_timeout`, while recording whether the model is loaded. See [issue #7](https://github.com/kjpou1/hic_svnt_nexus/issues/7), and F3.
