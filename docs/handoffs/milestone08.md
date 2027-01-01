# Handoff: Milestone 08, agentic execution and MCP

Written 2027-01-01 for whoever continues, person or coding agent. Read `AGENTS.md` first, then the [architecture](../architecture.md). How requests enter Nexus is in the [handoff of Milestone 07](milestone07.md), the voice path in that of [Milestone 04](milestone04.md).

| | State on 2027-01-01 |
|---|---|
| **Scope** | **Frozen by Kenneth.** Nothing new is added |
| **Functionality** | Accepted by Kenneth in parts: [every step](../specifications/milestone-08-agentic-execution.md#every-step). **Not all planned steps are built** |
| **Final regression** | **Passed at `2280440`:** 3,012 Python tests, and 930 browser tests in three browsers |
| **Independent review** | **Complete.** Architecture accepted in principle at `6a4b1bd`. Corrections accepted at `2280440`, [without new blocking findings](../specifications/milestone-08-code-review.md#findings-of-this-review) |
| **Live validation** | Five requests in the chat on 2026-12-31, before the later changes of prompts. **Web search by voice was never tried on the Donkey** |
| **Closure** | **Boundary and transfer approved by Kenneth on 2027-01-01. Final approval granted by him on the same day. Not closed yet, until the merge is recorded:** [what is missing](#7-closure) |
| **Milestone 03** | Stays open. D2 and D3 are mandatory for it |
| **Next** | [Milestone 09](../roadmap.md#milestone-09). A preliminary scope only |

## 1. Outcome

**The model can use tools of external servers, under rules that a person sets and code enforces.** A person can use the same tools by hand, without any model.

| Delivered | Validated by | Where it is described |
|---|---|---|
| Registering MCP servers in Settings: add, edit, delete, enable. A file and an activation of its own. Keys stay in `.env` | Automated tests, and a server registered by Kenneth | [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md), [Settings](../specifications/settings-page.md#13-mcp-servers) |
| *Test and discover*, and reading each tool with its schema | Automated tests with servers of both protocol generations, and Tavily | [C5](../specifications/milestone-08-agentic-execution.md#c5-connection-and-discovery) |
| Permission for each tool, tied to its definition. Another one for the voice | Automated tests | [Approval for the voice](../specifications/milestone-08-agentic-execution.md#an-approval-of-its-own-for-the-voice) |
| Protected transport: no other origin gets a key or a request, limits for size and time, no content in logs | Automated tests | [Security](../specifications/milestone-08-agentic-execution.md#security-in-phase-1) |
| Lab: any discovered tool, with a form made from its schema | Automated tests, and ten calls by Kenneth | [C7](../specifications/milestone-08-agentic-execution.md#c7-the-experiment-in-the-lab) |
| Keeping a call as an inspected file, with request and answer. **Without replay** | Automated tests, and 13 recorded searches | [Extension 2](../specifications/milestone-08-agentic-execution.md#extension-2-fixtures-from-the-experiment-lab) |
| One way to execute a tool, for Lab and agent | A test of the imports, and tests that compare both | [One capability](../specifications/milestone-08-agentic-execution.md#one-capability-for-tools) |
| Tool calls in the provider contract, independent of a service | Automated tests. **One adapter only, Ollama** | [ADR 0016](../adr/0016-tool-calls-and-bounded-agentic-execution.md#decision-4-the-contract-for-tool-calls) |
| A bounded loop in `AgentEngine`, in the chat | Automated tests, and five live requests | [First version](../specifications/milestone-08-agentic-execution.md#the-first-version-in-the-chat) |
| Web search by voice | Automated tests with a simulated device, and the local model | [Voice](../specifications/milestone-08-agentic-execution.md#web-search-for-the-voice) |
| Calculating with dates, as skills | Automated tests, EXP-023 | [After EXP-023](../specifications/milestone-08-agentic-execution.md#the-prompt-after-exp-023) |
| Why tool calls failed, and how to test prompts | EXP-023 and EXP-024 | [Findings](../learning/milestone-08-engineering-findings.md), [method](../learning/prompt-experiment-method.md) |

**Only partly built:** several calls of a run are in the records and the log, and **not in Activity or LangSmith**.

**Planned and not built:** ownership of data (08.6), usage and costs (08.8a, 08.10a), the evaluation in Nexus (08.10), a registry and native tools (08.9).

## 2. Properties to keep

- **There is one way to a tool:** `McpServers`, for the Lab and for the agent. A test of the imports holds it.
- **Permission is asked three times:** when a tool is offered, before the call, and right before the request leaves.
- **A permission belongs to one definition, and not to a name.** If a changed definition returns to the approved one, the permission [may be effective again](../specifications/milestone-08-code-review.md#clarification-a-definition-that-returns). Accepted.
- **Chat needs the permission for agents. Voice needs its own one in addition,** and gets only web search.
- **Only `no_match` leads to tools,** never `uncertain` or `ambiguous`.
- **After the first result, nothing more can be sent outside.** A page could otherwise make the model send parts of the conversation.
- **Each call gets an answer, and each is recorded,** also if it was not executed.
- **Arguments and results are in no record, no log and no export.** The Lab keeps a call only if a person has read the file and confirmed it.
- **Scripts and evaluations have no tools.** Only `nexus serve` reads `mcp.toml`.
- **The harness has no instructions of its own for the answer after a tool.** They are in [`prompts/conversation/after-tools/`](../../src/hic_svnt_nexus/prompts/README.md). Other short sentences for the model are still in the code, and Kenneth wants to look at them one by one.

| Code | |
|---|---|
| `harness/loop.py`, `harness/tools/` | The loop, the contract, and shortening results |
| `core/mcp_administration.py` | Servers, permissions, and what is offered to a run |
| `integrations/mcp/` | The only user of the MCP library |
| `core/runtime.py` | Which engine gets which tools and limits |
| `lab/tools.py`, `lab/fixtures.py` | Calls by hand, and keeping them |

## 3. Running it

As in [Milestone 06](milestone06.md#3-running-it), and the [README](../../README.md) for MCP servers.

**After this update, web search is off until somebody permits it again:** restart Nexus, press *Test and discover* in Settings, and tick *Permit for agents*. For the Donkey, tick *Also for the voice* too. **Each search leaves this computer and can use credits.**

## 4. Tests and review

| Check | Revision | Result |
|---|---|---|
| Unit and integration tests, complete | `9f42f76` | **3,010 passed** |
| Ruff, format, Pyright | `9f42f76` | No findings |
| Browser tests of MCP and the Lab, Chromium and WebKit | The same work, shortly before its commit | 40 passed |
| A large part of the browser tests, without Firefox | Before `a302723` was committed | 428 passed |
| **Full regression:** all Python tests | `2280440` | **3,012 passed** |
| **Full regression:** all browser tests, in Chromium, WebKit and Firefox | `2280440` | **930 passed,** 310 in each. No failures and nothing skipped |
| **Evaluation of routing and translation** | `2280440` | [See below](#evaluation-before-the-merge) |
| Independent review by Kenneth | `6a4b1bd` | Architecture accepted in principle. Eight findings. Seven corrected in `74df1bd` and `9f42f76`, one of them in part, and one moved to R2 |
| **Independent review of the corrections,** static | `6a4b1bd..2280440` | **No new blocking findings. Corrections and the new test accepted** |

### Evaluation before the merge

**Run on 2027-01-01 at `2280440`, as required by Kenneth, because the descriptions of the router had changed.** Local model only. Nothing was sent to a search service.

**This is no unconditional pass. The criterion for routing, no request to an incorrect skill, was not met.** Kenneth accepted the results on 2027-01-01, with the open limitations and the observed or suspected regressions, and moved them to [R8](../roadmap/deferred-work.md#what-the-closure-of-milestone-08-found). The rules of the evaluations were not changed afterwards.

| Check | Earlier | At `2280440` | |
|---|---:|---:|---|
| Python tests | | **3,012 of 3,012** | Passed |
| Browser tests, three browsers | | **930 of 930** | Passed |
| Translation, automated checks | 125 of 126 | **126 of 126** | **No regression detected under the existing automated scoring rules** |
| Routing, EXP-023: the answer is right | 106 of 108 | **106 of 108** | Unchanged |
| Routing, EXP-023: strict, by the rule of the script | 103 of 108 | **98 of 108** | **Declined** |
| Routing, EXP-023: the answer is right, and names its source after a search | 106 of 108 | **102 of 108** | **Declined.** The 4 runs are among 12 searches |
| Routing, additional requests, strict | No comparable run | **48 of 54** | |
| **Routing together, strict** | | **146 of 162** | |
| **Runs with another skill than expected** | | **10 of 162** | **Criterion not met.** 8 had the right date, 2 were refused |

Every single result: [translation](../../evals/benchmarks/translation/README.md#2027-01-01-third-run-for-the-closure-of-milestone-08), with the answers of the conversation that no program scores, and [routing](../../evals/benchmarks/routing/README.md).

## 5. Known limitations

**Defects:**

- **Activity counts too little for a run with tools.** It reads only the last model call, so tokens and the number of calls are too low, and no tool is shown. The records are right. R2.
- **A Nexus with smaller limits deletes stored diagnostics of another one in the same folder:** [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14), not changed. R1. See [below](#issue-14-lost-diagnostics).

### Issue #14: lost diagnostics

**Decided by Kenneth on 2027-01-01: it moves to Milestone 09 as R1, and does not block the closure.** The issue has the cause, the questions and the three criteria. Checked again at `9f42f76`, with the real runtime, temporary folders and invented files that are 1, 30 and 100 hours old. The owner keeps them for 168 hours:

| Case | Files left |
|---|---|
| One Nexus with its own limits, started three times | 3 of 3 |
| One Nexus, storage turned off, limits kept | 3 of 3 |
| Two at the same time, with the **same** limits | 3 of 3 |
| Two at the same time, the second with default limits | **1 of 3** |
| **One after the other,** the second with default limits | **1 of 3** |
| **One Nexus whose limits are missing** after its configuration was edited, so that the defaults apply | **1 of 3** |

- **The cause is smaller limits, and not running at the same time.**
- **A single Nexus with unchanged settings loses nothing but what its limits say.** If its limits become smaller, it deletes at once. That is [documented](../specifications/voice-diagnostics.md), and the Settings page says so before. **Nothing warns about an edit of the file.**
- **Affected:** `data/voice-diagnostics`, for voice turns and inference diagnostics. Not the request records.
- **Until R1:** start every other Nexus, script or experiment in a folder of its own, and keep `[voice.diagnostics]` when editing the configuration. The translation evaluation uses a temporary folder already.

### Limits, by decision or not yet examined

**From the evaluation, all accepted by Kenneth and moved to R8.** Which of them are regressions is [listed there](../roadmap/deferred-work.md#what-the-closure-of-milestone-08-found):

- **If the router is not sure, the conversation may translate into an excluded language,** or choose one by itself. Known since 2026-12-31. [D27](../roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation), R8.
- **An answer after a search may lack its source,** although the instruction asks for it. Seen in 4 of 12 runs. R8.
- **Questions about today's date may go to `date_calculation`,** with a right answer. R8.
- **The language of a written request is often recorded wrongly,** now for 19 of 42 requests instead of 15. R8.
- **Days between two dates are calculated wrongly,** because no skill does it. The automated rule did not notice. R8.

**Others:**

- **How reliably the model uses tools in Nexus is not known.** The [good figures](../learning/milestone-08-engineering-findings.md) come from experiments, with questions and checks that Claude wrote. No threshold was set.
- **The model can answer wrongly from memory,** without searching, and without a sign of it.
- **A search result can be wrong or old,** and a page can try to influence the answer.
- **The model writes the query,** and can put private words into it. The chat shows it, the voice does not.
- **Nothing limits searches for a day, or their cost.**
- One search, then the answer: it cannot search and then open a page.
- Two Nexus in one folder share servers and permissions. The second one notices a withdrawal before its next contact.
- **The [execution flow](../learning/nexus-execution-flow.md) describes the code of Milestone 07.** The architecture is up to date.
- The limitations of [Milestone 07](milestone07.md#5-known-limitations) still apply. Its live validation is not recorded either.

## 6. Deferred work

| Topic | Goes to |
|---|---|
| Ownership of data; several calls in Activity and LangSmith; usage and costs; evaluation; the rest of the loop | **[Milestone 09](../roadmap.md#requirements-transferred-from-milestone-08), R1 to R9** |
| Sandboxing | [D31](../roadmap/deferred-work.md#d31-execution-sandboxing) |
| EXP-022, the choice of a search service, thinking | [D32](../roadmap/deferred-work.md#d32-open-questions-about-mcp-and-search) |
| Trials with the Donkey, and live chat after the last changes | [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) |
| Ideas for tools | [D22](../roadmap/deferred-work.md#d22-agentic-tool-execution) |

## 7. Closure

| Condition | State |
|---|---|
| Scope frozen, every step and requirement accounted for | **Approved by Kenneth** on 2027-01-01 |
| Transfer of R1 to R9, although 08.6 and 08.10 were conditions for enabling | **Approved by Kenneth** on 2027-01-01. R3 is an investigation, R9 depends on a real need |
| Issue #14 | Moved as R1. No blocker, by decision of Kenneth |
| Documentation | Done |
| **Independent review of `6a4b1bd..2280440`** | **Done** on 2027-01-01, [no new blocking findings](../specifications/milestone-08-code-review.md#findings-of-this-review) |
| Final regression: everything, in three browsers, at the frozen revision | **Done** at `2280440`, 2027-01-01 |
| **Evaluation of translation, and of routing** | **Done** on 2027-01-01. Translation accepted by Kenneth under its scoring rules. **The criterion for routing was not met. Kenneth accepted the limitations** for R8 ([results](#evaluation-before-the-merge)) |
| Live validation in the chat and on the Donkey | **Open, and no condition,** by decision of Kenneth. No paid search without permission |
| Final approval | **Granted by Kenneth** on 2027-01-01, with all accepted limitations, deferred requirements and transfers as recorded here |
| Merge into `main` | **Open.** Done by Kenneth |

**What is left, in this order:**

1. **The merge into `main`, by Kenneth,** with a pull request. On 2027-01-01, `main` was still at `970c744`, where this branch began, so there was nothing to reconcile.
2. **The commit that marks the milestone as closed,** with the revision of the merge: here, in the [specification](../specifications/milestone-08-agentic-execution.md), and in the [roadmap](../roadmap.md). Issue #14 stays open, as R1.

**The regression and the evaluations are not repeated.** Their results at `2280440` stay valid, because everything after it is documentation and evaluation results.

**No further change of prompts or application, and no experiment, is required for Milestone 08.** Work on Milestone 09 has not begun.
