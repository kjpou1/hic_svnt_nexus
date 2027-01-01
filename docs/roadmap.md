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
| **08 — Tools, Tool Registry and Agentic Execution Loop** | In progress: [specification](specifications/milestone-08-agentic-execution.md) |

## Milestone 07

It addresses [issue #10](https://github.com/kjpou1/hic_svnt_nexus/issues/10), in the register as [D29](roadmap/deferred-work.md#d29-execution-pipelines-and-entry-points).

**Objective:** explicit, documented and reusable execution paths, for chat, Donkey, programs and evaluations.

**Decided by Kenneth on 2026-12-31:** no formal pipeline abstraction, because a reusable execution architecture [exists already](architecture.md#2-execution-entry-points).

**Delivered:** the navigable [architecture](architecture.md), one way to start and stop the runtime, evaluations that record their configuration, and the views *Execution* and *Performance* of a request. What stays open is in the [handoff](handoffs/milestone07.md#5-known-limitations).

## Milestone 08

Permanent tools, a tool registry and the agentic loop: [D22](roadmap/deferred-work.md#d22-agentic-tool-execution).

### Proposed scope

**Proposed by Kenneth on 2026-12-31. The [specification](specifications/milestone-08-agentic-execution.md) says what is approved and built.** Registration, discovery and manual calls of MCP tools are. The [first version of agentic execution](specifications/milestone-08-agentic-execution.md#the-first-version-in-the-chat), in the browser chat, was accepted on 2026-12-31.

**Order, decided by Kenneth on 2026-12-31: MCP first.** Registration in the frontend, discovery and a manual call in the Lab come before the agentic loop, and work without a model. The numbers below are no order.

| | Subject | State |
|---|---|---|
| 1 | [Workspace isolation and sandboxing](#workspace-isolation-and-sandboxing) | Investigated before any tool for files or commands |
| 2 | **Native tool contract and registry:** how Nexus describes, finds and calls its own tools | Proposed |
| 3 | **Bounded agentic loop:** the model may call tools repeatedly, up to a limit | **First version accepted,** for the browser chat. Its reliability is measured only with fake results: [EXP-023](learning/experiments/EXP-023-Prompts-for-Tool-Calls.md). The 33 of 60 needed calls of [EXP-019](learning/experiments/EXP-019-Tool-Calling.md) were mostly due to the prompt |
| 4 | **MCP client:** use tools of external servers, through the same contract | **Built** |
| 5 | **Web search,** as the first external tool that is really useful | **In use in the chat,** with Tavily. Built for the voice too, and not tried on the Donkey yet |
| 6 | **Evaluation and observability of tool execution** | Evaluation **planned** as [D30](roadmap/deferred-work.md#d30-evaluation-of-tools-and-search), not begun. Observability proposed |

**Tavily MCP is the first experiment, and not an approved provider for web search.** A search sends words of the user to a service outside, so it needs an explicit configuration and a decision about privacy first ([AGENTS.md](../AGENTS.md)).

**To study:** chapter 15 of our book, *MCP — The Universal Tool Protocol*; see the [study record](learning/agent-harness-engineering.md#what-to-study-next).

### Workspace isolation and sandboxing

**Added to the planned scope by Kenneth on 2026-12-31. No solution is approved, and nothing of it is built in Milestone 07.**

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

**Renumbered by Kenneth on 2026-12-31.** This was Milestone 07 before. Documents were changed to the new number. Commit messages, the pull request and issues of that time may still have the old one.

## Not assigned to a milestone

[Issue #11](https://github.com/kjpou1/hic_svnt_nexus/issues/11), end-to-end evaluation and a first approved baseline ([D27](roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation)), and all other entries of the register.
