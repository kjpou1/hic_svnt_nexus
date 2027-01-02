# Building Hic Svnt Nexus

**A Practical Journey into Agent Harness Engineering** (working title)

**Version 0.1, adopted by Kenneth on 2027-01-02.** The contents are a living table of contents, and no fixed commitment. The introduction and chapters 4 and 5 are written. The structure below is based on `main` at `b1542e1`, after Milestone 09.

This folder is the home of the companion engineering book. It tells how Nexus was built, what we studied for it, what we measured and what went wrong. It is a living book: a chapter is published when its evidence is ready, and is corrected when Nexus changes.

**It distills the engineering lessons of the project, and does not duplicate its development records.** Specifications, decision records, experiments and handoffs say what happened in detail. The book says what can be learned from it, and links to them as evidence.

## What the book is, and what it is not

| | |
|---|---|
| **For** | Engineers who want to build or understand an agent harness, and know some Python |
| **Gives** | The connected story: problem, alternatives, evidence, decision and price |
| **Is mainly about** | Agent harness engineering. How we develop Nexus is explained once, in the introduction, and is no subject of its own |
| **Does not replace** | [Specifications](../specifications/) and [ADRs](../adr/), which decide; the [architecture](../architecture.md), which describes today's system; [Teachable Moments](../learning/) and [experiments](../learning/experiments/), which keep the details |

If the book and one of these documents disagree, the document applies and the book has to be corrected.

## Contents, version 0.1

| State | Meaning |
|---|---|
| **Written** | The approved text is in this folder |
| **Ready** | The material on `main` is enough to write the chapter |
| **Partial** | It can be written, but an important part is missing or open |
| **Waits** | The subject is not built, or its evidence is not on `main` |

### Front matter

| | State |
|---|---|
| [**Introduction — Looking for a Problem to Fit a Solution.**](00-introduction.md) How the project began, its purpose, the four pillars, and how we develop Nexus with agentic engineering | Written |

### Part I — A Real Problem and a Way of Working

| # | Chapter | Main sources | State |
|---|---|---|---|
| 1 | **Same body, new brain.** An Echo Dot without Alexa, and the requirements that follow | [Vision](../vision.md), [Milestone 01](../handoffs/milestone01.md), [Wyoming flow](../learning/donkey-wyoming-voice-flow.md) | Ready |
| 2 | **What a harness is.** Model, harness and application, and who owns what | [Study record](../learning/agent-harness-engineering.md), [architecture](../architecture.md) | Ready |
| 3 | **Evidence before opinion.** Experiments, tests, evaluations and live trials answer different questions | [Testing and evaluation](../testing-and-evaluation.md), [prompt method](../learning/prompt-experiment-method.md), [findings of Milestone 04](../learning/milestone-04-engineering-findings.md) | Ready |

### Part II — The Harness Engine

| # | Chapter | Main sources | State |
|---|---|---|---|
| 4 | [**A run is a stream with an owner**](a-run-is-a-stream-with-an-owner.md) | [TM 01](../learning/Nexus-Teachable-Moment-01-Async-Harness.md), [ADR 0001](../adr/0001-http-streaming-for-conversations.md), [ADR 0002](../adr/0002-harness-execution-architecture.md), [ADR 0016](../adr/0016-tool-calls-and-bounded-agentic-execution.md) | Written |
| 5 | [**Meeting the model without a framework.**](meeting-the-model-without-a-framework.md) Raw and streamed inference | [TM 02](../learning/Nexus-Teachable-Moment-02-Raw-Inference.md), [TM 03](../learning/Nexus-Teachable-Moment-03-Streaming-Inference.md), EXP-001, EXP-005 | Written |
| 6 | **A contract between harness and model** | [TM 04](../learning/Nexus-Teachable-Moment-04-Inference-Provider-Contract.md), [TM 05](../learning/Nexus-Teachable-Moment-05-Ollama-Adapter.md), [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md), [ADR 0004](../adr/0004-inference-provider-contract.md), EXP-003, EXP-004 | Ready |
| 7 | **Every wait needs a limit.** How a slow browser stops a model | [TM 06](../learning/Nexus-Teachable-Moment-06-From-Model-to-Browser.md), [ADR 0005](../adr/0005-delivery-deadlines-and-connection-isolation.md), EXP-008 | Ready |
| 8 | **Borrowing what others share.** Devices, conversations, and one GPU | [TM 08](../learning/Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md), [ADR 0007](../adr/0007-lending-devices-to-experiments.md), EXP-002, EXP-006, EXP-007, EXP-010 | Ready |

### Part III — The Harness Meets a Household

| # | Chapter | Main sources | State |
|---|---|---|---|
| 9 | **One harness, many callers.** Browser, voice, programs and evaluations | [Execution flow](../learning/nexus-execution-flow.md), [ADR 0009](../adr/0009-voice-integration.md), [ADR 0014](../adr/0014-execution-entry-points-and-runtime-lifecycle.md), [Milestone 07](../handoffs/milestone07.md) | Ready |
| 10 | **Judging input before inference.** Silence becomes "Thank you" | [Findings of Milestone 04](../learning/milestone-04-engineering-findings.md), EXP-009, EXP-011, EXP-012 | Ready |
| 11 | **Three languages, real speakers, and a voice** | [Milestone 05](../handoffs/milestone05.md), EXP-013 to EXP-017 | Partial |

### Part IV — Routing and Prompt Architecture

| # | Chapter | Main sources | State |
|---|---|---|---|
| 12 | **From an utterance to a skill.** Rules first, a model where it helps | [TM 14](../learning/Nexus-Teachable-Moment-14-From-Utterance-to-Skill.md), [ADR 0010](../adr/0010-composable-routing.md), [ADR 0012](../adr/0012-model-assisted-routing.md), [routing design](../learning/routing-design-and-evaluation.md), EXP-021 | Ready |
| 13 | **A prompt is built, not written** | [TM 11](../learning/Nexus-Teachable-Moment-11-A-Prompt-Is-Built.md), [TM 12](../learning/Nexus-Teachable-Moment-12-A-Skill-That-Asks-the-Model.md), [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md) | Ready |
| 14 | **We wanted a translation, and got a poem.** Instructions and data | [TM 09](../learning/Nexus-Teachable-Moment-09-Instructions-and-Data.md), EXP-018 | Partial |
| 15 | **Having an ability, knowing it, using it** | [TM 10](../learning/Nexus-Teachable-Moment-10-What-a-Prompt-Says-About-Abilities.md), EXP-019, EXP-020 | Ready |

### Part V — Agentic Execution

| # | Chapter | Main sources | State |
|---|---|---|---|
| 16 | **A small loop with hard limits** | [ADR 0016](../adr/0016-tool-calls-and-bounded-agentic-execution.md), [Milestone 08](../handoffs/milestone08.md) | Ready |
| 17 | **Foreign tools, and who permits them.** MCP | [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md), EXP-022, [review of Milestone 08](../specifications/milestone-08-code-review.md) | Ready |
| 18 | **It was the instructions, more than the model** | [Findings of Milestone 08](../learning/milestone-08-engineering-findings.md), [prompt method](../learning/prompt-experiment-method.md), EXP-019, EXP-023, EXP-024 | Ready |

### Part VI — Observability and Evaluation

| # | Chapter | Main sources | State |
|---|---|---|---|
| 19 | **What happened?** Records, traces, time, cost and privacy | [TM 07](../learning/Nexus-Teachable-Moment-07-Observability.md), [ADR 0006](../adr/0006-optional-export-to-langsmith.md), [ADR 0008](../adr/0008-local-diagnostic-content.md), [ADR 0018](../adr/0018-cost-of-model-calls.md), Milestone 09: [calls](../specifications/milestone-09-calls-in-activity.md), [usage and cost](../specifications/milestone-09-usage-and-cost.md) | Ready |
| 20 | **Why did the model decide so?** | [TM 15](../learning/Nexus-Teachable-Moment-15-Seeing-What-the-Model-Saw.md), [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md) | Ready |
| 21 | **126 of 126, and still wrong.** Evaluating the harness | [TM 16](../learning/Nexus-Teachable-Moment-16-Evaluating-the-Agent-Harness.md), [evaluation guide](../../evals/README.md), TM 13 (not written) | Partial |
| 22 | **Who tests the tests?** Reviews, deliberate defects, and tests that cannot fail | [EXP-025](../learning/experiments/EXP-025-Parallel-Regression.md), reviews of Milestones [06](../specifications/milestone-06-code-review.md), [07](../specifications/milestone-07-code-review.md) and [08](../specifications/milestone-08-code-review.md) | Ready |

### Part VII — Here Be Dragons (Hic Svnt Dracones)

| # | Chapter | Main sources, and what it waits for | State |
|---|---|---|---|
| 23 | **Whose files are these?** Workspaces and sandboxes | [ADR 0017](../adr/0017-workspaces-and-ownership-of-stored-data.md), [workspaces](../specifications/milestone-09-workspaces.md). Waits for sandboxing, [D31](../roadmap/deferred-work.md#d31-execution-sandboxing) | Partial |
| 24 | **What to forget, and what to keep.** Context and memory | Milestone 10, which is named and not defined, [D2](../roadmap/deferred-work.md#d2-advanced-context-management), and a decision about people and privacy | Waits |
| 25 | **More than one agent** | A real need | Waits |
| 26 | **What we would tell ourselves at the start** | The other chapters | Waits |

### Appendices

| | Content | Source |
|---|---|---|
| A | **Study map:** each chapter beside the book and the course, with what we followed, adapted or decided differently | [Study record](../learning/agent-harness-engineering.md), [references](../references.md) |
| B | **Timeline** of the milestones | [Roadmap](../roadmap.md), handoffs |
| C | **Evidence index:** each important claim, its experiment and its limits | [Experiments](../learning/experiments/) |
| D | **Glossary,** for words such as *skill*, *tool*, *run* and *lease* | Architecture, Teachable Moments |

Appendices grow with the chapters, and are not written in advance.

## Structure of a chapter

1. **The opening:** one real situation, in a few sentences.
2. **The main lesson,** in one sentence.
3. **The problem,** and why it matters in a harness.
4. **What others do:** Claude Code From Source, the course and other sources, with our relation to each.
5. **What we tried:** alternatives, experiments and failures.
6. **What we decided,** with a short part of the real code, and the price of the decision.
7. **What it does not show:** limits and open questions.
8. **Apply this:** a few rules for another harness.
9. **Questions or an exercise,** and **sources.**

Part 4 may be short. A chapter without a real connection says so, and does not invent one.

Each chapter begins with this block:

```markdown
**Status:** draft, or published on YYYY-MM-DD
**Describes:** Nexus at commit `abcdef0`
**Evidence:** the kinds used, such as experiment, live trial, code reading
**Waits for:** what is missing, or nothing
```

## Editorial conventions

**Evidence**

- Keep *measured*, *observed*, *decided* and *assumed* apart. Each number links to its source, and has its sample size and conditions.
- Do not compare numbers from different questions or conditions as if they were one series.
- Failures and corrected beliefs stay visible. Later knowledge is marked as later.
- Something proposed or unmerged is never described as existing.

**Sources**

- Use the words of the [study record](../learning/agent-harness-engineering.md#the-two-sources): *followed*, *adapted*, *departed*, *independent*, *not started*. A likeness that was found afterwards is *independent*.
- Name a chapter or lesson only if it was read, and record it in the [references](../references.md).
- **Ideas only, in our own words.** We found no license for Claude Code From Source or for the course, so no text, code or diagram is copied. The former is an unofficial account, and its details are called unverified.

**Reuse**

- Distill the lesson, and link to the details. A chapter does not follow the order of checkpoints, and retells only what its argument needs.
- Code is a short excerpt with its path and commit. Use images that exist in `docs/` before making new ones.
- A mistake found in an existing document is reported, and corrected separately.

**Language**

- Plain English, short sentences, and concrete examples. Explain a term when it is first used.
- The introduction is Kenneth's own account, and says *I*. In the chapters, *we* means the project: Kenneth and the AI assistants. Say who did something only where it explains a result, such as who wrote the questions of an experiment.
- Keep these terms apart:
  - **Agentic engineering** is how we develop Nexus: AI agents do engineering work, and a person owns the architectural decisions, standards, validation and acceptance.
  - **Agent harness engineering** is the discipline that we study and apply, and the subject of this book.
  - **Agentic execution** is what Nexus does when a model uses tools in a bounded loop.
- Do not use *vibe engineering*, our earlier term, except in quotations, titles and historical records.
- *Nexus* is the system and our real-world learning project, and *Donkey* is the voice terminal and its personality.
- Call the published book *Claude Code From Source*, and never only "the book".
- Experiments of Nexus are *EXP-001*. Those of the separate laboratory are *decision-routing-lab, Experiment 001*. They are different experiments.

**People and privacy**

- Name no member of the household other than Kenneth without their agreement.
- Publish no private conversations, recordings, addresses or keys.

**Files**

- One file for each chapter, named by subject and without a number, such as `every-wait-needs-a-limit.md`. The order is only in this document, so that a new chapter breaks no links. Only the introduction has one, `00-introduction.md`, because it always comes first.
- A file is created when its chapter is begun, and not before.
- Illustrations are original SVG files, grouped by subject in `docs/book/assets/<subject>/`, such as `assets/harness-engine/`. Chapters include them with relative links and a text that describes them.
- **An illustration says what it is.** A conceptual one says so in the picture itself, and next to it if it shows numbers. One with measured data names its experiment, sample size and conditions. The two are never mixed in one picture.

## Editorial workflow

The book is developed on the branch `docs/engineering-book`, in its own worktree. Both stay after each publication.

1. Kenneth chooses the next chapter.
2. Bring `main` into the branch with a merge, so that the chapter describes what is there. Published history is not rewritten.
3. Agree on a short outline: lesson, evidence, sources and gaps.
4. Write the draft, and check its facts, numbers and links against the sources.
5. Kenneth reviews and approves.
6. Commit, push and merge, each only with Kenneth's approval.
7. Update the state above.

The book changes no application code, and links to work of a milestone only after it is on `main`.
