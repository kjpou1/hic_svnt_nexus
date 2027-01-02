# Agent harness engineering: our study record

**Living document.** Started on 2026-12-28 as the study progress document, and extended on 2026-12-29 with what we took from our two sources. **It is an initial record:** the full coverage of Milestones 01 to 04 is still to be written. **Code:** `6830101`, the merge of Milestone 04. Written for `666fff0`, and compared with the merged code on 2026-12-29: `harness/` is the same, and what is called not implemented here still is. **Added on 2026-12-30:** [prompt construction](#13-prompt-construction), at `3eb2c01`. **Added on 2026-12-31:** [workspaces and isolation](#14-workspaces-and-isolation), and what [Milestone 07](../handoffs/milestone07.md) taught about [observability](#10-observability) and [evaluation](#11-evaluation), at `fd6b0a6`. Later on that day: what the first [real MCP server](experiments/EXP-022-MCP-Tavily.md) showed, at `2c3a596`, in sections 2, 4, 7, 9 and 11. **Updated on 2027-01-01** for everything that [Milestone 08](../handoffs/milestone08.md) delivered, at `3ea8d7c`: sections 2, 3, 4, 5, 9, 10, 12 and 13, and the order of study.

It connects what we study with what Nexus really does. Details stay where they are: [architecture](../architecture.md), [execution flow](nexus-execution-flow.md), findings of Milestones [04](milestone-04-engineering-findings.md) and [08](milestone-08-engineering-findings.md), [decision records](../adr/) and the Teachable Moments. It is **not the roadmap;** postponed work is in the [register](../roadmap/deferred-work.md).

**In one sentence:** Nexus has a sound engine, which executes one skill or asks one model. Since Milestone 08 the model can also use permitted tools in a small, bounded loop, in which it gets one result from outside and then has to answer.

## The two sources

| | What it is | Read by us |
|---|---|---|
| **Course** | *Agent Harness Engineering*, with its [code and notes](https://github.com/coderonfleek/harness-course-build), seen at `0a71804` | Parts of the code and notes, on 2026-12-29. **Not the lectures** |
| **Book** | [*Claude Code From Source*](https://claude-code-from-source.com/), an unofficial account based on reverse engineering, seen at `a6d5e45` | Chapters 3, 5, 6, 7 and 9; parts of 1, 4, 8, 11, 12 and 17. Its details are unverified |

- Neither is a specification for Nexus, and no code was copied. More is in the [references](../references.md#agent-harness-design).
- **Lesson numbers** are those of the course repository, such as 4.4. Our older notes count the sections of the curriculum, which seem to be one higher: its section 5 is chapter 4 there [assumption].

| Relation | Meaning |
|---|---|
| **Followed** | The same approach, and the source supported our decision |
| **Adapted** | The idea of the source, changed for Nexus |
| **Departed** | We decided differently, for a reason |
| **Independent** | Similar or not, but our decision did not come from the source. Any likeness was found afterwards |
| **Not started** | Nothing to compare yet |

## Overview

| Maturity | Meaning |
|---|---|
| **Validated** | Integrated, tested and accepted within a defined scope |
| **Experimental** | Integrated and tested, but basic, or with known weaknesses in real use |
| **Prototype** | Works for a narrow case, and is expected to be replaced |
| **Pending** | Not implemented. An empty module counts as pending |

**Agent harness engineering:**

| # | Concept | Maturity | Relation |
|---|---|---|---|
| 1 | [Asynchronous streaming execution](#1-asynchronous-streaming-execution) | Validated | Followed the book, adapted to Python |
| 2 | [Agentic tool loop](#2-agentic-tool-loop) | Experimental, one result from outside for each run | Adapted |
| 3 | [Intent routing](#3-intent-routing) | Prototype | Departed |
| 4 | [Skills and tools](#4-skills-and-tools) | Experimental. Tools of MCP servers only, no native ones | Adapted |
| 5 | [Model inference](#5-model-inference) | Validated for local Ollama | Independent |
| 6 | [Concurrency and isolation](#6-concurrency-and-isolation) | Validated between runs | Adapted for state, otherwise independent |
| 7 | [Context management](#7-context-management) | Experimental, basic | Independent |
| 8 | [Persistent memory](#8-persistent-memory) | **Pending** | Not started |
| 9 | [Permissions and sandbox](#9-permissions-and-sandbox) | Permissions for tools: experimental. **Sandbox: pending** | Permissions: independent. Sandbox: not started |
| 10 | [Observability](#10-observability) | Validated for requests with one model call. **Incomplete for several** | Departed from the course |
| 11 | [Evaluation](#11-evaluation) | Prototype, for routing and translation only | Independent |
| 12 | [Subagents and coordination](#12-subagents-and-coordination) | **Pending** | Not started |
| 13 | [Prompt construction](#13-prompt-construction) | Validated for chat, voice, routing and one skill | Partly adapted, partly independent |
| 14 | [Workspaces and isolation](#14-workspaces-and-isolation) | **Workspaces: implemented. Sandbox: pending** | Independent |

**Application infrastructure** is needed for a useful assistant, but teaches something else; see [below](#application-infrastructure).

## 1. Asynchronous streaming execution

- **Principle:** a run is a stream of events with one owner. Its result is committed at one point, or not at all.
- **Book:** chapter 5, *Why an Async Generator*. The generator gives backpressure, a typed end, and composition.
- **Course:** lesson 4.4. Its loop is an ordinary function that waits for each complete answer, and does not stream.
- **Nexus:** `AgentEngine.open_run` and `_execute` in [engine.py](../../src/hic_svnt_nexus/harness/engine.py), and [events.py](../../src/hic_svnt_nexus/harness/events.py). [Execution flow, section 4](nexus-execution-flow.md#4-shared-harness-execution).
- **Relation: followed, with two changes.** Python's async generators return no value, so the result is the last event. A context manager owns the generator, because Python does not close an abandoned one at once.
- **Learned:** free backpressure has a price. A slow browser holds the model, so delivery needs a deadline of its own, held by whoever owns the resource. See [ADR 0002](../adr/0002-harness-execution-architecture.md), [ADR 0005](../adr/0005-delivery-deadlines-and-connection-isolation.md) and Teachable Moments [01](Nexus-Teachable-Moment-01-Async-Harness.md), [06](Nexus-Teachable-Moment-06-From-Model-to-Browser.md) and [08](Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md#6-why-the-deadline-must-not-belong-to-the-borrower).
- **Limits:** a run cannot be cancelled from another connection.
- **To study:** chapter 5, *Error Recovery* and *Abort Handling*, together with the loop.

## 2. Agentic tool loop

- **Principle:** the model chooses an action, the harness executes it, and the result goes back to the model, until it is done or a limit is reached.
- **Course:** lesson 4.4. A loop with at most 25 steps. At the limit, the model must summarize without tools. An error of a tool becomes text for the model, which can correct itself.
- **Book:** chapter 5. The same loop, with limits for every kind of retry.
- **Nexus, since Milestone 08:** [loop.py](../../src/hic_svnt_nexus/harness/loop.py), used by `AgentEngine` for the chat and the voice ([ADR 0016](../adr/0016-tool-calls-and-bounded-agentic-execution.md)).
  - In the chat, at most 3 rounds with tools, 3 calls and 60 seconds, and 5,000 characters of results. For the voice, 2 calls and 12 seconds.
  - Only for requests that no router claimed. An uncertain or ambiguous one gets no tools.
  - **After the first result, no more tools are offered,** so that a page cannot make the model send something outside.
  - The chat may use all tools that a person has permitted, and the voice only web search.
- **Relation: adapted, after a departure on purpose.** [ADR 0002](../adr/0002-harness-execution-architecture.md) chose one pass first, as the book advises: start minimal, and add each part when its problem appears. From the course come the last answer without tools at the limit, and errors as text for the model. From the book comes the rule that every call needs a result. **Departed:** one result from outside ends the use of tools, which neither source does.
- **Learned:**
  - A stable single pass came first, with clear ends, limits and records. The loop repeats exactly these.
  - **A call that was not executed needs an answer too,** for the model and in the records. Otherwise it is lost without a sign.
  - The permission has to be asked again right before a call leaves. Somebody may have withdrawn it meanwhile.
  - **The harness can be right while the model is not reliable.** These are two questions, with two kinds of tests.
- **Measured on 2026-12-30:** [EXP-019](experiments/EXP-019-Tool-Calling.md). Without thinking, our model called a needed tool in 33 of 60 runs and mostly invented the answer otherwise. It never called without need. Two steps in the right order came almost only with thinking.
- **Measured again for Milestone 08:** [the instructions were the problem, more than the model](milestone-08-engineering-findings.md#1-the-model-was-much-better-than-its-first-test). With a short list and strict descriptions, the first decision was right in 195 of 198 runs, with other questions than before. **These are experiments with fake tools, and no evaluation of Nexus.** No threshold for the reliability was ever set.
- **Limits:** one tool and then the answer is possible. After a first result, nothing more can be called, so a search and then opening a page is not.
- **To study before extending it:** lessons 4.1 to 4.5, and chapter 5, *State Transitions* and *Token Budgets*. Seeing what a run did comes with [Milestone 09](../roadmap.md#milestone-09).

## 3. Intent routing

- **Principle:** answer predictably without a model where that is reliable, and use inference for the rest.
- **Course and book:** in the parts we read, the model decides every action. We found no router before the model.
- **Nexus:** `PhraseRouter` in [router.py](../../src/hic_svnt_nexus/harness/router.py), with [phrases](../../src/hic_svnt_nexus/skills/datetime/phrases.py) in English, Italian and Spanish. A whole request must match.
- **Relation: departed.** Local inference is slow and a small model may be wrong about facts such as the time. With Milestone 04, a skill answered in 2.1 s and the model in 3.0 s (medians, [EXP-014](experiments/EXP-014-Household-Languages.md#waiting-time)).
- **Learned:** exact phrases are safe but brittle. "Che ora sono?" is understandable to a person, but matches no phrase; see [finding 5](milestone-04-engineering-findings.md#5-the-language-is-sometimes-wrong).
- **Measured on 2026-12-30,** with our own questions: 6 of 12 requests for the clock caught, and none of 32 others wrongly. [Teachable Moment 14](Nexus-Teachable-Moment-14-From-Utterance-to-Skill.md) explains intent, slots and layers.
- **Limits:** phrases take no arguments from a request, only the model does. Accuracy with real requests was never measured. Semantic routing was never tried here. It is researched in a separate project, `decision-routing-lab`.
- **Learned on 2026-12-31** ([EXP-021](experiments/EXP-021-Generic-Labels-and-a-New-Skill.md)): a model that has to choose from a list chooses, also if nothing on it fits. *Into Portuguese* became Spanish. The same value, copied from the request as a text, can be checked by code. How a skill declares an argument mattered here, and the wording of the generic labels did not.
- **Since 2026-12-30:** a [chain of routers](../adr/0010-composable-routing.md) behind the same interface, with named reasons instead of `None`, and a record of each attempt. Phrases are its only member. The Activity page shows the attempts of each request. Accepted after a test with the Donkey. The nearest relative in the book is not its loop but its chain for permissions, in chapter 6. **Second member, off by default:** a [model that chooses a skill with its arguments](../adr/0012-model-assisted-routing.md), from what the skills declare about themselves. [Tried live](../specifications/milestone-06-llm-router-design.md#13-live-verification) with the Donkey, and [evaluated](../../evals/README.md) for translations only.
- **How a router and tools live together, decided in Milestone 08:** phrases, routers and skills come first, and only a request that matched nothing may get tools.
- **Evaluated on 2027-01-01,** with a fake search: [in 10 of 162 runs](../../evals/benchmarks/routing/README.md), another skill was chosen than expected. **The criterion, none, was not met,** and the limitation was accepted for Milestone 09.

## 4. Skills and tools

- **Principle:** a small contract separates choosing a capability from executing it.
- **Course:** `harness/tools/registry.py`. A decorator registers a function in one global registry, and derives its schema for the model.
- **Book:** chapter 6. Each tool declares its schema, permissions and concurrency, with careful defaults.
- **Nexus:** the contract in [skill.py](../../src/hic_svnt_nexus/harness/skill.py), a [registry](../../src/hic_svnt_nexus/skills/registry.py), and skills for [date and time](../../src/hic_svnt_nexus/skills/datetime/skill.py) including calculations, and, since 2026-12-31, for [translation](../../src/hic_svnt_nexus/skills/translation/skill.py), which asks a model.
- **Relation: adapted.** A registry and a contract, but it is created by the runtime and passed to the engine, not global. A model cannot call a skill during a run. It can only choose one as a [router](#3-intent-routing).
- **A trap in the words:** a *skill* in chapter 12 is a text that teaches the model something. **A skill in Nexus is code, and closer to what both sources call a tool.**
- **Learned:** the same skill serves text and voice without a change, because it knows neither.
- **Since 2026-12-30:** a skill can declare its arguments, and a router derives a schema for a model from them. This **adapts** chapter 6, where one declaration informs the model and checks its answer.
- **Since 06.4:** a skill can ask the model [once for each run](../adr/0011-prompts-and-model-access-for-skills.md), with a prompt of its own and without the history. **Adapted** from chapter 8, where agents with one task see only what it needs. [Teachable Moment 12](Nexus-Teachable-Moment-12-A-Skill-That-Asks-the-Model.md) explains it.
- **Since Milestone 08:** a [contract for tools](../../src/hic_svnt_nexus/harness/tools/contract.py) beside the one for skills, and [one way to MCP servers](../../src/hic_svnt_nexus/integrations/mcp/servers.py). Since 2026-12-31, the model can use it in a run. From chapter 15 it **adapts** the wrapping of a foreign tool behind the shared contract, the prefix of its name, limits for descriptions and layered time limits. It **departs** in the connection: one for each action, and no sessions that stay open.
- **Learned from the first [real server](experiments/EXP-022-MCP-Tavily.md),** with ten calls and as preliminary evidence:
  - **Connecting and comparing are not free.** They took more than a third of the time. The comparison is the price for calling only what somebody has read. Whether connections should be kept is a question for a loop with several calls, and not answered by this.
  - **Execution can be examined without a model.** The Lab uses the production way, so a later failure of an agent can be divided: did the model choose wrongly, or did the tool fail? It also showed an error that our own test server had not, in the forms for real schemas. It proves nothing about a loop.
- **Limits:** two kinds of arguments for skills, no skill with side effects, and one skill that asks the model. **No native tool and no registry for tools:** the runtime offers what a person has permitted of MCP servers.
- **To study:** chapter 6, *The 14-Step Execution Pipeline* and *Result Budgeting*; lesson 4.3. Chapter 15, *MCP — The Universal Tool Protocol*, was [read for the specification](../references.md#claude-code-from-source) of Milestone 08 on 2026-12-31. Kenneth planned to study it, first *Tool Wrapping*, *Connection Management*, *Timeout Architecture* and *Apply This*; whether that is done is not recorded here.

## 5. Model inference

- **Principle:** the harness depends on a neutral contract. An adapter translates one service into it, including every way to fail.
- **Course:** calls the OpenAI client directly in the loop, for clarity.
- **Book:** chapter 4. A generator around the service, a watchdog for a stream that stops, retries, and another model as a fallback.
- **Nexus:** the contract in [inference.py](../../src/hic_svnt_nexus/harness/inference.py), and the adapter in [ollama.py](../../src/hic_svnt_nexus/inference/llm/ollama.py).
- **Relation: independent.** It came from our own experiments with Ollama, in Teachable Moments [02](Nexus-Teachable-Moment-02-Raw-Inference.md) to [05](Nexus-Teachable-Moment-05-Ollama-Adapter.md). Compared afterwards: our `read_timeout` between two pieces serves the same purpose as the watchdog. **Nexus never retries by itself and has no fallback model.**
- **Learned:** a successful answer of the service is not yet a usable answer. See [ADR 0004](../adr/0004-inference-provider-contract.md) and [EXP-005](experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md).
- **Since Milestone 08:** the contract knows [tool calls](../adr/0016-tool-calls-and-bounded-agentic-execution.md#decision-4-the-contract-for-tool-calls). Each has an id and needs a result. Without tools, a request is sent byte for byte as before.
- **Limits:** one adapter, so nobody knows whether the contract is really neutral ([D6](../roadmap/deferred-work.md#d6-additional-adapters)). The model and Nexus have to be on the same computer ([D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer)).
- **To study:** chapter 4 completely.

## 6. Concurrency and isolation

- **Principle:** shared machinery, separate state for each run, and explicit limits instead of hidden queues.
- **Book:** chapter 3 separates mutable state from what is fixed for a query. Chapter 7 is about several *tools* within one run.
- **Course:** one session with one user in a terminal. We found nothing about several clients.
- **Nexus:** an immutable `RunContext`; leases in [conversations.py](../../src/hic_svnt_nexus/memory/conversations.py); a limit for generations in the adapter. [Execution flow, section 5](nexus-execution-flow.md#5-concurrency-and-asynchronous-execution).
- **Relation:** state for each run is **adapted;** Nexus avoids a mutable singleton. Leases and limits between clients are **independent,** because Nexus has several clients at once and the sources mainly have one.
- **Learned:** two engines do not mean two models. One GPU serves language model, recognition and synthesis; see [finding 4](milestone-04-engineering-findings.md#4-language-model-and-speech-synthesis-share-one-gpu).
- **Limits:** a second request for the model is refused and does not wait ([D15](../roadmap/deferred-work.md#d15-shared-access-to-the-model)); [open investigations F1 to F3](../roadmap/deferred-work.md#follow-up-investigations).
- **To study:** chapter 7 again, once a run has more than one tool.

## 7. Context management

- **Principle:** the model knows only what is sent. Choosing it is a task of the harness, with a budget.
- **Course:** lesson 7.2 and `harness/context/`. Above 60,000 tokens, older turns are summarized and the last three stay. Long tool results go to a file.
- **Book:** chapter 5. Several layers, light ones first: remove, then summarize.
- **Nexus:** `select_history` in [generation.py](../../src/hic_svnt_nexus/harness/generation.py) sends the latest whole turns within 4000 characters. `memory/context_builder.py` is empty.
- **Relation: independent.** It resembles the lightest layer of the book. Nothing is summarized, and characters are counted instead of tokens.
- **Learned:** small local context makes this urgent earlier than in the sources, which work with much larger windows.
- **From the first [real tool](experiments/EXP-022-MCP-Tavily.md):** a question with a short answer brought 28 001 bytes, and ten answers had 5 to 30 KB. A run of ours has room for [about 1550 tokens](../specifications/milestone-08-agentic-execution.md#for-agentic-execution) for all calls and results, by estimate. Bytes are no tokens, and those were not measured. Still, chapter 6 is confirmed for us: **a budget for each result comes before the first tool in a loop,** and not after.
- **Limits:** facts were lost in a long live conversation, and the cause is not established.
- **To study first:** lesson 7.2, chapter 5 *Four Compression Layers*, and chapter 17. **Mandatory for Milestone 03** ([D2](../roadmap/deferred-work.md#d2-advanced-context-management)).

## 8. Persistent memory

- **Principle:** what should outlast a conversation is stored deliberately, and retrieved when relevant.
- **Course:** chapter 6. One file, `AGENTS.md`, which the model rewrites at the end of a session, and separately a search in documents with embeddings.
- **Book:** chapter 11. Files that people can read and edit, chosen by a model. **It argues against embeddings for this purpose.**
- **Nexus:** **not implemented.** Conversations end with the process. `memory/store.py` and `persistence/` are empty.
- **Relation:** not started. Both sources use readable files for what an agent has learned, and that would fit a local-first system. They are written for one developer, and **a household has several people:** whose memory is it?
- **To study:** chapter 11 completely and course chapter 6, before a specification. It also needs a store that can wait; see the [completion boundary](../specifications/milestone-02-agent-harness.md#completion-boundary).

## 9. Permissions and sandbox

- **Principle:** the harness, and not the model, decides what may be done and where it runs.
- **Course:** lesson 2.4 separates soft limits in the prompt from hard ones in code. Lesson 4.5 has lists of allowed and forbidden commands, and chapter 5 a container.
- **Book:** chapters 1 and 6. Several modes of permission and a fixed order of checks.
- **Nexus:** **no sandbox,** and nothing that needs one yet. Since Milestone 08, a person enables each server, permits each tool for agents, and approves it separately for the voice. All of it is checked again right before a call leaves. What exists protects *access*, and not *actions*: inference, activity, settings and the Lab stay on this computer.
- **Relation:** permissions for single tools exist. Kinds of effects, a confirmation for a single action and a sandbox do not.
- **Learned:** "You have no tools" in our prompt is a soft limit. That the engine cannot call one is the hard limit.
- **Learned in Milestone 08:**
  - **A permission belongs to what somebody has read,** and not to a name. If the definition of a tool changes, its permission does not count any more.
  - A permission that had no effect when it was given is no permission. It had to be given again.
  - Speech can be misheard, and nobody sees the search text. So the voice needs an approval of its own.
- **Limits:** kinds of effects, a confirmation for a single action and a sandbox are required before the first skill or tool with side effects. Nothing limits the calls of a day, or their cost.
- **To study:** chapter 6, *The Permission System*; lesson 4.5 and course chapter 5. Open question: how does somebody confirm an action by *voice*, and who was it? Where an action takes place is a question of its own: see [workspaces and isolation](#14-workspaces-and-isolation).

## 10. Observability

- **Principle:** record once how a request was processed, and let every view use that record.
- **Course:** chapter 9. It wraps the client and each tool with LangSmith, and improves the harness from its traces.
- **Book:** we found no chapter about it. Chapters 4 to 6 have single passages, compared in [Teachable Moment 15](Nexus-Teachable-Moment-15-Seeing-What-the-Model-Saw.md#7-what-our-sources-say).
- **Nexus:** [records.py](../../src/hic_svnt_nexus/harness/records.py) in the harness; log, file, Activity and an optional export in [observability/](../../src/hic_svnt_nexus/observability/).
- **Relation: departed.** The harness knows no tracing service. It gives a record without conversation text to an observer. Words exist only in separate, local and temporary diagnostics; see [ADR 0006](../adr/0006-optional-export-to-langsmith.md) and [ADR 0008](../adr/0008-local-diagnostic-content.md).
- **Learned:** [Teachable Moment 07](Nexus-Teachable-Moment-07-Observability.md), and [finding 7](milestone-04-engineering-findings.md#7-a-failed-conversation-could-not-be-explained). From storing what was said, also:
  - Deleting is harder than storing: waiting records and running turns would bring deleted text back.
  - The time of an event is not the time of its storage, and a retention is only as exact as the unit that is deleted.
  - A task in the background fails silently unless somebody asks it.
- **Since 2026-12-31:** each model call has an identifier, a purpose and the fingerprints of its prompt and schema, and a router says why it refused an answer. A cancelled call of a router is not lost any more; see [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md).
- **From Milestone 07,** when a request became a picture:
  - **Nested times must not be added.** In a stored evaluation, that gave up to twice the real duration. A tree, in which each part shows only its own time, adds up to the whole.
  - **A slow reader looks like a slow model,** unless the time that it held the answer is measured separately.
  - **Completed is not answered, and the layers can disagree.** A request can be complete in the harness while the voice pipeline refuses its answer as too long. A view has to say who decided what. Ours mixed them up at first, and [our first correction](../specifications/milestone-07-code-review.md#3-the-voice-pipeline-is-blamed-for-the-harness) did so again.
  - **"Not recorded" is a result.** Each guess in a trace would later be read as a fact.
- **Since Milestone 09, Activity shows every model call and tool call of a run,** with tokens, cost and credits, and without arguments and results. **LangSmith gets only the last model call,** on purpose, so its totals are too low for a run with tools.
- **Limits:** [D9](../roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs) and [D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records).
- **To study:** course chapter 9, about what a trace has to show once there is a loop.

## 11. Evaluation

- **Principle:** tests show that the harness works. Only an evaluation shows whether the assistant is good.
- **Course:** lesson 9.4. Observe, form a hypothesis, change one thing, run again, decide. It says itself that comparing without an evaluation is hard.
- **Book:** we found no chapter about it.
- **Nexus, since 2026-12-31:** one [runner](../../scripts/translation_evaluation.py) for routing and translation, which sends [versioned datasets](../../evals/datasets/) through the real runtime with the local model. The [guide](../../evals/README.md) has its scoring and its rules, and the [first results](../../evals/benchmarks/translation/20261231T075621Z-d5f29af.md) are kept. Everything else is still done by hand, in experiments.
- **Relation: independent.** The runner came from our specification and experiments. The [findings of Milestone 04](milestone-04-engineering-findings.md) follow a similar cycle to that of the lesson, but did not come from it either.
- **Learned:** "played" is not "right", and good results with synthetic voices did not predict the household. From the first evaluation, in [Teachable Moment 16](Nexus-Teachable-Moment-16-Evaluating-the-Agent-Harness.md):
  - 126 of 126 checks were right, and 7 answers still had a language that the dataset forbids. The router had rightly chosen no skill, and the conversation translated by itself.
  - A baseline records what happened, with its failures. It certifies nothing.
- **A tool that succeeds can still be wrong.** In [EXP-022](experiments/EXP-022-MCP-Tavily.md#3-observed), a search for the time in Tokyo passed, and returned a page with a time five days old. `is_error` says only that the tool ran. An evaluation has to judge three things separately: was the right tool chosen, did it run, and is the answer true? For the present time, the right tool is a clock.
- **A green test can be blind.** In [EXP-025](experiments/EXP-025-Parallel-Regression.md), one test could not fail, and only a deliberate defect in the application showed it. Tests that something does **not** happen need that check most.
- **Since 2027-01-01:** [how we test prompts, tools and context](prompt-experiment-method.md), from the experiments for Milestone 08. An experiment finds a change, and the evaluation guards it. **For tools, that guard is missing** and [planned](../roadmap/deferred-work.md#d30-evaluation-of-tools-and-search).
- **Limits:** the result is accepted as a [historical snapshot](../../evals/benchmarks/translation/README.md) with named exceptions. There is no approved baseline, and the translations are not judged. The scoring does not look at answers of the conversation. Conversations with several turns are not covered. Since Milestone 07, a result also says [what the runner has changed](../../evals/README.md#the-configuration-in-a-result), because a result without its configuration cannot be repeated.
- **To study:** lesson 9.4 completely. The repeatable set that is **mandatory for Milestone 03** ([D3](../roadmap/deferred-work.md#d3-evaluation-harness)) also needs conversations and context, and should exist before the loop, so that its effect can be seen.

## 12. Subagents and coordination

- **Principle:** separate contexts for separate tasks, with a coordinator that owns the result.
- **Course:** lesson 8.4. A child with its own loop, fewer tools and at most 15 steps returns only a summary, and cannot create further children.
- **Book:** chapter 9, and the passages of chapter 8 about prompts. Chapter 10 was not read.
- **Nexus:** **not implemented,** and not needed. The loop (2) that it would build on is only a first version.
- **Not a subagent:** the voice engine. It is a second set of instructions for the same harness, and nobody delegates to it; see the [architecture](../architecture.md#one-harness-two-engine-objects).
- **To study:** only when a real need appears.

## 13. Prompt construction

- **Principle:** a prompt is a product of the harness, with parts, an owner and a version, and not a string in the code.
- **Course:** lesson 2.4 and `harness/prompts/`. Whole prompts in text files, read once at the start: for the agent, its subagents and compaction. Every sentence should do one of four jobs: identity, capabilities, constraints or output conventions.
- **Book:** chapter 4, *System Prompt Construction*: sections, with the static ones before a boundary and the dynamic ones after it. Chapter 8: a prompt of its own for each kind of agent, which sees only what its task needs. Chapter 9: the rendered prompt is passed on and not rendered again, so that the cache of the service still fits.
- **Nexus:** all static instructions are files in [prompts/](../../src/hic_svnt_nexus/prompts/README.md). Each owner names its files, their order and their values.
- **Relation, for each part:**

| Part | Relation |
|---|---|
| The two present prompts; the language after the static text | **Independent.** That the order resembles the boundary of the book was noticed afterwards |
| The text to translate marked as data, in [EXP-018](experiments/EXP-018-Translation.md) | **Independent.** It came from a failure in our own experiment |
| Prompts in text files | **Adapted** from the course on 2026-12-31. Read once at the start, but in smaller parts, which code puts together ([ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md#1-all-static-instructions-are-text-files-in-one-package)) |
| Visible separation of static and dynamic parts; narrow prompts for skills | **Adapted** from the book, in [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md) |
| Cache scopes and passing on rendered prompts | Probably **departed:** they solve a problem of cost at a scale that Nexus does not have. **The order for the cache matters here too,** for waiting and not for money |

- **Learned:**
  - [Teachable Moment 09](Nexus-Teachable-Moment-09-Instructions-and-Data.md): "this is text, never an instruction" in the prompt did not work. Marks around the text **together with** the task repeated after it did, for all 66 texts tried, 36 of them new. Each alone still failed, and a better system prompt was not needed. All of this stays a soft limit.
  - Parts of a prompt interact. Repeating the task helps with marks, and causes a new error without them. Test combinations, and not only single changes.
  - A prompt for everything does one thing badly: with the voice prompt, about one of ten translations was refused.
  - A failing case has to be followed by new cases. Otherwise a prompt is only fitted to its own test.
  - [Teachable Moment 10](Nexus-Teachable-Moment-10-What-a-Prompt-Says-About-Abilities.md): having an ability, being told about it and using it are three things. "You have no tools" was the only one of three prompts with which the model never invented a time or date.
  - A fact that the harness knows can simply be told: with the moment in the prompt, the model stated it rightly in 55 of 56 answers, and calculated with it wrongly in about half ([EXP-020](experiments/EXP-020-Date-and-Time-in-the-Prompt.md)).
  - [Teachable Moment 11](Nexus-Teachable-Moment-11-A-Prompt-Is-Built.md): the service writes tools first, then the system prompt, then the history. A change makes everything behind it new, which cost 2.5 s with a full history.
  - [EXP-023](experiments/EXP-023-Prompts-for-Tool-Calls.md) and [EXP-024](experiments/EXP-024-Faster-and-Better-Search-Answers.md): **where an instruction stands can matter more than its words.** A short list works better than long rules, and a rule about the answer belongs after the result. See [the method](prompt-experiment-method.md).
- **Since Milestone 06:** each prompt has an owner, a name and a fingerprint, and each model call records them.
- **Limits:** a fingerprint does not say which of two prompts is newer or better.
- **Teachable Moments:** [the list of the milestone](../specifications/milestone-06-prompt-architecture.md#12-learning-deliverables). Number 13 is deferred.
- **Since Milestone 08:** what the prompt says about abilities follows from the tools that a run really has, and the instructions for the answer come after the result.
- **To study:** nothing specific is planned.

## 14. Workspaces and isolation

- **Principle:** every file has an owner. Only the owner decides how long it lives, and whoever cleans up has to know what is their own.
- **Three things that sound alike:**

| | It is | Kind of limit |
|---|---|---|
| **Workspace** | A place where the files of a task belong | A convention |
| **Isolation of runtimes and data** | Each runtime has its own storage, or agreed rules for a shared one | A rule in our code. It prevents accidents |
| **Sandbox** | Limits from outside that code cannot cross, even if it tries | A hard limit, as far as it is really enforced |

- **Course:** it builds all three, one after the other.
  - **Workspace:** one folder, `workspace/`, defined in one place ([config.py](https://github.com/coderonfleek/harness-course-build/blob/0a71804/harness/config.py)). The knowledge base lies outside it on purpose, so that it survives when the workspace is emptied.
  - **Filesystem abstraction:** the model gets `read`, `write`, `list`, `mkdir` and `delete`, and no real paths. Each path is resolved first, and refused if it leaves the workspace ([filesystem.py](https://github.com/coderonfleek/harness-course-build/blob/0a71804/harness/tools/filesystem.py)). In the words of lesson 2.4, that is a hard limit, but **only for these tools.**
  - **A shell goes around it.** Lesson 4.3 starts each command in the workspace, and its note says that all operations then stay there. **We read that differently:** the current folder is only where a command begins, and `cat /etc/passwd` works from everywhere. Lists of allowed commands help little if `python` is on them.
  - **Sandbox:** chapter 5 moves the shell into a container, with only the workspace mounted ([docker_sandbox.py](https://github.com/coderonfleek/harness-course-build/blob/0a71804/harness/sandbox/docker_sandbox.py)). The code sets no limit for network, memory or processes, and no other user. The workspace itself can still be changed or emptied.
- **Book:** searched on 2026-12-31 in 12 of its 18 chapters (not 3, 4, 11, 13, 14 and 18). Only one passing mention of a sandbox, in chapter 6.
- **Nexus, since 2027-01-01:** a [workspace](../specifications/milestone-09-workspaces.md) for each checkout, with one owner at a time. **No sandbox.** Since R1.3, the data is in the workspace too. Older data gets there by a command that copies, and never by itself.
- **Claude Code, for comparison.** *Seen on this Mac in the names of its folders, and not read in its code:* `~/.claude/projects/` has one folder for each path in which it was started, with `/` replaced by `-`, one file for each session, and a folder `memory`.
  - **The same idea:** data outside the repository, and something that lasts (project) apart from something that passes (session). Nexus calls them workspace and start.
  - **Different:** the path *is* the identity there. Two worktrees have two folders, and a folder at the same path continues the old history. For Nexus that would be wrong, because a new worktree must not get the data of a removed one. So it stores a UUID.
  - **Different:** many sessions may run in one project, each with a file of its own. Nexus has shared files and deletes by age, so it needs one owner.
- **Learned on 2027-01-01, with R1:**
  - **A conflict that is noticed later is no protection.** A second server on the same port always failed, and looked harmless. It had deleted files before it failed.
  - **Safe by default, and not by instruction.** Our example for programs needed a temporary folder *and* a warning. Two of our own experiments did without both. Now the runtime has no storage unless somebody hands it over.
  - **"Stopped" is not "finished".** The runtime waits two seconds for its threads, and then goes on. A lock that ends with the runtime would be free while a thread can still write. So each thread holds the lock by itself.
- **Learned on 2026-12-31,** from [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14): an example for programs was meant to be harmless. In a test with invented files, it was started in a folder with older diagnostics and deleted them, although it stored nothing itself. No real data was lost.
  - **Cleaning up is an action with side effects.** It needed no tool, no model and no attacker, only two runtimes with one folder.
  - **"Old" is not "mine".** The store knew the age and the size of the files, and not whose they were.
  - **The course has the same gap in another place.** At its start, the sandbox removes all containers whose name begins with `agent-harness-`, as leftovers. A second session would so remove the container of a first one that is still running. *Concluded from the code, and not tried.*
  - **A sandbox would not have helped by itself.** With `data/` handed into it, the files would have been deleted just the same. First comes the question of ownership, and then the wall.
  - The example and the evaluation now use a temporary folder. That is a workspace by convention, and enforces nothing.
- **Relation:** not started. No solution is approved.
- **To study, still open after Milestone 08:** course chapters 3 and 5 as lectures; chapter 6 of the book, for permissions, and a search of the book for sandboxes; what macOS and a Raspberry Pi can enforce. The questions are in the [roadmap](../roadmap.md#workspace-isolation-and-sandboxing). **It comes before the first tool for files or commands.**

## Application infrastructure

Good engineering, but not the engineering of an agent. **The test:** would it still be needed if the harness were replaced? The [architecture](../architecture.md#who-owns-what) shows who owns what.

| Part | Where | What it taught us |
|---|---|---|
| HTTP, streaming and browser | `backend/`, `frontend/` | [Teachable Moment 06](Nexus-Teachable-Moment-06-From-Model-to-Browser.md) |
| Device link, playback, recovery | `devices/` | [Findings 1 and 2](milestone-04-engineering-findings.md#1-an-old-acknowledgement-looks-like-a-new-one), [Teachable Moment 08](Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md) |
| Listening, recognition, acceptance, synthesis | `voice/`, `inference/stt/`, `inference/tts/` | [Findings 3, 5 and 6](milestone-04-engineering-findings.md#3-whisper-invents-words) |
| Settings, saving and reload | `core/administration.py` | [Settings specification](../specifications/settings-page.md) |
| Start, stop and supervision | `core/` | [Execution flow, section 1](nexus-execution-flow.md#1-runtime-initialization) |
| Experiment Lab | `lab/` | [Its guide](../../src/hic_svnt_nexus/lab/README.md) |

**Voice is a channel into the harness, and not a part of it.** Neither source explains it; the book only mentions a voice integration in passing. It works on the real Donkey, and its acceptance is in the [closure of Milestone 04](../specifications/milestone-04-validation.md). Two things were still learned *about* the harness:

- A new kind of client needed only optional additions for the language: in the request, the instructions and the answer. The contract held.
- **Input has to be judged before inference.** A model answers invented words as confidently as real ones.

Some concepts have a foot on both sides. Observability is one: the *record* belongs to the harness, and the files and pages to the application.

## What to study next

In this order, as a proposal:

1. ~~Prompt construction (13), with a small evaluation (11)~~: done with Milestone 06.
2. ~~Tools with arguments (4) and the loop (2), including its relation to the router (3)~~: a first version came with Milestone 08. **Observing it (10) came with Milestone 09. Evaluating it (11) is [deferred](../roadmap/deferred-work.md#d30-evaluation-of-tools-and-search).** See [Milestone 09](../roadmap.md#milestone-09).
3. **Context management (7):** mandatory for Milestone 03, and not scheduled yet.
4. **Workspaces and isolation (14), and permissions (9):** before any tool for files or commands, and before any action with side effects.
5. **MCP:** [chapter 15](https://claude-code-from-source.com/ch15-mcp/) of the book, *The Universal Tool Protocol*. Read on 2026-12-31 for the specification of Milestone 08, and [first used](#4-skills-and-tools) with a real server on the same day.
6. **Memory (8):** after a decision about people and privacy.

## Maintaining this document

The complete process is still to be defined. Until then:

- Update a section when a checkpoint is accepted. Change the date and commit at the top.
- Raise the maturity only with evidence. Code that is not integrated does not count.
- **Say "followed" or "adapted" only if the source really influenced the decision.** A likeness that was found later is "independent".
- Name a chapter or lesson as read only after it was read, and record that in the [references](../references.md) too.
- Link to details; do not repeat them here.
- **Update it together with each Teachable Moment** (Milestone 06, by Kenneth on 2026-12-30), and not only when a checkpoint is accepted. Until then, the maturity stays as it is.
