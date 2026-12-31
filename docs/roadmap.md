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
| **08 — Tools, Tool Registry and Agentic Execution Loop** | Planned. No specification yet |

## Milestone 07

It addresses [issue #10](https://github.com/kjpou1/hic_svnt_nexus/issues/10), in the register as [D29](roadmap/deferred-work.md#d29-execution-pipelines-and-entry-points).

**Objective:** explicit, documented and reusable execution paths, for chat, Donkey, programs and evaluations.

**Decided by Kenneth on 2026-12-31:** no formal pipeline abstraction, because a reusable execution architecture [exists already](architecture.md#2-execution-entry-points).

## Milestone 08

Permanent tools, a tool registry and the agentic loop: [D22](roadmap/deferred-work.md#d22-agentic-tool-execution).

**Renumbered by Kenneth on 2026-12-31.** This was Milestone 07 before. Documents were changed to the new number. Commit messages, the pull request and issues of that time may still have the old one.

## Not assigned to a milestone

[Issue #11](https://github.com/kjpou1/hic_svnt_nexus/issues/11), end-to-end evaluation and a first approved baseline ([D27](roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation)), and all other entries of the register.
