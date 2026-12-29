# Agent harness engineering — study progress

**Living document**, started 2026-12-28. Last checked against the code on 2026-12-28, at `72c00e2`. Checkpoint 04.1, device audio and the Lab, was added afterwards to sections 1, 6, 9, 10, 11 and 13. It was **accepted and closed on 2026-12-28**, at `1631f5f`. It raises no maturity: the voice pipeline does not exist yet. Checkpoint 04.2 added speech services to sections 5, 6, 11 and 13: 04.2a was **accepted** at `622b93b`, and 04.2b, the Lab and measurements, was accepted in principle. **Corrections of its measuring tools await their review.** It raises no maturity either.

It connects what we study with what Nexus really does. It is **not the product roadmap**: priorities are in the [Milestone 03 specification](../specifications/milestone-03-inference.md#5-checkpoint-plan), and postponed work is in the [register](../roadmap/deferred-work.md). If they disagree with this document, they apply.

## How to read it

| Maturity | Meaning |
| --- | --- |
| **Validated** | Integrated, tested and accepted within a defined scope |
| **Experimental** | Integrated and tested, but with known weaknesses in real use, or basic by intention |
| **Prototype** | Works for a narrow case, and is expected to be replaced or extended |
| **Pending** | Not implemented. An empty module counts as pending |

| Mark | How well the link to a source is verified |
| --- | --- |
| **[read]** | The chapter was read for Nexus, according to [references](../references.md#agent-harness-design) |
| **[title]** | Only its title and summary in the public table of contents were checked |
| **[curriculum]** | Named in our notes, from the curriculum that Kenneth supplied. The lesson itself was not inspected |
| **[file]** | Only the name of a file in the course repository suggests it. **The lesson is unverified** |
| **Unverified** | No matching lesson or chapter is known |

*Book* is Claude Code From Source, an unofficial account whose details are unverified. *Course* is Agent Harness Engineering. Neither is a specification for Nexus. No course code was used.

## Overview

| # | Capability | Maturity | Next step |
| --- | --- | --- | --- |
| 1 | [Asynchronous streaming execution](#1-asynchronous-streaming-execution) | Validated | Use from voice |
| 2 | [Agentic tool loop](#2-agentic-tool-loop) | **Pending** | Not scheduled |
| 3 | [Intent routing](#3-intent-routing) | Prototype | Evaluation of alternatives |
| 4 | [Skills and tools](#4-skills-and-tools) | Prototype | More than one skill |
| 5 | [Model inference](#5-model-inference) | Validated for local Ollama | Further adapters, deferred |
| 6 | [Concurrency and isolation](#6-concurrency-and-isolation) | Validated between runs | Issues #5 to #7 |
| 7 | [Context management](#7-context-management) | Experimental, basic | Rest of 03.3, after voice |
| 8 | [Persistent memory](#8-persistent-memory) | **Pending** | Not scheduled |
| 9 | [Environment, permissions and sandbox](#9-environment-permissions-and-sandbox) | **Pending**, except local-only access | Before tools with side effects |
| 10 | [Observability](#10-observability) | Validated for requests. For voice: live trace, persistent diagnostics and their history in Activity implemented, not yet tried on the Donkey | Trials on the Donkey, then [step D](../specifications/voice-diagnostics.md#10-steps) |
| 11 | [Evaluation](#11-evaluation) | **Pending**; only experiments and one benchmark | 03.6, after voice |
| 12 | [Subagents and coordination](#12-subagents-and-coordination) | **Pending** | Not scheduled |
| 13 | [Voice as a channel](#13-voice-as-a-channel) | **Next**; device link validated, pipeline pending | Review of 04.2b, then the pipeline (04.3) |

**In one sentence:** Nexus has a sound engine for one pass, which either executes one skill or asks one model. It is not yet an agent that decides, acts and observes repeatedly.

## 1. Asynchronous streaming execution

- **Principle:** a run is a stream of events with one owner. Its result is committed at one point, or not at all.
- **Sources:** book, chapter 5, *The Agent Loop* [read], for the generator only; course, section 3, bare conversation loop [curriculum].
- **Nexus:** `AgentEngine.open_run` and `_execute` in [engine.py](../../src/hic_svnt_nexus/harness/engine.py); [events.py](../../src/hic_svnt_nexus/harness/events.py); delivery in [streaming.py](../../src/hic_svnt_nexus/backend/streaming.py).
- **Study:** [Teachable Moment 01](Nexus-Teachable-Moment-01-Async-Harness.md), [03](Nexus-Teachable-Moment-03-Streaming-Inference.md) and [06](Nexus-Teachable-Moment-06-From-Model-to-Browser.md); [08](Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md#6-why-the-deadline-must-not-belong-to-the-borrower), on deadlines of a suspended generator; [EXP-008](experiments/EXP-008-HTTP-Backpressure-and-Stalled-Consumers.md); ADRs [0001](../adr/0001-http-streaming-for-conversations.md), [0002](../adr/0002-harness-execution-architecture.md) and [0005](../adr/0005-delivery-deadlines-and-connection-isolation.md).
- **The pattern beyond the harness:** experiments of the [Lab](../../src/hic_svnt_nexus/lab/README.md) are streams with one owner too, ended by closing the request, without an agent or a model. `test_lab_api.py` has the same cases of slow and vanished clients.
- **Evidence:** `test_engine.py`, `test_generation.py`, `test_inference_api.py` with real sockets, browser tests, and [live acceptance](../specifications/milestone-03-inference.md#live-acceptance).
- **Remaining:** cancelling a run explicitly from another connection, before remote access.

## 2. Agentic tool loop

- **Principle:** the model chooses an action, the harness executes it, and the result goes back to the model, until it is done or a limit is reached.
- **Sources:** book, chapter 5 [read]; course, section 5, ReAct loop [curriculum].
- **Nexus:** **not implemented.** The engine makes one pass. `harness/loop.py`, `harness/policies.py` and `harness/tools/` are empty, and the provider contract has no tool calls.
- **Study:** [ADR 0002](../adr/0002-harness-execution-architecture.md) explains the single pass.
- **Evidence:** none.
- **Remaining:** tool calls in the provider contract, a limit for iterations and cost, permissions (9), and context for tool results (7). Out of scope of Milestone 03.

## 3. Intent routing

- **Principle:** answer predictably without a model where that is reliable, and use inference for the rest.
- **Sources:** unverified. Deterministic-first is a decision of Nexus, not taken from either source.
- **Nexus:** `PhraseRouter` in [router.py](../../src/hic_svnt_nexus/harness/router.py), with the English [phrases](../../src/hic_svnt_nexus/skills/datetime/phrases.py) for time and date. A whole request must match; everything else goes to the model. **A narrow, integrated prototype, not a finished system for understanding intent.**
- **Study:** [Teachable Moment 01](Nexus-Teachable-Moment-01-Async-Harness.md).
- **Evidence:** `test_datetime_skill.py`, `test_engine.py`. The accuracy with real requests was never measured.
- **Remaining:** other languages and phrasings, errors of speech recognition, extraction of arguments, and a comparison with a classifier ([D3](../roadmap/deferred-work.md#d3-evaluation-harness)). `inference/decision/` is empty.

## 4. Skills and tools

- **Principle:** a small contract separates choosing a capability from executing it.
- **Sources:** book, chapter 6, *Tools* [read], and chapter 12, *Extensibility* [title]; course, tools as one of six components in section 2 [curriculum], bash tool `04-03` [file].
- **Nexus:** the contract in [skill.py](../../src/hic_svnt_nexus/harness/skill.py), a [registry](../../src/hic_svnt_nexus/skills/registry.py), and one skill, [date and time](../../src/hic_svnt_nexus/skills/datetime/skill.py). No model can call it.
- **Study:** [Milestone 02 specification](../specifications/milestone-02-agent-harness.md).
- **Evidence:** `test_datetime_skill.py`, `test_engine.py`, `test_boundaries.py`; [Milestone 02 validation](../specifications/milestone-02-validation.md).
- **Remaining:** a second skill with arguments and side effects, schemas that a model can read, and permissions. MCP (book, chapter 15 [title]) is not planned.

## 5. Model inference

- **Principle:** the harness depends on a neutral contract. An adapter turns the behaviour of one service into it, including every way to fail.
- **Sources:** book, chapter 4, *Talking to Claude* [title]; course, section 3, lessons 15, 17 and 18 [curriculum].
- **Nexus:** the contract in [inference.py](../../src/hic_svnt_nexus/harness/inference.py), and the native adapter in [ollama.py](../../src/hic_svnt_nexus/inference/llm/ollama.py).
- **Study:** Teachable Moments [02](Nexus-Teachable-Moment-02-Raw-Inference.md) to [05](Nexus-Teachable-Moment-05-Ollama-Adapter.md); [EXP-001](experiments/EXP-001-Local-Model-Comparison.md) and [EXP-003](experiments/EXP-003-Request-Translation-and-NDJSON-Framing.md) to [EXP-005](experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md); ADRs [0003](../adr/0003-inference-configuration-and-secret-management.md) and [0004](../adr/0004-inference-provider-contract.md).
- **The same principle for speech:** [voice/speech.py](../../src/hic_svnt_nexus/voice/speech.py) is a contract without a provider in it, and the shared exchange with a service moved out of the Ollama adapter to [exchange.py](../../src/hic_svnt_nexus/inference/exchange.py). HTTP libraries log on their own before an adapter can judge an answer, so their logs are discarded.
- **Evidence:** `test_inference_contract.py`, `test_ollama_*.py` with captured responses, and live use with Ollama on one computer.
- **Remaining:** a second provider, which would test whether the contract is neutral ([D6](../roadmap/deferred-work.md#d6-additional-adapters)), and services on other computers ([D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer)).

## 6. Concurrency and isolation

- **Principle:** shared machinery, separate state for each run, and explicit limits instead of hidden queues. A shared resource keeps a permanent owner, who lends it for a limited time and decides when it is usable again.
- **Sources:** book, chapter 7, *Concurrent Tool Execution* [read], which is about tools within one run and has no counterpart here; chapter 3, *State* [read]. Course: unverified. **Leases of resources: unverified in both;** the pattern is established elsewhere, see the [note](Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md#11-where-these-ideas-come-from).
- **Nexus:** leases in [conversations.py](../../src/hic_svnt_nexus/memory/conversations.py), admission in [ollama.py](../../src/hic_svnt_nexus/inference/llm/ollama.py), and [supervisor.py](../../src/hic_svnt_nexus/core/supervisor.py). Time-limited loans of a device, in [session.py](../../src/hic_svnt_nexus/devices/wyoming/session.py) and [loan.py](../../src/hic_svnt_nexus/devices/wyoming/loan.py).
- **Study:** **[Teachable Moment 08: ownership, borrowing and leasing](Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md)**; [EXP-002](experiments/EXP-002-Local-Inference-Concurrency-and-Mixed-Workloads.md), [EXP-006](experiments/EXP-006-Admission-Control-and-Concurrent-Generation.md), [EXP-007](experiments/EXP-007-Cancellation-and-Timeout-Recovery.md), [EXP-010](experiments/EXP-010-Device-Audio.md); ADRs [0005](../adr/0005-delivery-deadlines-and-connection-isolation.md) and [0007](../adr/0007-lending-devices-to-experiments.md).
- **One GPU for three models:** in a single trial of [EXP-011](experiments/EXP-011-Speech-Services.md), speech synthesis took about four times as long while Ollama generated. Admission in Nexus cannot prevent that.
- **Evidence:** `test_ollama_limits.py`, `test_conversations.py`, `test_device_loan.py`, `test_lab_api.py`, and [four overlapping live runs](Nexus-Teachable-Moment-07-Observability.md#overlap-calculated-from-the-records).
- **Remaining:** [issues #5, #6 and #7](../roadmap/deferred-work.md#follow-up-investigations). Whether the GPU computes answers simultaneously is unknown.

## 7. Context management

- **Principle:** the model knows only what is sent. Choosing it is a task of the harness, with a budget.
- **Sources:** book, chapter 5 [read], and chapter 17, *Performance* [title]; course, context as a component in section 2 [curriculum], system prompts `02-04` and compaction `07-02` [file].
- **Nexus:** **basic.** `select_history` in [generation.py](../../src/hic_svnt_nexus/harness/generation.py) sends the latest whole turns within a number of characters. `memory/context_builder.py` is empty.
- **Study:** [EXP-001, section 9](experiments/EXP-001-Local-Model-Comparison.md#9-implications-for-nexus).
- **Evidence:** `test_generation.py`. **Known weakness:** facts were lost in a long live conversation, and the cause is not established.
- **Remaining:** required for Milestone 03, with the open questions in [D2](../roadmap/deferred-work.md#d2-advanced-context-management).

## 8. Persistent memory

- **Principle:** what should outlast a conversation is stored deliberately, and retrieved when relevant.
- **Sources:** book, chapter 11, *Memory* [title]; course, memory as a component in section 2 [curriculum], `memory-search-prompt` [file].
- **Nexus:** **not implemented.** Conversations are kept in memory and end with the process. `memory/store.py` and `persistence/` are empty.
- **Study:** [completion boundary](../specifications/milestone-02-agent-harness.md#completion-boundary) in the Milestone 02 specification: a persistent store would have to await, which needs a new design.
- **Evidence:** none.
- **Remaining:** everything, including privacy; outside Milestone 03, see [D2](../roadmap/deferred-work.md#d2-advanced-context-management).

## 9. Environment, permissions and sandbox

- **Principle:** the harness, not the model, decides what may be done and where it runs.
- **Sources:** book, chapter 6 [read] and chapter 1, *Architecture* [title], both mentioning permissions; course, environment as a component in section 2 [curriculum], `harness/sandbox` [file].
- **Nexus:** **no permissions and no sandbox**, and nothing yet that needs them: the only skill reads the clock. What exists protects access: inference, activity and the Lab stay on this computer, and other websites cannot start an experiment.
- **Study:** [ADR 0005](../adr/0005-delivery-deadlines-and-connection-isolation.md); [Teachable Moment 08](Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md#an-interface-of-capabilities), on a narrow interface that is no security boundary.
- **Evidence:** `test_inference_activation.py`, `test_activity_api.py` and `test_lab_api.py`, for access only.
- **Remaining:** permissions before the first tool with side effects, and the [blockers](../roadmap/deferred-work.md#blockers-that-are-not-deferred) before access from the network.

## 10. Observability

- **Principle:** record once how a request was processed, never what was said, and let every view use that record. What was said is kept apart by its type, for local diagnosis only, and only if somebody turns that on.
- **Sources:** course, section 10 [curriculum]. Book: unverified; no chapter is devoted to it.
- **Nexus:** [records.py](../../src/hic_svnt_nexus/harness/records.py) and [observability/](../../src/hic_svnt_nexus/observability/): log, local file, Activity page, and optional export to LangSmith.
- **Study:** [Teachable Moment 07](Nexus-Teachable-Moment-07-Observability.md); [ADR 0006](../adr/0006-optional-export-to-langsmith.md); [ADR 0008](../adr/0008-local-diagnostic-content.md).
- **Evidence:** `test_observability_*.py`, `test_activity*.py`, live use, two independent static reviews, and the [closure record](../specifications/milestone-03-inference.md#closure-record-for-032b5d).
- **Beside the records:** the Lab shows the messages of one device with the times at which they occurred. It answers no request, so it creates no record and does not appear in Activity.
- **Remaining:** history, trends and costs are deferred in [D9](../roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs). For voice, trials on the Donkey, a review of the last corrections of the history, and `voice_turn` in the standard records.
- **Learned with voice diagnostics,** from the design and its tests, and not yet from a real failure:
  - **Deleting is harder than storing.** What waits in a queue, and a turn that is still running, would bring deleted text back. A number for each period of collection solves both.
  - **A retention is only as exact as the unit that is deleted.** Files for each hour make "24 hours" mean 24 to 25.
  - **The time of an event is not the time of its storage.** The review found that a slow disk would have extended the retention.
  - **A task in the background fails silently unless somebody asks it.** The review found this too: expiry could fail while Settings looked healthy.
  - **A deletion ends at the border of the program.** Backups keep what Nexus has deleted.
  - **A revision that restarts at 1 proves nothing later.** The values have to be stored with it.

## 11. Evaluation

- **Principle:** tests show that the harness works. Only an evaluation shows whether the assistant is good.
- **Sources:** course, `verification_scripts` and optimization loop `09-04` [file]. Book: unverified.
- **Nexus:** **incomplete.** `evals/` is empty. The experiments measured models and timing by hand; they are no repeatable evaluation. Nor is the Lab: it shows how something behaves once. The benchmark of speech services in [EXP-011](experiments/EXP-011-Speech-Services.md) is the first that is repeatable: fixed inputs with checksums, a measure for word errors, and recorded versions. Its full run is pending, and it uses synthetic voices only.
- **Study:** [EXP-001](experiments/EXP-001-Local-Model-Comparison.md), [EXP-002](experiments/EXP-002-Local-Inference-Concurrency-and-Mixed-Workloads.md).
- **Evidence:** none about the quality of answers or routing.
- **Remaining:** the small reproducible set is required for Milestone 03 (03.6); see [D3](../roadmap/deferred-work.md#d3-evaluation-harness).

## 12. Subagents and coordination

- **Principle:** separate contexts for separate tasks, with a coordinator that owns the result.
- **Sources:** book, chapters 8 to 10 [title]; course, subagents `08-04` [file].
- **Nexus:** **not implemented** and out of scope of Milestone 03. It would need the loop (2) first.
- **Study, evidence:** none.
- **Remaining:** a real need for it.

## 13. Voice as a channel

- **Principle:** voice is another way into the same harness, not a second harness.
- **Sources:** unverified; no lesson or chapter about voice is known.
- **Nexus:** the link to a device is validated: [devices/wyoming/](../../src/hic_svnt_nexus/devices/wyoming/) connects, reconnects, plays sounds, matches their acknowledgements and recovers. Audio of the microphone is measured and discarded. The [Lab](../../src/hic_svnt_nexus/lab/README.md) exercises all of it. Contracts and adapters for speech recognition and synthesis are accepted ([voice/speech.py](../../src/hic_svnt_nexus/voice/speech.py), 04.2a). The Lab tries each alone, with synthetic speech (04.2b, awaiting review). **No microphone is connected to them, and the path to the harness does not exist.**
- **Study:** [Milestone 01 validation](../specifications/milestone-01-validation.md); [EXP-010](experiments/EXP-010-Device-Audio.md), on turn-taking and acknowledgement; [EXP-009](experiments/EXP-009-Voice-Design-Measurements.md) and [EXP-011](experiments/EXP-011-Speech-Services.md), on the speech services. **A recognizer always answers:** Whisper turned silence into "Thank you."
- **Evidence:** `test_wyoming_*.py`, `test_speech_*.py`, and a physical Donkey in Milestones [01](../specifications/milestone-01-validation.md) and [02](../specifications/milestone-02-validation.md).
- **Remaining:** the review of 04.2b, its full benchmark and the privacy gate ([specification](../specifications/milestone-04-speech-services.md)), conversation (04.3), and records (04.4), all in the [specification](../specifications/milestone-04-voice.md#11-checkpoints); also [issue #3](https://github.com/kjpou1/hic_svnt_nexus/issues/3).

## Maintaining this document

- Update a section when a checkpoint is accepted: maturity, evidence and what remains. Change the date and commit at the top.
- Raise the maturity only with evidence. Code that exists but is not integrated does not count.
- Upgrade a mark only after the lesson or chapter was really read, and record that in [references](../references.md) too.
- Link to details; do not repeat them here.
