# Roadmap

The order of milestones, as set by Kenneth. Requirements are in the specifications, and postponed work is in the [register](roadmap/deferred-work.md). **An entry here authorizes nothing.**

| Milestone | State |
|---|---|
| 01 — Devices | Closed. [Handoff](handoffs/milestone01.md) |
| 02 — Agent harness | Accepted. [Handoff](handoffs/milestone02.md) |
| 03 — Inference | **Open.** [D2](roadmap/deferred-work.md#d2-advanced-context-management) and a part of [D3](roadmap/deferred-work.md#d3-evaluation-harness) are mandatory for it, and not scheduled. [Specification](specifications/milestone-03-inference.md) |
| 04 — Voice | Closed on 2026-12-29. [Handoff](handoffs/milestone04.md) |
| 05 — Multilingual conversation | Closed on 2026-12-30. [Handoff](handoffs/milestone05.md) |
| **06 — Prompt Architecture and Model-Assisted Skills** | **Closed on 2026-12-31.** [Handoff](handoffs/milestone06.md) |
| **07 — Execution Architecture and Reusable Entry Points** | **Closed on 2026-12-31.** The live validation is pending on `main`. [Handoff](handoffs/milestone07.md), [specification](specifications/milestone-07-execution-architecture.md) |
| **08 — Agentic Execution and MCP** | **Closed on 2027-01-01,** with accepted limitations. The trials with the Donkey and the live chat are [open](roadmap/deferred-work.md#d18-remaining-physical-validation). [Handoff](handoffs/milestone08.md), [state of every step](specifications/milestone-08-agentic-execution.md#state-at-the-closure) |
| **09 — Agent Runtime & Observability** | **Closed on 2027-01-02,** with R1 to R7 and without R2b. The [full regression](handoffs/milestone09.md#4-tests) passed at `a5edd77`. The findings of the independent review are [corrected](specifications/milestone-09-workspaces.md#corrections-after-the-independent-review) at `7557969`, and validated with the affected tests. The final review passed, and Kenneth accepted the milestone. Linux and a failure in WebKit [stay open](roadmap/deferred-work.md#d38-open-validation-of-milestone-09). [Handoff](handoffs/milestone09.md), [what was deferred](#deferred-with-the-frozen-scope) |
| **10 — Conversation & Context Management** | **Named by Kenneth on 2027-01-02. Neither defined nor begun.** It will consider [D2](roadmap/deferred-work.md#d2-advanced-context-management), and what [D30](roadmap/deferred-work.md#d30-evaluation-of-tools-and-search) requires about context |

## Milestone 07

It addresses [issue #10](https://github.com/kjpou1/hic_svnt_nexus/issues/10), in the register as [D29](roadmap/deferred-work.md#d29-execution-pipelines-and-entry-points).

**Objective:** explicit, documented and reusable execution paths, for chat, Donkey, programs and evaluations.

**Decided by Kenneth on 2026-12-31:** no formal pipeline abstraction, because a reusable execution architecture [exists already](architecture.md#2-execution-entry-points).

**Delivered:** the navigable [architecture](architecture.md), one way to start and stop the runtime, evaluations that record their configuration, and the views *Execution* and *Performance* of a request. What stays open is in the [handoff](handoffs/milestone07.md#5-known-limitations).

## Milestone 08

Tools of MCP servers, and the bounded agentic loop: [D22](roadmap/deferred-work.md#d22-agentic-tool-execution).

**Frozen by Kenneth on 2027-01-01,** because it has grown far beyond its first scope. What is built, what is not, and the evidence for both are in the [state at the closure](specifications/milestone-08-agentic-execution.md#state-at-the-closure).

### Proposed scope

**Proposed by Kenneth on 2026-12-31, with MCP first.** What became of each subject:

| | Subject | Result |
|---|---|---|
| 1 | [Workspace isolation and sandboxing](#workspace-isolation-and-sandboxing) | **Not begun.** Ownership of data is [R1](#requirements-transferred-from-milestone-08), sandboxing is [D31](roadmap/deferred-work.md#d31-execution-sandboxing) |
| 2 | Native tool contract and registry | **Contract: built.** No registry and no native tool: [R9](#requirements-transferred-from-milestone-08) |
| 3 | Bounded agentic loop | **Built and accepted** as a first version, for the chat. The voice has web search only |
| 4 | MCP client | **Built and accepted** |
| 5 | Web search, as the first external tool | **In use,** with Tavily, which is **not an approved choice** of a service: [D32](roadmap/deferred-work.md#d32-open-questions-about-mcp-and-search) |
| 6 | Evaluation and observability of tool execution | **Mostly moved:** R2 to R8. The records are built |

**To study:** chapter 15 of our book, *MCP — The Universal Tool Protocol*; see the [study record](learning/agent-harness-engineering.md#what-to-study-next).

### Workspace isolation and sandboxing

**Added to the planned scope by Kenneth on 2026-12-31. No solution is approved, and nothing of it was built in Milestone 07 or 08.** Since 2027-01-01, *runtime and data isolation* is proposed for [Milestone 09](#milestone-09), and *enforced sandboxing* is [not part of it](roadmap/deferred-work.md#d31-execution-sandboxing).

**Order:** these boundaries are investigated **before** any tool gets access to files or executes commands.

**Why now:** [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14) shows the problem without any tool. A second runtime, started in the folder of an existing Nexus, deletes stored diagnostics by its own limits. It was reproduced with invented files, and no real data was lost. Nothing says which runtime owns that storage. A tool that writes files or runs commands would make the same gap much larger.

**Three different things,** which must not be mixed:

| | Question | Protects against | Does not protect against |
|---|---|---|---|
| **Workspace organization** | Where do the files of a task belong? | Disorder, and files that nobody can assign | Anything. It is a convention |
| **Runtime and data isolation** | Which runtime owns which storage, and who may clean it up? | **Accidents** between runtimes, runs and users. Issue #14 is one | Code that ignores the rule on purpose |
| **Enforced security sandboxing** | What can code do, even if it tries? | Harmful or wrong commands, within the limits that are enforced from outside | What was handed into the sandbox, such as a folder that it may write to |

**To investigate:**

- Who owns the configuration, `.env`, `data/` and the working files of an agent? Today all are found relative to the folder in which Nexus was started.
- Is a workspace made for each runtime, conversation or run? How long does it live, and who deletes it?
- May two runtimes share storage at all, and how does one notice the other?
- Must an agent be kept away from the private data of Nexus itself?
- Which limits have to be enforced by the operating system or a container: files, network, processes, memory, time? What works on the Mac and on a Raspberry Pi?
- Who approves an action, also by voice?

`docker/sandbox/` exists, and is empty. **A container alone is not assumed to be enough** ([AGENTS.md](../AGENTS.md)). What our course says is in the [study record](learning/agent-harness-engineering.md#14-workspaces-and-isolation).

### Number

**Renumbered by Kenneth on 2026-12-31.** This (Milestone 08) was Milestone 07 before. Documents were changed to the new number. Commit messages, the pull request and issues of that time may still have the old one.

## Milestone 09

**Agent Runtime & Observability. Closed on 2027-01-02,** after Kenneth had frozen the scope on the same day. It began with a preliminary one on 2027-01-01, and each checkpoint was authorized by itself, see [below](#checkpoints-of-milestone-09). **No further feature is developed in it.**

### Deferred with the frozen scope

| | Goes to |
|---|---|
| **R2b,** complete diagnostic content | [D35](roadmap/deferred-work.md#d35-complete-diagnostic-content) |
| **R8,** evaluation of agent runs | [D30](roadmap/deferred-work.md#d30-evaluation-of-tools-and-search), with [D27](roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation). Its part about context is considered when Milestone 10 is defined |
| **R9,** the rest of the loop | [D36](roadmap/deferred-work.md#d36-the-rest-of-the-agentic-loop) |
| **Comparison of local and cloud models** | [D37](roadmap/deferred-work.md#d37-comparison-of-local-and-cloud-models) |
| **Linux, and the failure in WebKit** | [D38](roadmap/deferred-work.md#d38-open-validation-of-milestone-09) |

**Goal:** see, measure and compare what an agent run did, and know which runtime owns what it stored.

**Two limits:**

- **It extends what exists, and builds no second system.** The [request records](specifications/milestone-03-inference.md#66-checkpoint-032b5a--request-records) stay the only source ([D9](roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs)). The views are those of [Milestone 07](specifications/milestone-07-execution-architecture.md#c4-three-views-of-a-request): *Diagnostics*, *Execution* and *Performance*.
- **The architecture of Milestone 07 stays:** `RunRequest`, `AgentEngine.open_run()` and `RunEvent` for every caller, no pipeline abstraction, and [its rules for the views](handoffs/milestone07.md#2-properties-to-keep), such as: nested times are never added, and what is not known is called that.

### Checkpoints of Milestone 09

| Checkpoint | State |
|---|---|
| **09.0 — Regression performance** | **Accepted and closed by Kenneth on 2027-01-01** |
| **09.1 — Audit for R2** | **Accepted in principle on 2027-01-01.** Read-only. It divides R2 into R2a and R2b |
| **R2a — Visibility of several calls** | **09.2a, the API and the totals: accepted by Kenneth on 2027-01-01.** **09.2b, *Diagnostics* and the copies, and 09.2c, *Execution* and *Performance*: accepted and closed on the same day.** The full regression passed. Unresolved: the [unexplained failure in WebKit](specifications/milestone-09-calls-in-activity.md#validation-of-092c). **09.2d, the time of [tool preparation](specifications/milestone-09-calls-in-activity.md#tool-preparation): accepted and closed on 2027-01-02, after a validation with the Donkey.** Metadata of the execution only |
| **09.2e — Execution and Performance Export** | **Accepted by Kenneth on 2027-01-02,** after a [manual validation](specifications/milestone-09-calls-in-activity.md#validation-of-092e). The full regression passed, together with R1. The image in the clipboard of the [real Safari](specifications/milestone-09-calls-in-activity.md#the-real-safari) was checked by hand. [Requirements](#requirements-of-092e) |
| **R1 — Ownership of runtime and data** | **Accepted and closed by Kenneth on 2027-01-02:** [workspaces](specifications/milestone-09-workspaces.md), one owner at a time, no storage without one, and the data in the workspace. R1.4 is [issue #14](specifications/milestone-09-workspaces.md#issue-14-r14) and isolated tests. The data of the development worktree was [migrated on 2027-01-02](specifications/milestone-09-workspaces.md#acceptance-of-r13), and that of `main` [after the merge](specifications/milestone-09-workspaces.md#the-migration-of-main). The functional validation was completed on 2027-01-02. **The [full regression](specifications/milestone-09-workspaces.md#full-regression-r15) passed on the same day, with `d21fa9f`.** [What stays open](specifications/milestone-09-workspaces.md#what-stays-open-after-r1) |
| **R2b — Complete diagnostic content** | **Deferred on 2027-01-02:** [D35](roadmap/deferred-work.md#d35-complete-diagnostic-content). This content is sensitive |

**Result of 09.0.** The full regression is one command, and runs Python, Chromium, WebKit and Firefox at the same time. It is run before each push:

    uv run --frozen --group browser python scripts/regression.py

| | Before | Now |
|---|---:|---:|
| Duration | about 20 minutes, one after the other | **385 s** |
| Tests | 3,942 | 3,962, with 20 for the runner |
| Result of the final run | all passed | **all ran exactly once and passed, nothing skipped** |
| Firefox | only before a merge to `main` | before each push |

- **Separate correction:** `test_disabling_works_during_a_contact` could not notice the defect that it is about. Now it does.
- **Evidence:** [EXP-025](learning/experiments/EXP-025-Parallel-Regression.md).

**Accepted limitations of 09.0:**

- Only the most exposed tests with a fixed wait were checked with deliberate defects. On a deliberately overloaded machine, 1 of 100 Python results missed its defect. Next to the three browsers, none did.
- Measured on one machine only.
- Two voice tests can hang after they have failed. The runner ends such a job, and a plain `pytest` does not.
- A runner that is ended with SIGKILL cannot end its jobs.

**Result of 09.1:** the records have every model call and tool call. They are lost when Activity reads the records, so that the totals and all three views show only the last model call. The engine and the loop need no change for that.

**Result of 09.2a:**

- **`GET /api/activity` returns every recorded call:** `earlier_model_calls`, `model_call` and `tool_calls`, with their identifiers, times, outcomes and reasons. **An empty list means that there were none. Null means that the record is too old to say.**
- **The totals have all model calls of a conversation,** and still those of skills. Calls of routers stay in no total. `model_calls` beside the `calls` of each total says whether usage is missing.
- **The filter for a model** also finds a run whose last call was refused before it named one.
- **Nothing new is stored,** and the format of the records is unchanged.

**Result of 09.2b:** *Diagnostics* shows every call in its order and why content is missing, a voice turn has its details and its flowchart in two tabs, the table and the CSV copy have the tokens of all calls, and nothing more is stored. [Details](specifications/milestone-09-calls-in-activity.md). Its own [browser run was incomplete](specifications/milestone-09-calls-in-activity.md#validation-of-092b), with one failure in WebKit that is still not explained. The full regression of 09.2c ran to the end.

**Result of 09.2c:** *Execution* and *Performance* show every model and tool call. [Details and limits](specifications/milestone-09-calls-in-activity.md#execution). The attempts at a busy model are [not recorded](roadmap/deferred-work.md#d34-recording-the-attempts-at-a-busy-model).

### Requirements of 09.2e

**Execution and Performance Export.** Required by Kenneth on 2027-01-02. **Built and accepted on the same day,** after the functional validation of [R1](#checkpoints-of-milestone-09): [what it does](specifications/milestone-09-calls-in-activity.md#copies-of-execution-and-performance).

| Requirement | |
|---|---|
| **Formats** | Copy *Execution* and *Performance* as text, as JSON and as an image |
| **Complete** | The whole diagram or visualization, and not only the part that is visible on the page |
| **Where** | Requests and voice turns |
| **Privacy, themes and conventions** | Preserve privacy, the themes, and the existing conventions for [requests](specifications/milestone-09-calls-in-activity.md#copies) and [voice turns](specifications/voice-diagnostics.md#copying-turns) |
| **Fallback** | The image can be downloaded if it cannot be copied |

**What existed before,** for the design:

- Both views show metadata and nothing that was said. Other copies say on their button whether they contain it.
- Copies go to the clipboard only, and Nexus writes no file. **The download would be the first exception,** and a file does not expire either.

### Direction for the rest of Milestone 09

**Decided by Kenneth on 2027-01-02: the native observability of Nexus comes first.**

| Subject | Decision |
|---|---|
| **LangSmith** | The existing integration is preserved and not expanded |
| **OpenTelemetry** | An investigation for learning. No requirement to implement it |
| **R3** | Stays, as a focused review of execution records, correlation, instrumentation and gaps in tracing |
| **A new tracing subsystem** | Not unless a demonstrated limitation requires it |

**R4 to R7 get a fourth tab in Activity:** *Diagnostics*, *Execution*, *Performance*, ***Usage & Cost***. In steps:

1. Existing token usage, and which model or tool it belongs to
2. Prices of models, costs of external tools, sums for a whole run, and how each value is known. Their order is not decided

It reuses the native records of an execution, and the [copies as text, JSON and image](specifications/milestone-09-calls-in-activity.md#copies-of-execution-and-performance) of 09.2e.

**Both are built and accepted,** as [R4 to R7](specifications/milestone-09-usage-and-cost.md).

### Requirements transferred from Milestone 08

**The transfer was approved by Kenneth on 2027-01-01.**

**R1 to R9 are names and no order.** *State* was read in the code at `9f42f76`.

| | Requirement | From | State today |
|---|---|---|---|
| **R1** | **Ownership of runtime and data.** The three criteria of [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14), none relaxed. [Two options are recommended](specifications/milestone-08-agentic-execution.md#what-issue-14-means-for-phase-1) | 08.6, A6, gap G19 | **Closed on 2027-01-02:** [result, and what stays open](specifications/milestone-09-workspaces.md#what-stays-open-after-r1). Older data stays in a checkout until it is [migrated](configuration.md#migrate-older-data). **Found since the issue was written:** it needs no second Nexus at the same time. Smaller limits are enough, also of one that is started later, or of the same one after an edit lost its limits. [Evidence, and what to avoid until then](handoffs/milestone08.md#issue-14-lost-diagnostics). **This condition for storing content of tools is met** |
| **R2** | **Activity shows every model call and tool call of a run,** in *Diagnostics*, *Execution*, *Performance*, the totals and the copies | 08.8 (b), B9, gap G8 | **The records have them:** [`earlier_model_calls` and `tool_calls`](../src/hic_svnt_nexus/harness/records.py#L191). [`_summary`](../src/hic_svnt_nexus/observability/activity.py#L657) counts them all since 09.2a. *Diagnostics* and the copies have each since 09.2b. *Execution* and *Performance* show each since 09.2c |
| **R3** | **Focused review of what Nexus records about an execution:** the records, how they are correlated, the instrumentation, and gaps in tracing. [Changed by Kenneth on 2027-01-02](#direction-for-the-rest-of-milestone-09). Before, it asked whether LangSmith should get several calls | 08.8 (b), [D4](specifications/milestone-08-agentic-execution.md#d4-records-activity-and-evaluation) | **Accepted and closed on 2027-01-02:** [review](specifications/milestone-09-usage-and-cost.md#part-1-what-nexus-records-r3). No new tracing subsystem is needed. LangSmith gets no tool calls, [on purpose](../src/hic_svnt_nexus/observability/langsmith.py#L23), and that stays so |
| **R4** | **Usage and cost of each model call,** and how the cost is known: measured, estimated, zero metered or unknown. Needs an ADR | 08.8a, [extension 1](specifications/milestone-08-agentic-execution.md#extension-1-resource-usage-and-costs) | **Tokens: [specified](specifications/milestone-09-usage-and-cost.md#part-2-tokens-of-a-request-and-what-used-them-r4), R4.1 accepted on 2027-01-02. R4.2 accepted on the same day.** The cost came with R6, in [ADR 0018](adr/0018-cost-of-model-calls.md) |
| **R5** | **The origin of each record:** production, experiment or evaluation. Calls in the Lab appear in Activity, without content | Extension 1 | **Accepted on 2027-01-02:** [what it does](specifications/milestone-09-usage-and-cost.md#r5-the-origin-of-a-request) |
| **R6** | **Cost and latency of a whole run,** with sums that name what is unknown | 08.10a | **Accepted on 2027-01-02:** [what it does](specifications/milestone-09-usage-and-cost.md#r6-what-a-request-cost) |
| **R7** | **Configured credits for each call of an external tool,** recorded with the call, and added up by server in *Usage & Cost* and in the totals of the page. [Scope reduced by Kenneth on 2027-01-02](specifications/milestone-09-usage-and-cost.md#part-3-usage-of-external-tools-r7). Before, it was usage and cost as reported by the service. Limits beyond a single run, such as for a day, are not part of it | Extension 1, B12 | **[Accepted on 2027-01-02](specifications/milestone-09-usage-and-cost.md#validation-of-r7).** Without an entry, a tool is *not configured*, and not 0. No adapters, no reading of answers, no prices. The [investigation](specifications/milestone-09-usage-and-cost.md#investigation-the-foundation-for-later) is kept for later: Tavily does not report the credits of a search over MCP |
| **R8, [deferred](roadmap/deferred-work.md#d30-evaluation-of-tools-and-search)** | **Evaluation of agent runs in Nexus,** with a threshold that is set before, and replay of stored results | 08.10, B13, [D30](roadmap/deferred-work.md#d30-evaluation-of-tools-and-search), [extension 2](specifications/milestone-08-agentic-execution.md#extension-2-fixtures-from-the-experiment-lab) | Experiments, and [one run for the closure](../evals/benchmarks/routing/README.md). 13 searches can be replayed by hand. **The criterion for routing was not met at the closure.** The [accepted limitations and regressions](roadmap/deferred-work.md#what-the-closure-of-milestone-08-found) belong here, and [searches that were not made by voice](roadmap/deferred-work.md#searches-that-were-not-made-by-voice), and a [conversation about tennis](roadmap/deferred-work.md#a-conversation-about-tennis) |
| **R9, [deferred](roadmap/deferred-work.md#d36-the-rest-of-the-agentic-loop)** | **The rest of the loop. Conditional: each part only after a real need was shown,** by decision of Kenneth: a registry with native tools, effects of a tool, sources as a field of their own, more than one tool after a result | 08.9, B4, B7, B10 | The loop is complete without them. The limit after the first result is a [rule of security](specifications/milestone-08-agentic-execution.md#security-in-phase-2), and no gap |

**Execution with several calls in `AgentEngine` is not in this table, because it is built and accepted, and will not be rebuilt.** What is missing is seeing it.

### New in Milestone 09

| Subject | What it depends on |
|---|---|
| **Comparison of local and cloud models,** [deferred](roadmap/deferred-work.md#d37-comparison-of-local-and-cloud-models): by quality, latency and cost | R4 and R8. An adapter for a paid service ([D6](roadmap/deferred-work.md#d6-additional-adapters)), with the [blockers for paid inference](roadmap/deferred-work.md#blockers-that-are-not-deferred), among them the usage of failed calls. **Each paid call needs an authorization,** and private text must not leave unnoticed |

### Not automatically part of it

[Execution sandboxing](roadmap/deferred-work.md#d31-execution-sandboxing), [open questions about MCP and search](roadmap/deferred-work.md#d32-open-questions-about-mcp-and-search), trends and history over long periods ([D9](roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs)), and what Milestone 03 still demands (D2, D3).

### Order

**R2 is the first functional priority,** by decision of Kenneth on 2027-01-01: Activity shows wrong totals today, and everything else builds on it. Then R4 to R7, in the [fourth tab](#direction-for-the-rest-of-milestone-09), after the requirements for the accounting are agreed. **Order confirmed by Kenneth on 2027-01-02: R4.2, R5, R6, R7.** All four are done. **Still valid for the deferred work:** R8 before a change of model or prompts, and before the comparison.

## Not assigned to a milestone

[Issue #11](https://github.com/kjpou1/hic_svnt_nexus/issues/11), end-to-end evaluation and a first approved baseline ([D27](roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation)), and all other entries of the register.
