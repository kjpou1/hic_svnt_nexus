# EXP-006 — Admission Control and Concurrent Generation

- **Date:** 2026-12-27
- **Checkpoint:** Milestone 03, stage 03.2B.4
- **Status:** Live investigation concluded. **The cause of the serialization is not established.** This record does not accept the checkpoint.
- **Operator:** Kenneth Pouncey. Record written by Claude, without further requests.
- **Evidence:** Kenneth's summary of the terminal output. The output itself was not available when this was written, so **individual timings, rates and commands are missing** and are not estimated.

## 1. Research question

Are requests that Nexus admits really served together, and is the one over the limit refused without disturbing them?

The admission counter itself is covered by automated tests. They cannot show what Ollama does with admitted requests.

## 2. Method

The `concurrency` experiment of [`scripts/inference_experiments.py`](../../../scripts/inference_experiments.py) uses the configured limit and one shared client. In each of three rounds it sends one long request more than the limit at once, and a short one as soon as a place is free. It reports when each text began and ended, so that overlapping generation can be told from generation one after another.

A direct control was run in addition, to see whether Ollama generates several answers at once without this experiment.

## 3. Observations

| Observation | Result |
|---|---|
| Initial run | The admitted requests were **serialized**: they were generated one after another |
| Direct control | Generations **overlapped** |
| After an intervening reload of the model | **Four** generations at once again |

The exact order and timing of the control relative to the reload is not recorded here.

## 4. Analysis

**Admission is not parallel service.** Nexus limits how many requests it sends. Whether they are generated together is decided by Ollama. An admitted request may therefore wait at the service, and that wait counts towards `read_timeout` and `overall_timeout`.

**The cause is unknown.** The control shows that Ollama could generate in parallel. Concurrency returned after the model was reloaded. Neither shows why the first run was serialized:

- The reload came between the runs, so other conditions may have changed with it. That concurrency returned *after* it does not prove that it returned *because* of it.
- The same code later reached four at once. The client and adapter therefore do not always serialize, but this does not exclude that they contributed.
- The state of Ollama during the serialized run, such as its number of parallel slots, its memory and its log, was not recorded.

[EXP-002](EXP-002-Local-Inference-Concurrency-and-Mixed-Workloads.md) had seen up to eight overlapping generations with direct requests. Together, the two records show that parallel generation is possible on this computer, but not guaranteed.

## 5. Consequences

- The approved limit of four for the MacBook stays. It is an upper bound for what Nexus sends, not a promise of parallel service.
- Nothing may depend on parallel generation for correctness. Deterministic requests do not use the model at all.
- With serialized generation, a short spoken request could wait for a long one. This matters for integration, although it is not an error.

## 6. Limitations

- One computer, one model, one session.
- Without the terminal output, this record cannot support statements about latency, throughput or the time to a `busy` refusal.
- The serialization has not been reproduced deliberately.

## 7. Follow-up

Find a way to reproduce the serialization, and record Ollama's state when it happens. See [issue #5](https://github.com/kjpou1/hic_svnt_nexus/issues/5), and F1 in the [register of deferred work](../../roadmap/deferred-work.md#follow-up-investigations).
