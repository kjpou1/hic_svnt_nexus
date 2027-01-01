# Handoff: Milestone 08, agentic execution and MCP

Written 2027-01-01 for whoever continues, person or coding agent. Read `AGENTS.md` first, then the [architecture](../architecture.md). How requests enter Nexus is in the [handoff of Milestone 07](milestone07.md), the voice path in that of [Milestone 04](milestone04.md).

| | State on 2027-01-01 |
|---|---|
| **Scope** | **Frozen by Kenneth.** Nothing new is added |
| **Functionality** | Accepted by Kenneth in parts: [every step](../specifications/milestone-08-agentic-execution.md#every-step). **Not all planned steps are built** |
| **Final regression** | **Not run.** All 3,010 unit and integration tests pass at `9f42f76`. **No complete run of the browser tests is recorded for this milestone** |
| **Independent review** | Done at `6a4b1bd`, architecture accepted in principle. **The two commits after it were not part of it** |
| **Live validation** | Five requests in the chat on 2026-12-31, before the later changes of prompts. **Web search by voice was never tried on the Donkey** |
| **Closure** | **Boundary and transfer approved by Kenneth on 2027-01-01. Not closed yet:** [what is missing](#7-closure) |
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
| **All browser tests, 930 in three browsers** | | **Not run in this milestone.** The last complete run was 837 at `fd6b0a6`, for Milestone 07 |
| **Evaluation of routing and translation** | | **Not run since the descriptions of the router changed** in `1d145ae` and `a302723` |
| Independent review by Kenneth | `6a4b1bd` | Architecture accepted in principle. Eight findings, corrected in `74df1bd` |

### Evaluation before the merge

**Required by Kenneth, because the descriptions of the router changed. Not run yet.**

| | Translation | Routing |
|---|---|---|
| **Procedure** | [`translation_evaluation.py`](../../evals/README.md): 42 requests, 3 runs | **No maintained evaluation.** The closest is the script of [EXP-023, part 3](../learning/experiments/EXP-023/part-3-router.txt): 54 questions through the real router and chat, with a fake search. [How to repeat it](../learning/prompt-experiment-method.md#10-repeating-the-experiments) |
| **Earlier result** | **No approved baseline.** [Two results](../../evals/benchmarks/translation/README.md) can be named for comparison. The newer one is `157be9d` | 106 of 108 runs on 2026-12-31, made while that code was being written |
| **Criteria** | Exit code 1 for a regression. **No pass mark:** a person decides | None was set |
| **Does not cover** | Tools, and the router while tools are permitted | The 27 requests of the [routing dataset](../../evals/datasets/routing-translation-v1.jsonl) that are no translations. No runner uses them since EXP-021, whose script does not know the skills for dates |

**To be decided by Kenneth before they run:** which earlier result counts for the comparison, and what is acceptable.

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
| Independent review of `6a4b1bd..9f42f76` | **Open.** [Prepared](../specifications/milestone-08-code-review.md) |
| Final regression: everything, in three browsers, at the frozen revision | **Open** |
| **Evaluation of translation, and of routing** | **Open, and a condition for the merge,** by decision of Kenneth. [What exists for it](#evaluation-before-the-merge) |
| Live validation in the chat and on the Donkey | **Open, and no condition,** by decision of Kenneth. No paid search without permission |
| Final approval, and merge into `main` | **Open** |
