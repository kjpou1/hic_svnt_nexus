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
| **07 — Execution Architecture and Reusable Entry Points** | **Begun on 2026-12-31.** The audit, the decisions and the architecture documentation are accepted. [Specification](specifications/milestone-07-execution-architecture.md) |
| **08 — Tools, Tool Registry and Agentic Execution Loop** | Planned, with [workspace isolation and sandboxing](#workspace-isolation-and-sandboxing). No specification yet |

## Milestone 07

It addresses [issue #10](https://github.com/kjpou1/hic_svnt_nexus/issues/10), in the register as [D29](roadmap/deferred-work.md#d29-execution-pipelines-and-entry-points).

**Objective:** explicit, documented and reusable execution paths, for chat, Donkey, programs and evaluations.

**Decided by Kenneth on 2026-12-31:** no formal pipeline abstraction, because a reusable execution architecture [exists already](architecture.md#2-execution-entry-points).

## Milestone 08

Permanent tools, a tool registry and the agentic loop: [D22](roadmap/deferred-work.md#d22-agentic-tool-execution).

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
