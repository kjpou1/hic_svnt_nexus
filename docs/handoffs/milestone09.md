# Handoff: Milestone 09, agent runtime and observability

Written 2027-01-02 for whoever continues, person or coding agent. Read `AGENTS.md` first, then the [architecture](../architecture.md). Tools and MCP are in the [handoff of Milestone 08](milestone08.md).

| | State on 2027-01-02 |
|---|---|
| **Scope** | **Frozen by Kenneth.** Nothing new is added |
| **Functionality** | R1 to R7 are accepted by Kenneth, **without R2b** |
| **Deferred** | R2b, R8, R9, and the comparison of local and cloud models: [section 6](#6-deferred-work) |
| **Full regression** | **Passed at `a5edd77`** on 2027-01-02: 4,518 tests, each exactly once. None failed and none was skipped. [Evidence](../learning/experiments/EXP-025/regression-2027-01-02-a5edd77.txt) |
| **Final implementation** | **`7557969`,** with three corrections after that regression. 871 affected backend tests passed. **The full regression was not repeated,** by decision of Kenneth |
| **Independent review** | Two findings, both confirmed and [corrected](../specifications/milestone-09-workspaces.md#corrections-after-the-independent-review), and a third defect found while checking them. **The final review of `93e556c..3d70ba9` passed on 2027-01-02,** as reported by Kenneth |
| **Closure** | **Closed on 2027-01-02,** after the final acceptance by Kenneth. Merged into `main` in `7d1baeb`. [Conditions](#7-closure) |
| **Milestone 03** | Stays open. D2 and D3 are mandatory for it |
| **Next** | Milestone 10, *Conversation & Context Management*. Named by Kenneth, neither defined nor begun |

## 1. Outcome

**Nexus shows what an agent run did, how long it took and what it used, and each stored history has exactly one owner.**

| | Delivered | Where it is described |
|---|---|---|
| **09.0** | The full regression as one command, in about 8 minutes instead of 20 | [EXP-025](../learning/experiments/EXP-025-Parallel-Regression.md) |
| **R1** | Workspaces: one owner for each storage, no storage without one, and a migration of older data. It solves [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14) | [Specification](../specifications/milestone-09-workspaces.md), [ADR 0017](../adr/0017-workspaces-and-ownership-of-stored-data.md) |
| **R2a** | Activity shows every model call and tool call, and the time of preparing tools. Copies of each view as text, JSON and image | [Specification](../specifications/milestone-09-calls-in-activity.md) |
| **R3** | A review of the records. No new tracing subsystem is needed | [Part 1](../specifications/milestone-09-usage-and-cost.md#part-1-what-nexus-records-r3) |
| **R4** | The tab *Usage & Cost*: tokens of a request and of the page, by purpose and model | [Part 2](../specifications/milestone-09-usage-and-cost.md#part-2-tokens-of-a-request-and-what-used-them-r4) |
| **R5** | The origin of each record. Calls by hand in the Lab appear in Activity, without content | [R5](../specifications/milestone-09-usage-and-cost.md#r5-the-origin-of-a-request) |
| **R6** | The cost of each model call, of a request and of the page: estimated, zero metered or not known | [R6](../specifications/milestone-09-usage-and-cost.md#r6-what-a-request-cost), [ADR 0018](../adr/0018-cost-of-model-calls.md) |
| **R7** | Configured credits for each call of an MCP tool, added up by server | [Part 3](../specifications/milestone-09-usage-and-cost.md#part-3-usage-of-external-tools-r7) |

**Less than first required, by decision of Kenneth:** R7 reads nothing from a service, and R3 became a review. **And by what exists today:** no cost is *measured*, because no service reports an amount, and evaluations have their origin but do not appear in Activity.

## 2. Properties to keep

- **The request records are the only source.** There is no second instrumentation, and every view and sum comes from them.
- **Nothing that was said is in a record, a sum or a copy of a view.** Only *Diagnostics* has content, if somebody has turned it on.
- **Unknown is never 0.** A sum that lacks something has a *≥*, and an old record says *not recorded*.
- **Cost and credits are stored with the call.** A later change of a price or a number changes no history.
- **Sums are never mixed:** not across currencies, not across MCP servers, and not credits with money.
- **Each model call is in exactly one group.** Cached input is a part of the input, and is never added to it.
- **A call that was never sent used nothing.** A tool call that may have run counts, also if it failed.
- **One process owns a workspace,** and the old data of a checkout, which has a lock of its own. Whoever does not own it stores and deletes nothing.
- **The Lab never imports the harness,** but for the contract of tools. A test holds it. R5 broke it, and R7 corrected it.
- **LangSmith is unchanged,** and gets no tool calls, costs, credits, origin or experiments.

| Code | |
|---|---|
| `core/workspace.py`, `core/storage.py` | Ownership and migration |
| `harness/records.py` | What is recorded about a run and its calls |
| `observability/jsonl.py`, `observability/costs.py` | What reaches the file, and the cost |
| `observability/activity.py` | Reading the records, filters and totals |
| `frontend/js/activity/` | The views, their sums for one request, and the copies |
| `core/mcp_administration.py` | Credits for each call, beside the permissions |

## 3. Running it

As in the [README](../../README.md). New in the configuration, and all optional:

| Setting | Without it |
|---|---|
| `[inference.profiles.NAME.cost]` | The cost is *not known* |
| `[servers.NAME.tools.credits_per_call]` in `mcp.toml` | A tool is *not configured*, which is not 0 |

**An older Nexus refuses files with these sections, and does not start,** or turns MCP off. So do not copy them to a checkout without this milestone. Details: [configuration](../configuration.md).

**The data of `main` was [migrated](../specifications/milestone-09-workspaces.md#the-migration-of-main) after the merge.** Another checkout with older data goes on using it there, with a warning at each start, until it is [migrated](../configuration.md#migrate-older-data) too.

## 4. Tests

| Check | Revision | Result |
|---|---|---|
| Full regression for 09.2c and 09.2d | `c068d9f`, `cbfdbf1` | Passed |
| Full regression for R1 and 09.2e | `d21fa9f` | 4,356 passed |
| Affected tests for R4 to R7 | Each checkpoint | Passed, see the specification |
| **Full regression,** before the corrections | `a5edd77` | **4,518 passed** in one run of 503 s: 3,267 Python, and 417 each in Chromium, WebKit and Firefox. [Evidence](../learning/experiments/EXP-025/regression-2027-01-02-a5edd77.txt) |
| **Affected backend tests, after the [corrections](../specifications/milestone-09-workspaces.md#corrections-after-the-independent-review)** | `7557969` | **871 passed** in 29 files, none failed or skipped. No browser |
| Ruff, format, Pyright, also for the page tests | Both | No findings |

**Not repeated after the corrections:** the other Python tests, and the three browsers. Besides tests and documents, only `core/workspace.py` has changed since `a5edd77`.

**The regression does not show:** Linux, the evaluations with the real model, and the cause of the earlier [failure in WebKit](../specifications/milestone-09-calls-in-activity.md#validation-of-092b). That test passed again.

**By hand, by Kenneth:** each of R1 to R7, with the browser, the Donkey and the Lab. For R7, the totals of the page agreed exactly with the requests. The PNG in the clipboard of the [real Safari](../specifications/milestone-09-calls-in-activity.md#the-real-safari) too.

**Not run:** the [evaluations](../../evals/README.md) with the real model. This milestone changed no prompt, no routing and no model. Tests use invented records, and no paid service was called by them.

## 5. For the review

**Reviewed:** `d0bbc32..93e556c`, and then the corrections in `93e556c..3d70ba9`. Both on 2027-01-02. This section stays for later changes.

**Where a mistake would matter most:**

| Subject | Why | Where |
|---|---|---|
| **Ownership and migration of data** | It can delete private data, or keep it for too long | `core/workspace.py`, `core/storage.py`, and the [known limits](../specifications/milestone-09-workspaces.md#known-limits) |
| **The whitelist of the records** | It keeps text of a person or a model out of the file | `to_json` in `observability/jsonl.py` |
| **The same sums in two languages** | The backend adds up the page, and the browser a single request. They have to agree | `_usage`, `_add_costs`, `_add_credits` in `activity.py`, and `usage.js`, `costs.js`, `credits.js` |
| **Credits beside permissions** | Both are in one section of `mcp.toml`. Saving one must not change the other | `set_credits`, `permit` and `_edit` in `mcp_administration.py` |
| **What a failed call used** | Known to be missing, and must not look like 0 | [Gap 3](../specifications/milestone-09-usage-and-cost.md#gaps) |

**Known limitations, accepted by Kenneth:**

- **Linux** is not validated, and **one failure in WebKit is unexplained:** [D38](../roadmap/deferred-work.md#d38-open-validation-of-milestone-09).
- **The usage of a failed or cancelled model call is lost.** Harmless for a local model, and a blocker for paid ones.
- **An estimated cost is no bill,** and **credits are one fixed number for each tool.** An advanced search of Tavily uses 2, and would be recorded with 1.
- **If Nexus dies during a request, its record is missing,** and the totals do not say so.
- **Attempts at a busy model** are not recorded: [D34](../roadmap/deferred-work.md#d34-recording-the-attempts-at-a-busy-model).
- **The content of tools and of later model calls** is not in *Diagnostics*: [D35](../roadmap/deferred-work.md#d35-complete-diagnostic-content).
- **The findings of the closure of Milestone 08** about routing, sources and language [are unchanged](../roadmap/deferred-work.md#what-the-closure-of-milestone-08-found).

## 6. Deferred work

**Decided by Kenneth on 2027-01-02.** The entries keep the original requirements, criteria, findings and dependencies.

| Topic | Goes to |
|---|---|
| **R2b,** complete diagnostic content | [D35](../roadmap/deferred-work.md#d35-complete-diagnostic-content) |
| **R8,** evaluation of agent runs | [D30](../roadmap/deferred-work.md#d30-evaluation-of-tools-and-search). Its part about context is considered when Milestone 10 is defined |
| **R9,** the rest of the loop | [D36](../roadmap/deferred-work.md#d36-the-rest-of-the-agentic-loop) |
| **Comparison of local and cloud models** | [D37](../roadmap/deferred-work.md#d37-comparison-of-local-and-cloud-models) |
| Usage as reported by a service | The [investigation of R7](../specifications/milestone-09-usage-and-cost.md#investigation-the-foundation-for-later) |
| Trends and long periods | [D9](../roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs) |

## 7. Closure

| Condition | State |
|---|---|
| Scope frozen, every requirement accounted for | **Done** on 2027-01-02, by Kenneth |
| R1 to R7 accepted, without R2b | **Done** |
| Documentation and handoff | **Done** |
| Full regression, once | **Done** at `a5edd77`, 2027-01-02 |
| Corrections after the review | **Done** at `7557969`. Validated with the affected backend tests and the static checks. Kenneth decided against another full regression |
| Independent review | **Passed** on 2027-01-02, with all three corrections |
| Final acceptance by Kenneth | **Given** on 2027-01-02 |
| Merge into `main` | **Done** on 2027-01-02, in `7d1baeb` |
| Migration of the data of `main` | **Done** on 2027-01-02, [verified](../specifications/milestone-09-workspaces.md#the-migration-of-main) before the originals were deleted |
| Closing [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14) | **Done** on 2027-01-02 |

**The deferred work and the known limitations stay open.** The closure changes none of them.
