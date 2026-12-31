# Handoff: Milestone 07, execution architecture and reusable entry points

Written 2026-12-31 for whoever continues, person or coding agent. Read `AGENTS.md` first, then the [architecture](../architecture.md). The voice path and its operation are still described in the [handoff of Milestone 04](milestone04.md), translation and prompts in that of [Milestone 06](milestone06.md).

| | State on 2026-12-31 |
|---|---|
| **Functionality** | Complete, and **accepted by Kenneth** |
| **Final regression** | **Passed** at `fd6b0a6`. **The corrections after it have only had the affected tests;** see [section 4](#4-tests-and-review) |
| **Independent review** | **Complete, by Kenneth. The architecture is accepted.** Three findings are corrected, and the corrections are **accepted** |
| **Live validation** | **Pending on `main`, by Kenneth:** one request each from the browser and the Donkey. Not performed yet |
| **Closure** | **Closed on 2026-12-31:** accepted by Kenneth, and merged into `main` as `0ee7dba`. Issue #10 is closed with it |
| **Milestone 03** | Stays open. D2 and D3 are mandatory for it |
| **Next** | [Milestone 08](../roadmap.md#milestone-08). A proposed scope only: no specification, and not begun |

## 1. Outcome

**Nexus had a reusable execution architecture already, and nobody could see it.** The milestone made it visible, and added code only where a gap was found.

| Delivered | Where it is described |
|---|---|
| A map of the architecture, in which each box leads to its source | [architecture.md](../architecture.md), [execution](../components/execution.md) |
| `async with NexusRuntime(...)`: started completely or not at all | [ADR 0014](../adr/0014-execution-entry-points-and-runtime-lifecycle.md) |
| Evaluations that record what they changed, without private values | [Guide](../../evals/README.md#the-configuration-in-a-result) |
| From a request to its voice turn, and times that were stored but not passed on | [Specification, C3](../specifications/milestone-07-execution-architecture.md#c3-data-for-the-page-g6-g7-g8) |
| *Execution*: a flowchart of what happened | [Specification, C4](../specifications/milestone-07-execution-architecture.md#c4-three-views-of-a-request) |
| *Performance*: where the time went | [Specification, C5](../specifications/milestone-07-execution-architecture.md#c5-performance) |
| From the merged branch: *Find run*, a custom range of time, copies of one request, and settings that are easier to set | [Specification, integration](../specifications/milestone-07-execution-architecture.md#integration-with-featuresettings-and-activity-controls) |

## 2. Properties to keep

- **There is no pipeline abstraction, by decision.** The contract for every caller is `RunRequest`, `AgentEngine.open_run()` and `RunEvent`.
- **A program uses a folder of its own.** Otherwise it deletes diagnostics of a Nexus that uses the same folder ([issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14)).
- **A change of settings by the evaluation needs a reason in the code,** and a new setting is private until somebody permits it.
- **The views draw only what is recorded.** What is not known is called that, and never becomes zero or a guess.
- **The harness and the voice pipeline can end differently.** A view has to say who decided what.
- **Nested times are never added.** If times do not fit together, the page says so, and changes no number.
- **Opening a request or a view asks for nothing that was said.** That needs a click on *Inspect*, or a copy that says so.
- **`run` and `run_prefix` of `GET /api/voice/turns` are different:** a complete identifier for one turn alone, and a filter that takes a beginning. `run` of `GET /api/activity` takes a beginning.

| Code | |
|---|---|
| `core/runtime.py` | Start and stop |
| `scripts/evaluation_settings.py` | What a result may say about settings |
| `frontend/js/activity/trace.js`, `execution.js` | What happened: derived, and drawn |
| `frontend/js/activity/timing.js`, `performance.js` | Where the time went: calculated, and drawn |
| `frontend/js/activity/turn-lookup.js`, `run-search.js` | The voice turn of a request, and *Find run* |

## 3. Running it

As in [Milestone 06](milestone06.md#3-running-it). After an update, restart Nexus and reload the page: *Client*, *Find run* and the range of time need the new backend. **The stages of a voice request are shown only if *Store voice turns* was on** when it was made, and until the turn expires.

## 4. Tests and review

| Check, at `fd6b0a6` if nothing else is said | Result |
|---|---|
| Full Python suite | **2598 passed,** none failed or skipped |
| Browser tests in Chromium, Firefox and WebKit | **837 passed,** none failed or skipped |
| **Affected browser tests after the independent review** | **480 passed** |
| Ruff, format, Pyright, after the independent review | No findings, also for the browser tests |
| Links, source references and diagrams of the documents | None wrong. Checked by scripts that are not in the repository |

**The independent review by Kenneth** covered `8fcd62f` to `461b3ba`. It accepted the architecture and had three findings: a distribution of more than 100%, programs that were taken for voice terminals, and the wrong state of an interrupted turn. Before it, reviews by Claude had five findings, of which four were defects of *Execution*. All seven defects are corrected, with tests that failed before. One suspicion about Firefox was not reproduced, and nothing was changed for it. The [record](../specifications/milestone-07-code-review.md) has all of them.

**The merge:** `0ee7dba` has exactly the content of the approved branch at `e957cb1`. No test was run again on it. After it, only documents were changed.

## 5. Known limitations

- **All tests of the new views use invented records.** No request of a real Donkey was checked by them.
- **Voice stages depend on stored voice turns,** which are off by default and expire. Expired and cleared look the same ([D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records) stays deferred).
- **On the axis of a voice turn, the start of a request is approximate.** The start of each router is calculated. A routing call that was interrupted has no position.
- **Whether an older request was spoken cannot be known.** Records from before the source of a language was stored do not say so. A turn that is found is shown, and a missing one is not mentioned.
- **A bar of the waterfall can reach beyond the end of the axis,** if a part is up to 50 ms longer than the whole.
- **Nobody knows when an answer was seen or heard.** Only its delivery is measured, and for voice the acknowledgement of the device.
- **Reported times of Ollama have no start,** so they are not on the axis.
- **The second evaluation has one regression** against the first: an answer that reached the limit of tokens. Its cause is not established, and there is no approved baseline ([results](../../evals/benchmarks/translation/README.md)).
- **What that result discloses about the configuration was accepted by Kenneth** on 2026-12-31. It has values such as limits and languages, and says *withheld* for addresses, devices, paths and voices.
- **A second runtime in the same folder deletes older diagnostics:** issue #14, not changed.
- **Nothing notices by itself if a reference in the documents gets out of date.**
- The limitations of [Milestone 06](milestone06.md#5-known-limitations) still apply.

## 6. Deferred work

The [register](../roadmap/deferred-work.md) is the authority.

| Topic | Entry |
|---|---|
| Voice turns in the standard records | [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records) |
| Trends over many requests, and history | [D9](../roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs) |
| Scoring of conversation answers and a first baseline, issue #11 | [D27](../roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation) |
| Judging the translations, and Teachable Moment 13 | [D28](../roadmap/deferred-work.md#d28-judging-the-quality-of-translations) |
| Language of a request and of its answer, issue #13 | [D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language) |
| Physical trials with the Donkey | [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) |
| Who owns stored data, issue #14 | [Milestone 08](../roadmap.md#workspace-isolation-and-sandboxing) |
| Tools and the agentic loop | [D22](../roadmap/deferred-work.md#d22-agentic-tool-execution), [Milestone 08](../roadmap.md#proposed-scope) |
| Suspicion about filters in Firefox | [T3](../roadmap/deferred-work.md#test-maintenance) |

## 7. Closure

| Condition | State |
|---|---|
| Checkpoints 07.1a to 07.6, and the merged branch | Accepted by Kenneth |
| Final regression | Full at `fd6b0a6`: passed. After the last corrections, only the 480 affected browser tests: passed |
| Independent code review | Complete, and its corrections are accepted by Kenneth |
| Documentation | Done |
| Live validation: one request each from the browser and the Donkey | **Pending on `main`, by Kenneth.** Not a condition for the merge, by decision |
| Final approval, merge into `main`, issue #10 | Done, `0ee7dba` |
