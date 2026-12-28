# Handoff: Milestone 03, observability (stage 03.2B.5)

Written 2026-12-28 for the acceptance of checkpoint 03.2B.5D, and for whoever continues with voice afterwards. Read `AGENTS.md` first, then sections 6.6 to 6.9 of the [specification](../specifications/milestone-03-inference.md#66-checkpoint-032b5a--request-records), which hold the exact contracts. It continues the [handoff for text integration](milestone03-text-integration.md). **Milestone 03 is not complete.**

## Where things stand

| Checkpoint | Content | Status |
| --- | --- | --- |
| 03.2B.5A | One record for each request | Accepted after independent review and one correction |
| 03.2B.5B | Optional local file, JSON Lines | Accepted 2026-12-28 after independent review and corrections |
| 03.2B.5C | Optional export to LangSmith (EU); isolation of all tests | Accepted 2026-12-28 after a live demonstration, independent review and corrections |
| 03.2B.5D | Local Activity View | **Implemented 2026-12-28; page approved by Kenneth; reviewed independently and corrected; awaiting final acceptance** |

Kenneth accepted B and C with the corrections in `dc1911c`; see the [closure record](../specifications/milestone-03-inference.md#closure-record-for-032b5b-and-032b5c).

**Do not merge yet.** The whole stage is merged into `main` after Kenneth has accepted checkpoint D. Until then, `feature/observability` and its worktree stay active.

## How it fits together

```text
harness/engine.py            creates one record for each request, and hands it over once
  harness/records.py         the types; no field for text of a conversation
core/runtime.py              passes each record to the destinations, and owns them
  observability/log.py       always: lines in the log
  observability/jsonl.py     to_json() checks every value
                             JsonlWriter: bounded queue and one thread for each destination
                             BoundedFile: files that replace each other
  observability/langsmith.py a second destination for the same checked lines
observability/activity.py    reads the files back, for the Activity page
```

## Properties to keep

- **No text of conversations in a record.** This will also apply to transcripts of speech and to audio.
- One instrumentation. A new destination gets the checked lines of `to_json`, never the record itself.
- Usage from a stream that proved invalid is never counted as verified.
- What Nexus measured and what a service reported stay under different names.
- Observers never wait: they run in the event loop.
- A destination that fails, is missing or does not answer affects no request, and delays shutdown only for a limited time.
- Tests reach neither other computers nor the files, keys and settings of a real installation. `tests/conftest.py` ensures this.

## Privacy

| | |
| --- | --- |
| Never recorded or exported | Messages, answers, reasoning, prompts, keys |
| Recorded, and exported if enabled | Times, durations, token and history counts, outcomes, names of model and skill, identifiers |
| **Links requests of one conversation** | `conversation_id` in the file, `thread_id` in LangSmith. It is also in the addresses of the API, so a trace can be connected to a conversation on this computer. Pseudonymous, not anonymous; see [ADR 0006](../adr/0006-optional-export-to-langsmith.md#content-and-metadata) |
| Outside Git | `.env`, `config/nexus.toml` and everything in `data/`. A file configured for another directory is not covered |

## Validation

| Kind | Result |
| --- | --- |
| Automated, 2026-12-28 | Ruff and Pyright without findings; 1161 standard tests; 243 browser tests on Chromium, Firefox and WebKit, both with checkpoint D |
| Live, by Kenneth, 2026-12-28 | Ten requests with the log, and five with the file and LangSmith; see [Teachable Moment 07](../learning/Nexus-Teachable-Moment-07-Observability.md) |
| **Not run** | Physical devices; failures against the real LangSmith; Raspberry Pi and Linux |
| Source-code review | Independent review by ChatGPT, 2026-12-28, up to `0de1732`: sound architecture, three findings (two P2, one P3), all [corrected](../specifications/milestone-03-inference.md#independent-review-of-032b5b-and-032b5c). It was static; the reviewer ran no tests and contacted no external service |
| LangSmith after the corrections | Kenneth reported on 2026-12-28 that it works again with the local configuration. The demonstration with five requests was not repeated |
| Source-code review of checkpoint D | Independent review by ChatGPT, 2026-12-28, at `0bf8fc2`: satisfactory, with three findings about correctness, all [corrected](../specifications/milestone-03-inference.md#independent-review-of-032b5d). It was static; the reviewer ran no tests and contacted no external service. The corrections were not reviewed independently |

## Findings of the review

1. **Writer lifecycle (P2):** a thread could wait forever if the queue was full when Nexus stopped. It now ends after its destination returns.
2. **Isolation of the network (P2):** a proxy named by the environment could have carried traces past the isolation of the tests. The exporter now ignores the environment. **Keep `trust_env` off** when changing it.
3. **Bounds of the storage (P3):** a line larger than a whole file is now refused before any file is touched.

For checkpoint D:

1. **Token coverage:** input and output now each say how many calls they are based on.
2. **Damaged records:** the reader has the writer's bounds for numbers, and a log with only damaged records is not called empty.
3. **Timeline groups:** refused requests stay visible, but no longer keep a group open.

## Where to look in the code

Most important first:

1. `src/hic_svnt_nexus/observability/langsmith.py`: destination, key, what the SDK may add by itself, and how its errors are noticed.
2. `src/hic_svnt_nexus/observability/jsonl.py`: `to_json`, the queue and the thread, rotation, damaged lines.
3. `src/hic_svnt_nexus/core/runtime.py`: `_observe`, `stop`, `_create_exporter`.
4. `src/hic_svnt_nexus/harness/engine.py`: `open_run`, the correction for checkpoint A.
5. `src/hic_svnt_nexus/core/config.py`: `JsonlConfig`, `LangSmithConfig`, `resolve_api_key`.
6. `tests/conftest.py`: whether the isolation has gaps.
7. `pyproject.toml` and `uv.lock`: the optional dependency, with 14 packages.

Questions worth asking: can any text reach a destination? Can a destination delay a request, or the end of Nexus, without limit? Could a change of the SDK within `0.18.x` break an assumption?

## Known limitations

Sections [6.6](../specifications/milestone-03-inference.md#limitations), 6.7 and 6.8 list them. The most relevant:

- Records are lost if the queue is full, if a destination fails, or in a crash. Nothing is sent again later.
- Only one process may write to a file, which is not checked. Files are limited by size, not by age.
- The log does not check names delivered by a defective provider.
- Overlapping runs say nothing about simultaneous computation on the GPU.

## Checkpoint 03.2B.5D — Local Activity View

**Implemented on 2026-12-28, awaiting final acceptance.** Kenneth approved the visual design and functionality of the page on the same day. The contract, limitations and evidence are in [section 6.9](../specifications/milestone-03-inference.md#69-checkpoint-032b5d--local-activity-view). Analysis over longer periods, a database and cost projections stay deferred in [D9](../roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs).

| The design left open | Decided |
| --- | --- |
| File, or a list in memory? | The file. Storage stays off by default, and the page explains how to enable it |
| Storage off, files replaced, damaged lines? | Each is shown as such; damaged lines are counted |
| Who may see it? | Only this computer, even with `--lan` |
| Conversation identifiers? | Not needed, so not returned |

Where to look:

1. `src/hic_svnt_nexus/observability/activity.py`: limits, rotation, the single thread, totals and groups.
2. `src/hic_svnt_nexus/backend/routes/activity.py`: who may ask.
3. `frontend/js/activity/`: the page, its timeline, details and formats.

The scripts of the frontend moved into folders: `chat/`, `overview/`, `activity/` and `shared/`. Older handoffs name the previous paths.

## What comes after it

**Decided by Kenneth on 2026-12-28.** After checkpoint D, the next priority is **end-to-end voice interaction with the physical Donkey devices**, including speech recognition and speech synthesis. It is outside Milestone 03, and needs its own specification and approval. What exists today:

- Nexus connects to a Donkey over Wyoming, and measures and discards its audio. Devices do not reach the harness.
- No service for speech recognition or synthesis has been chosen. `AGENTS.md` asks for heavyweight inference to stay in external services.
- [Issue #3](https://github.com/kjpou1/hic_svnt_nexus/issues/3), about devices that report readiness too early, is open and may matter here.
- With inference enabled, Nexus accepts API clients and Ollama only on its own computer. Nexus itself opens the connection to a Donkey, so this alone should not prevent voice. That is a conclusion from the code, not a test.

**What Milestone 03 still requires,** postponed but not dropped:

| Requirement | Kept in |
| --- | --- |
| Checkpoint 03.2B.5D, before the stage is merged | This handoff |
| Enhanced context management, the rest of 03.3 | [D2](../roadmap/deferred-work.md#d2-advanced-context-management), with the observed losses and open questions |
| A small reproducible evaluation with documented results (03.6) | [D3](../roadmap/deferred-work.md#d3-evaluation-harness) |
| Checks with a physical device, and the browser tests again before acceptance | [Section 8](../specifications/milestone-03-inference.md#8-milestone-wide-acceptance-criteria) |
| Validation record and final handoff | [Section 10](../specifications/milestone-03-inference.md#10-decision-and-documentation-process) |

**Deferred without a date:** history over longer periods and costs ([D9](../roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs)); [issues #5, #6 and #7](../roadmap/deferred-work.md#follow-up-investigations) about concurrency and cancellation; evaluation of models and of intent classification beyond the small set ([D3](../roadmap/deferred-work.md#d3-evaluation-harness)).
