# Milestone 08 — Agentic Execution, Tools and MCP Integration

**Date:** 2026-12-31, revised the same day  
**Checkpoints:** 08.0 to 08.12, with their [state at the closure](#every-step)  
**Status:** **The milestone is closed:** accepted by Kenneth on 2027-01-01, with a frozen scope, and merged into `main` as `da35d0a`. The [independent review](milestone-08-code-review.md) is complete, without blocking findings. The [regression and both evaluations](../handoffs/milestone08.md#evaluation-before-the-merge) ran on 2027-01-01. **The criterion for routing was not met, and Kenneth accepted the limitations for Milestone 09.** **[State at the closure](#state-at-the-closure) says what was built, validated, accepted and [moved to Milestone 09](../roadmap.md#milestone-09).** [Handoff](../handoffs/milestone08.md). The parts below were written before the code. Where they say *proposed* or *recommended* and [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md), [ADR 0016](../adr/0016-tool-calls-and-bounded-agentic-execution.md) or the state at the closure say something else, those apply  
**Requirements:** the [proposed scope](../roadmap.md#proposed-scope) by Kenneth, [D22](../roadmap/deferred-work.md#d22-agentic-tool-execution), [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14)

**Goal:** Nexus can use tools of external servers under its own control, first by hand and without any model. Later, the model can ask for the same tools through the same code.

| Part | Content |
|---|---|
| **[State at the closure](#state-at-the-closure)** | **Every step, the criteria, and the decisions that were open** |
| [A. What exists](#a-what-exists) | Baseline, execution, and what the audit found |
| [B. Gaps](#b-gaps) | For MCP, and for agentic execution |
| [C. Phase 1: MCP without a model](#c-phase-1-mcp-without-a-model) | States, Settings, connection, contract, authorization, Lab with generated forms, Tavily, OpenClaw |
| [D. Phase 2: agentic execution](#d-phase-2-agentic-execution) | Loop, registry, records, evaluation |
| [E. Ownership and isolation](#e-ownership-and-isolation) | Issue #14: what is a prerequisite, and what is not |
| [F. Decision register](#f-decision-register) | **A1 to A6, approved. A7 to A11, A13, A15 and A17 too, with conditions.** Two [approved extensions](#approved-extensions) |
| [G. Checkpoints and acceptance](#g-checkpoints-and-acceptance) | Order, exclusions, criteria |
| [H. Risks, security and open questions](#h-risks-security-and-open-questions) | |
| [I. Sources](#i-sources-and-how-this-was-checked) | What was read, and what was not |

**How to read it:** *Verified* means read in the code, in stored evidence or in a primary source. *Assumption* and *estimate* are marked.

## Direction

**Decided by Kenneth on 2026-12-31:**

1. **MCP comes first.** Registration in the frontend, discovery, and a manual call in the Lab come before the agentic loop.
2. **Phase 1 works without Ollama, `AgentEngine`, routing and the loop.**
3. **The Lab uses the production integration.** No second or temporary client.
4. **Tavily is the first experiment,** and not yet the chosen search service.
5. **Remote servers over Streamable HTTP first.** No stdio commands, no shell, no tools for files.
6. **The evaluation of the local model is no condition for MCP.** It comes before agentic execution is *enabled*.
7. **Issue #14 stays in scope,** and its prerequisites for MCP are identified early.
8. Sending data outside, the use of each tool, and paid services need an explicit authorization.
9. **Settings get an MCP section:** add, edit, remove, enable, test, discover, inspect, and select the tools that an agent may use.
10. **The Lab runs any discovered tool,** with controls made from its schema, and shows the structured and the raw result. **Nothing on the page is made for Tavily,** where the schema is enough.
11. **No `nexus mcp` commands for now.** No separate agent engine for MCP, and Nexus is no MCP server.
12. OpenClaw is an engineering reference, see [C9](#c9-openclaw-as-a-reference).
13. **No implementation before its first checkpoint is approved.**
14. **Tavily is used with a key** from the present `.env`. The page sets the *name* of the variable, such as `TAVILY_API_KEY`, and never the key. An available key is not a successful sign-in.
15. **A file of its own,** `config/mcp.toml`, with an example. It is managed and activated apart from `nexus.toml`. No general framework for configuration.
16. **The keys of MCP servers come from `.env` only,** and never from the environment of the process. **A key is never forwarded to another origin.**
17. Servers can be added, edited, deleted, enabled and disabled on the page. Keys are managed in `.env`.
18. The [mockups](#design-reference) are a reference for the design, and bind nobody.

**The first objective, in the words of the assignment:** *Open Nexus, register Tavily through Settings, establish connectivity, discover its tools, select its search capability in the Experiment Lab, enter a search query, invoke it and inspect the returned results.* With inference disabled. [Each step has its checkpoint](#the-first-objective-step-by-step).

## One capability for tools

**Added by Kenneth on 2026-12-31:** the Lab exercises the same discovery, validation, authorization and execution that `AgentEngine` will use. It is another entrance to this capability, and no implementation of its own. The agentic execution uses what exists, and duplicates nothing. The capability works without a model, a conversation or `AgentEngine`.

```mermaid
flowchart LR
    S["Settings page"] --> M
    L["Experiment Lab, 08.5"] --> M
    A["Agentic execution, 08.9"] -.-> M
    M["McpServers<br/>access, discovery, arguments,<br/>definition, call"] --> C["client<br/>MCP library"] --> T["BoundTransport<br/>origin, key, limits"] --> X["Server"]
    M --> K["Tool, ToolResult, ToolError"]
```

| Step of every call | Where | The caller decides |
|---|---|---|
| **1. Which definition was agreed to** | [`McpServers.tool`](../../src/hic_svnt_nexus/integrations/mcp/servers.py), by its fingerprint | **Only this.** By hand: the one that the person sees. For an agent: the one that was permitted |
| 2. Arguments fit the schema | `McpTool.execute` | Nothing |
| 3. Server is enabled, confirmed, and its file is active | `McpAdministration`, asked for each contact | Nothing |
| 4. The server still has this definition | In the same connection | Nothing |
| 5. Step 3 again, right before the call | | Nothing |
| 6. The call, once | | Nothing |

**The check of arguments was planned for 08.5, and is in 08.4,** so that it can never be a part of the Lab. Tests of the imports hold this: only `integrations/mcp/` uses the library, and it knows neither engine, router, conversation, model nor Lab.

## The result in short

1. **Phase 1 is possible without touching the harness engine, the routers or the adapter.** The runtime already starts without inference.
2. **It collided with two written rules, which [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md) now settles.** The Settings page may not save [any address outside this computer](settings-page.md#9-protection-and-records), and [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md#reconsider-when) demands rules for who may change where a key is sent.
3. **Five states are kept apart:** configured, enabled, reachable, discovered, authorized. Only the first two are facts that a file can know.
4. **Recommended: one short connection for each action, and none at the start of Nexus.** So no background task is needed, and an evaluation or script never contacts a server by accident.
5. **MCP gets its own file, its own identity, backup and activation.** So unsaved drafts and *Reload* on the Settings page are not touched, and scripts and evaluations have no MCP servers at all.
6. **The shared contract is one small module:** a definition, a call and a result. No registry yet.
7. **A form can be made from the schema for five of Tavily's six published tools.** Everything else gets a JSON editor. The backend checks the arguments in both cases, and the page only helps.
8. **In the Lab, the person who presses *Execute tool* gives the permission, for this one call.** A stored permission exists only for the agent, and has no effect until phase 2.
9. **The full solution of issue #14 is no prerequisite,** as long as MCP stores nothing in `data/`. Three smaller things are.
10. **A correct harness and a reliable model are two questions,** with two kinds of tests and two gates.

---

## State at the closure

**Written on 2027-01-01 from the code at `9f42f76`, its tests, the experiments and the recorded decisions.** *Built* means that code exists. *Validated* says by what. *Accepted* is a decision of Kenneth that is recorded.

### Every step

| | Step | Built | Validated by | Accepted | Left |
|---|---|---|---|---|---|
| **08.0, 08.1** | Audit and specification | Yes | Reading | By the approvals of A1 to A17 | |
| **08.2** | Boundaries | Yes, [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md) | | 2026-12-31 | |
| **08.3** | Registration in Settings | Yes | Automated tests, and a server registered by Kenneth | 2026-12-31 | |
| **08.4** | Contract, client, discovery, selection | Yes | Automated tests with servers of our own, then Tavily | 2026-12-31 | |
| **08.5 (a), (b)** | Lab: call by hand, generated form | Yes | Automated tests. [Ten calls](../learning/experiments/EXP-022-MCP-Tavily.md) by Kenneth | 2026-12-31 | |
| **08.5 (c)** | Evaluation EXP-022 | **Partly.** Preliminary evidence only | Ten calls, and 13 searches that can be replayed | Deferred on 2026-12-31 | Its nine questions: [D32](../roadmap/deferred-work.md#d32-open-questions-about-mcp-and-search) |
| **08.5a** | Fixtures from the Lab: saving | Yes. Since `82f60a1` with the complete call | Automated tests. Used for the 13 searches | 2026-12-31 | Replay was never a part of it: [R8](../roadmap.md#requirements-transferred-from-milestone-08) |
| **08.6** | **Ownership of data, issue #14** | **No. Not started** | | | **[R1](../roadmap.md#requirements-transferred-from-milestone-08)** |
| **08.7** | Investigation of the local model | Yes, [EXP-023](../learning/experiments/EXP-023-Prompts-for-Tool-Calls.md) and [EXP-024](../learning/experiments/EXP-024-Faster-and-Better-Search-Answers.md) | Runs with the local model, with fake and recorded results | Its changes were reviewed, and [accepted in principle](#accepted-in-principle) | Thinking had one trial only (B2) |
| **08.8 (a)** | Provider contract for tools | **Yes, complete** | Automated tests | 2026-12-31 | Nothing |
| **08.8 (b)** | Several calls in the records, and in Activity | **Partly.** Records and log: yes. **Activity and LangSmith: no** | The records: automated tests | Not separately | **[R2, R3](../roadmap.md#requirements-transferred-from-milestone-08)** |
| **08.8a** | Usage and costs in the records | **No. Not started** | | The extension was approved, and not its result | **[R4, R5](../roadmap.md#requirements-transferred-from-milestone-08)** |
| **08.9** | Loop, registry and clock tool | **Mostly.** The loop in `AgentEngine`, with limits, cancellation and one commit: yes. [`offer`](../../src/hic_svnt_nexus/core/mcp_administration.py) takes the place of a registry. **No native tool,** because date and time became skills | Automated tests with a scripted model, and [five live tests](#live-acceptance) | 2026-12-31, as the first version | [R9](../roadmap.md#requirements-transferred-from-milestone-08) |
| **08.10** | Evaluation in Nexus | **No.** Experiments only, which nobody repeats after a change | | | **[R8](../roadmap.md#requirements-transferred-from-milestone-08)**, [D30](../roadmap/deferred-work.md#d30-evaluation-of-tools-and-search) |
| **08.10a** | Costs in Activity, by origin | **No. Not started** | | | **[R6](../roadmap.md#requirements-transferred-from-milestone-08)** |
| **08.11** | Enabling for the chat | **Yes, before its conditions 08.6 and 08.10.** Kenneth [decided so](#order) | Five live tests, before the changes of EXP-023 | 2026-12-31 | The conditions stay open: R1, R8 |
| *Not planned* | [Web search for the voice](#web-search-for-the-voice), and [its own approval](#an-approval-of-its-own-for-the-voice) | Yes | Automated tests with a simulated device, and the local model. **Not on the Donkey** | 2027-01-01 | The trial: [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) |
| *Not planned* | Calculating with dates, and times that a clock change skips | Yes, two skills | Automated tests, EXP-023 | 2027-01-01, with the corrections | |
| **08.12** | Validation and closure | Yes | Regression, both evaluations and two independent reviews. **The criterion for routing was not met** | 2027-01-01, with the limitations | Live validation: [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation). [Conditions](../handoffs/milestone08.md#7-closure) |

#### Accepted in principle

**The independent review at `6a4b1bd` accepted the architecture in principle,** and had eight findings. Their corrections, `74df1bd`, were accepted in principle on 2027-01-01, and the voice approval, `9f42f76`, was accepted on the same day. Neither commit was part of that review. **The [second review](milestone-08-code-review.md#findings-of-this-review), of `6a4b1bd..2280440`, accepted both on 2027-01-01,** without new blocking findings.

### The criteria

**Phase 1, MCP without a model:** all [criteria](#phase-1-is-accepted-when) are covered by automated tests or recorded evidence, **except three.** *Compared by the names of the tests, and not assertion by assertion. "Agent selection has no effect" was replaced on purpose when agents got tools.*

| Criterion | State |
|---|---|
| **EXP-022:** its questions are answered | **Not met.** Deferred by Kenneth |
| **First objective,** each step done by Kenneth on the page | **Reached, and not recorded as a trial.** Kenneth registered the server, called its search in the Lab and got a real result |
| **Unchanged:** chat, voice, routing and existing tests | At `2280440`, all 3,012 Python tests and all 930 browser tests pass. Translation: 126 of 126. **Routing did not meet its criterion:** 10 of 162 runs used another skill than expected, and 4 search answers had no source. Accepted by Kenneth for R8 ([results](../handoffs/milestone08.md#evaluation-before-the-merge)) |

**Phase 2, agentic execution:**

| [Criterion](#phase-2-is-accepted-when) | State |
|---|---|
| **Harness** | **Met,** in automated tests |
| **Permission** | **Met,** in automated tests. Voice needs a second approval |
| **Truth:** what Nexus says about its abilities | **Met,** in automated tests |
| **Records** | **Partly.** Complete and without content. **Sums in Activity are wrong with several calls:** only the last model call counts |
| **Isolation,** issue #14 | **Not met.** Not started |
| **Model,** thresholds set before | **Not met.** B13 was never decided. The [figures of the experiments](../learning/milestone-08-engineering-findings.md#1-the-model-was-much-better-than-its-first-test) are good, and are no evaluation of Nexus |

### The decisions that were open

| | Question | State |
|---|---|---|
| **B2** | Thinking for each request | Open. Not needed by the results of EXP-023 |
| **B5** | Limits | **Decided in code:** 3 rounds with tools, 3 calls, 60 s, 5,000 characters. Several calls of one answer run one after another |
| **B6** | The place at the model | **Decided in code:** free while a tool runs. A later round waits up to 15 s |
| **B7** | Effects that a model may cause | **Replaced** by a permission of a person for each tool. `effect` does not exist. R9 |
| **B8** | Tools for the voice | **Yes, web search only,** by Kenneth |
| **B9** | Form of the records | **Option A,** built |
| **B10** | Sources as a field of their own | **No.** The model writes them into the text. R9 |
| **B11** | Which search service | Open. Tavily is in use and not chosen: [D32](../roadmap/deferred-work.md#d32-open-questions-about-mcp-and-search) |
| **B12** | Fixed arguments and limits of calls | **Partly.** The model sees only required arguments, and a run has limits. Nothing limits a day or a cost. R7 |
| **B13** | Threshold for the model | Open. R8 |

---

# A. What exists

## Baseline

| Check on 2026-12-31 | Result |
|---|---|
| `main`, `origin/main` and `feature/agentic-execution` before this milestone | All at `970c744`. The first version of this document is `f5de3c9`, on the branch only |
| Merge of Milestone 07, `0ee7dba` | Contained in `origin/main` |
| Milestone 07 | Closed, and issue #10 too ([handoff](../handoffs/milestone07.md)) |
| **Last documented regression** | **At `fd6b0a6`: 2598 Python and 837 browser tests passed** ([source](milestone-07-execution-architecture.md#final-regression)). After the corrections of the review, only the 480 affected browser tests ran |
| Still open from Milestone 07 | The live validation with browser and Donkey on `main` |

**These figures are quoted. No test was run for this document.**

## Today's execution

**Verified current state:**

```mermaid
flowchart TD
    subgraph callers["Callers"]
        http["HTTP route of the chat"]
        voice["VoicePipeline"]
        prog["Program or evaluation"]
    end
    subgraph runtime["NexusRuntime creates everything once"]
        text["text_engine"]
        vengine["engine for voice, own GenerationPolicy"]
        routes["CompositeRouter: PhraseRouter, then LLMRouter if enabled"]
        skills["SkillRegistry: datetime, translation"]
        provider["OllamaProvider"]
    end
    http --> text
    prog --> text
    voice --> vengine
    text --> routes
    vengine --> routes
    text --> skills
    vengine --> skills
    text --> provider
    vengine --> provider
    routes -. "LLMRouter only" .-> provider
    provider --> ollama[("Ollama, local")]
```

**Verified current state, one run.** Each path asks the model at most once after routing, and there is no way back:

```mermaid
flowchart TD
    start(["open_run: claim the lease"]) --> route["_route"]
    route --> kind{"Result"}
    kind -->|SkillCall| skill["Skill.execute, may use SkillModelAccess once"]
    kind -->|"no_match, uncertain, ambiguous"| model["One ModelCall, streamed as AnswerDelta"]
    kind -->|unsupported| fixed["Fixed sentence"]
    kind -->|failed| fail
    skill --> commit["lease.commit"]
    model --> commit
    fixed --> commit
    commit --> done(["RunCompleted"])
    skill -. error .-> fail(["RunFailed, nothing committed"])
    model -. error .-> fail
    done --> record["One RunRecord to the observers"]
    fail --> record
```

Without inference, the three outcomes in the middle get the fixed sentence too. The [architecture](../architecture.md#3-inside-the-harness) describes this in full.

## Findings in the code: execution

| Subject | Verified | Source |
|---|---|---|
| **Engine** | One pass. It creates no tasks: a run lives in the task that reads its events. Nothing awaits between the commit and the last event | [engine.py](../../src/hic_svnt_nexus/harness/engine.py#L265) |
| **Who may converse** | `no_match`, `uncertain` and `ambiguous` reach the model alike. Harmless only because it has no tools | [`_may_converse`](../../src/hic_svnt_nexus/harness/engine.py#L431) |
| **One model call** | `ModelCall` is one invocation with its own record. It accepts only a start, text and an end | [generation.py](../../src/hic_svnt_nexus/harness/generation.py#L119), [`_accept`](../../src/hic_svnt_nexus/harness/generation.py#L228) |
| **Provider contract** | Roles are system, user and assistant. The last message must come from the user. No tools, and **no choice of thinking for each request** | [inference.py](../../src/hic_svnt_nexus/harness/inference.py#L100), [options](../../src/hic_svnt_nexus/harness/inference.py#L78) |
| **Ollama adapter** | The only adapter. Refused `tool_calls` as `unsupported_response`, and since 08.8 (a) only if no tools were offered, drops thinking, takes `think` from the profile | [`_read_message`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L257), [`_build_payload`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L336) |
| **Other adapters** | `openai_compatible` and `anthropic_native` are names that the configuration accepts. There is no code behind them, and the runtime refuses them | [config.py](../../src/hic_svnt_nexus/core/config.py#L212), [`_check_inference`](../../src/hic_svnt_nexus/core/runtime.py#L527) |
| **Admission** | A second call is refused at once as `busy`. The place is held for one invocation, and not for a run | [ollama.py](../../src/hic_svnt_nexus/inference/llm/ollama.py#L105) |
| **Skills** | A skill returns the final text. Only a `DescribedSkill` is shown to a router with a model | [skill.py](../../src/hic_svnt_nexus/harness/skill.py#L25), [`DescribedSkill`](../../src/hic_svnt_nexus/harness/skill.py#L85) |
| **History** | `Turn` holds the words of the user and the answer, nothing else | [context.py](../../src/hic_svnt_nexus/harness/context.py#L59) |
| **Limits** | `step_timeout` for routing and skills, `overall_timeout` for one invocation, 25 s for a voice turn. **Nothing limits a run as a whole** | [`_limit`](../../src/hic_svnt_nexus/harness/engine.py#L410), [pipeline.py](../../src/hic_svnt_nexus/voice/pipeline.py#L68) |
| **Voice** | At most 80 tokens for an answer. A fixed reply for each failure code, found by the code | [runtime.py](../../src/hic_svnt_nexus/core/runtime.py#L92), [`_reply`](../../src/hic_svnt_nexus/voice/pipeline.py#L648) |
| **Records** | One `model_call` for each run, besides those of routers. No content | [`RunRecord`](../../src/hic_svnt_nexus/harness/records.py#L147) |
| **Content** | Only in the optional local diagnostics | [inspection.py](../../src/hic_svnt_nexus/harness/inspection.py#L59), [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md) |
| **Prompt** | Chat and voice share the sentence *You have no tools and no access to the internet ...* | [abilities.md](../../src/hic_svnt_nexus/prompts/conversation/abilities.md) |
| **HTTP logs** | Loggers of HTTPX and HTTPCore are silenced by name, because they can contain content | [client.py](../../src/hic_svnt_nexus/inference/client.py#L18) |
| **Boundaries** | Tests enforce that the harness imports only itself and the standard library | [test_boundaries.py](../../tests/unit/test_boundaries.py#L23) |
| **Empty places** | `harness/loop.py`, `harness/tools/`, `integrations/` and `docker/sandbox/` have no content | |

## Findings in the code: configuration, page and Lab

New in this version, because phase 1 builds on them:

| Subject | Verified | Consequence for MCP |
|---|---|---|
| **Runtime without a model** | Inference is optional, and `provider` may be `None` ([runtime.py](../../src/hic_svnt_nexus/core/runtime.py#L161)) | Phase 1 needs no model |
| **Saving settings** | Compares a hash, checks a temporary copy as the next start would, keeps a backup, replaces the file at once ([`_save`](../../src/hic_svnt_nexus/core/administration.py#L526)) | Reuse it. There should be one place for settings |
| **What the page can change** | A fixed list of single settings ([`EDITABLE`](../../src/hic_svnt_nexus/core/administration.py#L120)). Sections can be added and removed only for voices of languages | **Adding a server is a new ability** |
| **Rule for addresses** | *No address outside loopback can be saved* ([settings page](settings-page.md#9-protection-and-records)) | **Forbids a remote server today** |
| **Access without login** | A limited exception for voice, speech services, skills and routing, on this computer only ([decision 1](settings-page.md#12-decisions)). The [register](../roadmap/deferred-work.md#blockers-that-are-not-deferred) otherwise demands authentication before settings in a browser | **Needs an extension of the exception, or a login** |
| **Protection of routes** | Loopback client, loopback `Host`, own `Origin`, `application/json` ([dependencies.py](../../src/hic_svnt_nexus/backend/dependencies.py#L34)) | Reuse for all MCP routes. It holds without inference and with `--lan` |
| **Keys** | Settings name a variable, never the key. The page only learns *available* or *missing*. The variable is read when it is needed | Same rule. A new key needs no restart to be found |
| **Removing keys from diagnostics** | The list of secrets is made **once, when the runtime is created** ([runtime.py](../../src/hic_svnt_nexus/core/runtime.py#L205), [`find_secrets`](../../src/hic_svnt_nexus/core/config.py#L772)) | A server added later would have a key that this filter does not know |
| **Checks of addresses** | No credentials, query or fragment in an address; HTTPS with a key ([config.py](../../src/hic_svnt_nexus/core/config.py#L257)) | A key in the address, as Tavily offers it, is already impossible with this check |
| **Reload** | Works by replacing an unchangeable snapshot, for settings that own no connection and *do not decide where data is sent* | With one connection for each action, MCP fits the mechanism, but not that rule |
| **Lab** | An experiment is a stream owned by its request. Speech experiments already need no device ([lab.py](../../src/hic_svnt_nexus/backend/routes/lab.py#L169)). Nothing is stored, and the words of a person are left out of a saved result | The pattern fits |
| **Imports of the Lab** | It may import a short list of contracts. [ADR 0007](../adr/0007-lending-devices-to-experiments.md#4-experiments-use-the-normal-device-code-and-nothing-depends-on-them) excludes the harness ([test](../../tests/unit/test_boundaries.py#L259)) | Where the tool contract lives is a decision |
| **Evaluation** | Copies the settings and replaces the parts that must be off ([script](../../scripts/translation_evaluation.py#L254)) | **It would keep a new MCP section.** It has to be turned off there |

## What EXP-019 established

`qwen3.5:9b` in Ollama 0.40.21, with two invented tools. **It measured the model, and not Nexus.**

| Question | Result | What follows |
|---|---|---|
| Does it call a needed tool? | **33 of 60** with a true description of its abilities. The criterion was 9 of 10 | **Not good enough without thinking** |
| Does it call without need? | 0 of 120 | No sign of a problem |
| Does it use one result rightly? | 50 of 50 | The second half of a loop works |
| Two steps that depend on each other | 3 of 3 one after another, 2 of 10 at once | It invents what it does not know yet |
| With thinking | 12 of 12 called and right, but only **two questions** | Promising, and no proof |
| Price of thinking | 2.9 to 4.8 s, two steps 7.1 to 8.9 s. One run used 1500 tokens and gave no answer | Needs a limit, and is critical for voice |
| Empty result | A date was invented in 2 of 2 | An empty result has to say so in words |
| Text before a call | 18 of 250 | Such text is not the answer |

**Calculated for this document from the stored [responses](../learning/experiments/EXP-019/responses.jsonl):**

| Rounds that ended in a call | Median output | Largest | **Over the 80 tokens of voice** |
|---|---:|---:|---:|
| Without thinking | 14 tokens | 69 | 0 of 228 |
| **With thinking** | 85.5 tokens | 305 | **13 of 22** |

**If thinking counts towards the output limit, it does not fit into today's voice policy:** the model would often be cut off before it can call. One run of EXP-019 suggests that it counts, and [question 2](#open-questions) is open.

[EXP-020](../learning/experiments/EXP-020-Date-and-Time-in-the-Prompt.md) belongs beside it: with the moment simply **written into the prompt**, the model stated it rightly in 55 of 56 answers. **For date and time alone, a tool is not the best product.** It is a good first *test* of tools, because the right answer is known.

---

# B. Gaps

## For MCP without a model

| | Gap | Weight |
|---|---|---|
| **M1** | No protocol client, and no configuration for servers | Blocks everything |
| **M2** | The page may neither add a section nor save a remote address | **High: a rule, and not a missing feature** |
| **M3** | Nothing decides which variable with a key may go to which address. A free choice on the page could send the LangSmith key to a foreign server | **High, security** |
| **M4** | `find_secrets` does not know keys of MCP, and is asked only once | High, privacy |
| **M5** | **The SDK writes complete messages to its log at DEBUG,** and errors about invalid answers can quote them. `httpx2` has its own loggers too. Neither is among those that [Nexus silences](../../src/hic_svnt_nexus/inference/client.py#L18) | High, privacy |
| **M6** | **The SDK reads a JSON answer completely, without a limit.** Its limit of 1 MiB is only for event streams. A call has no time limit either, unless one is set | High |
| **M7** | No neutral form of a tool that both the Lab and a later loop can use | High for this milestone |
| **M8** | No way to say *saved*, *reachable* and *permitted* separately | High, honesty |
| **M9** | Two runtimes in one folder have the same servers and permissions, and the second one does not notice a withdrawal | Medium, see [part E](#e-ownership-and-isolation) |
| **M10** | **Saving on the Settings page is one form with drafts, tied to the [identity of the file](../../frontend/js/settings/settings.js#L56).** If the MCP section wrote the same file meanwhile, the next *Save* would report a conflict that nobody caused | Medium. **Avoided by a file of its own** |
| **M11** | **A reload activates [everything that is saved](../../src/hic_svnt_nexus/core/administration.py#L316),** also voice and diagnostics. Enabling a server must not turn on something else by the way | High, honesty and privacy. **Avoided by a file of its own** |
| **M12** | The Lab page knows two kinds of experiments, [with a device or with speech](../../frontend/js/lab/lab.js#L81), and only fixed settings. There are no controls made from a schema | Work, no obstacle |
| **M13** | **A schema is foreign input that our own code executes.** The usual Python library [loads references from the network by default](https://github.com/python-jsonschema/jsonschema/blob/v4.26.0/jsonschema/validators.py), and a `pattern` can keep a processor busy without end, which would block the event loop | **High, security** |
| **M14** | **Git does not ignore `config/mcp.toml` today,** and [the guard of the tests](../../tests/conftest.py#L16) does not protect it. Both name `nexus.toml` only | Easy, but it has to come first |

M5 and M6 were read in the source of the SDK at `v2.4.1`, M10 to M12 and M14 in our code, and M13 in the source of `jsonschema` 4.26.0.

## For agentic execution

G7 to G10 were found [in Milestone 06](milestone-06-prompt-architecture.md#11-moved-to-milestone-08), and are confirmed. **None of these blocks phase 1.**

| | Gap | Weight |
|---|---|---|
| **G7** | The provider contract has no tools: no definitions, no call as an event, no role for a result | Blocks everything |
| **G8** | A run has one `model_call`: in the record, the file, the log, Activity, its export and LangSmith | High |
| **G9** | No limit for several calls in one run | High |
| **G10** | Text before a tool call is already on its way to the browser | Medium. Voice only reads the last event |
| **G11** | **Requests that were `uncertain` or `ambiguous` would reach a model with tools.** [ADR 0010](../adr/0010-composable-routing.md#4-uncertain-requests-may-be-talked-about-and-never-acted-upon) forbids it, and asks for a decision and a test | **High, security** |
| **G12** | The sentence about abilities would be false for a run with tools. With such a sentence, the model called nothing in EXP-019 | High |
| **G13** | Thinking belongs to the profile. Turned on for tools, it would also slow down the router | High, if thinking is needed |
| **G14** | **Between two rounds, another run can take the only place at the model.** The first run then fails with `model_busy`, after its tool was executed | High with Donkey and browser together |
| **G15** | `_measure` takes all messages but the first and last as history. With results of tools, that count is wrong | Low, easy |
| **G16** | `_check_answer` refuses a round without text. A round that only calls a tool has none | Low, easy |
| **G17** | A new failure code without a spoken reply would break a voice turn | Low, if known |
| **G18** | `LLMRouter` has the label *unsupported action*: "Something that must happen outside this conversation". **"Search the web for ..." could get it,** and then ends in the fixed sentence before any tool is offered *(to be measured)* | Medium for search |
| **G19** | Nobody owns `data/` (issue #14) | Blocks tools for files and commands |

**Room in the context, estimated** for a `num_ctx` of 4096, as in EXP-019:

| Part | Tokens |
|---|---:|
| Room for the answer | 1024 |
| Longest history (4000 characters) | about 1000 |
| System prompt and question | about 150 |
| Two small definitions | 354 |
| **Left for all calls and results of a run** | **about 1550** |

One web page does not fit, and neither do the definitions of a large MCP server. **Result budgets are a condition here, and not an optimization.**

---

# C. Phase 1: MCP without a model

## C1. Shape

**PROPOSED, not built.** Everything with a thick arrow works without a model:

```mermaid
flowchart TD
    subgraph page["Frontend"]
        settings["Settings: MCP section"]
        labview["Lab: MCP tool, form from the schema"]
    end
    subgraph backend["Backend, this computer only"]
        mcproutes["Routes for servers"]
        labroute["Route of the Lab"]
    end
    subgraph core["NexusRuntime"]
        admin["Administration of servers"]
        servers["McpServers in integrations/mcp/"]
    end
    contract["Tool contract: definition, call, result"]
    settings ==> mcproutes
    labview ==> labroute
    mcproutes ==> admin
    mcproutes ==> servers
    labroute ==> servers
    admin ==> file[("mcp.toml")]
    servers ==> contract
    servers ==>|"SDK, Streamable HTTP"| remote[("Configured server")]
    loop["Phase 2: loop and ToolRegistry"] -.-> contract
    loop -.-> servers
```

| Part | Owns | Must not know |
|---|---|---|
| `integrations/mcp/` | The SDK, connections, limits, translation into the contract, the last result of each check | Harness engine, routers, inference, HTTP routes, the Lab |
| `core/` | Configuration, composition, lifecycle | The protocol |
| `lab/` | The steps of the experiment, and what it reports | The SDK |
| Backend and page | Access and presentation | Everything about MCP beyond our own API |

**A test will enforce that only `integrations/mcp/` imports the SDK.** The Lab gets the same object from the runtime that a loop will get later. That is what makes it a test of production code.

## C2. Five states, and not one

**A saved server proves nothing.** Five questions with different sources:

| State | Question | Source | Lives | Can be wrong because |
|---|---|---|---|---|
| **Configured** | Is there an entry? | The file | Until removed | It says nothing about the server |
| **Enabled** | May this Nexus contact it at all? | The snapshot of the running Nexus, not only the file | Until it is changed | An entry written by hand is not active before *Activate* |
| **Reachable** | Did it answer? | **An observation with a time** | In memory, until the next check or the end of Nexus | It may be gone a second later |
| **Discovered** | Which tools did it name? | The last complete list, with time and a fingerprint for each tool | In memory | The server may have changed them |
| **Authorized** | May **an agent** use this tool? | A decision of a person, in the file, tied to the fingerprint | Until withdrawn, or until the tool changes | The person did not read it |

- **They are not steps of one ladder.** A tool can stay authorized while its server is away. A reachable server can have no authorized tool.
- **Before each call, two things are checked:** the server is enabled, and the tool still has the definition that was seen or authorized. An agent needs the authorization in addition, and in the Lab a person decides, see [C6](#c6-authorization). *Reachable* is not checked, because only the call itself can tell.
- **Never checked is a state of its own.** After each start, the page says *Not checked since Nexus started*.
- **A failure says which step failed:** key missing, no connection, TLS, refused with 401 or 403, no common protocol version, invalid answer, time limit. A detail from the server is shown as foreign text, and never logged.
- **A key has states of its own,** see below. An available key belongs to *configured*, and says nothing about the service.

**The key and the sign-in are two questions:**

| The page says | It means | Known from |
|---|---|---|
| *No key needed* | `type = "none"` | The file |
| *`TAVILY_API_KEY` is missing in `.env`* | Missing or empty. Nothing is sent, and the server cannot be tested | `.env`, read at that moment. **Not the environment** |
| *`TAVILY_API_KEY` is available in `.env`* | **It has a value. Nothing more** | The same |
| *Refused at 14:32* | The server answered with 401 or 403 | The last contact |
| *Not refused at 14:32* | The server answered, and did not complain | The last contact |
| **Never: *Signed in* or *Key valid*** | A server may accept a contact and check the key only when a tool is called | |

**Tavily is such a case, according to its published source:** it names its tools even without a key, and a wrong key appears only as the text of a failed search. **So discovery does not prove that the key works. Only a successful call does.** The remote server may be stricter, which EXP-022 shows.

| The page may say | Only if |
|---|---|
| *Saved* | The file was written |
| *Enabled* | The running Nexus uses the entry |
| *Answered at 14:32, protocol 2025-11-25* | A check has succeeded |
| *7 tools found at 14:32, 1 permitted for the agent* | The list was complete |
| *Answered at 14:32, but its tools could not be read* | Connecting succeeded, and discovery failed |
| *Permitted for the agent. Nexus has no agentic execution yet* | Phase 1 |
| **Never: *Connected*** | There is no lasting connection |

## C3. The MCP section in Settings

**The rules are approved, see [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md) and the [Settings specification](settings-page.md#13-mcp-servers), which count where this part differs.** Its details are proposed. A panel of its own on the present page, as a separate module `frontend/js/settings/mcp.js`:

| Part | Shows | Actions |
|---|---|---|
| **List of servers** | Name, host, enabled or not, last test with its time, number of tools and of permitted ones | *Add MCP server* |
| **One server** | Address, kind of access, **the name of the variable for the key and whether it has a value,** time limits | *Edit*, *Enable* or *Disable*, *Delete* |
| **Test and discover** | **Two results:** did it answer, with protocol and duration; and which tools it named, with the time. After a failure, the step that failed | One button. Only for an enabled server |
| **One tool** | Name, full description, arguments as a table, the schema as JSON, and the claims of the server, such as *read only*, as claims | *Permit for the agent*, *Withdraw*, *Open in the Lab* |

**Test and discovery are one action with two results.** Both need the same connection, and a list of tools is the better proof. They can still differ: a server may answer and then fail to name its tools.

**PROPOSED configuration,** after Kenneth's form, in `config/mcp.toml`:

```toml
[servers.tavily]
enabled = false                     # The page always begins with false
transport = "streamable-http"       # The only value that is accepted
url = "https://mcp.tavily.com/mcp/"
association = "sha256:..."         # Written by the page: what a person has confirmed
connection_timeout = 5.0            # Until the protocol is agreed
request_timeout = 20.0              # For everything after that, together

[servers.tavily.auth]
type = "bearer"                     # Or "none"
api_key_env = "TAVILY_API_KEY"      # The name, never the key

[servers.tavily.tools]
include = ["tavily_search"]         # Permitted for the agent. Empty or missing: none
active = ["tavily_search"]          # Since 2027-01-01, written by the page. Without it, it does not count
voice = []                          # Those of them that the voice may use too. Only web search

[servers.tavily.tools.fingerprints] # Written by the page
tavily_search = "sha256:..."
```

**One addition to that form: the fingerprints.** Without them, a permission would stay valid after the server gave the tool another meaning. A name in `include` without a fingerprint, such as one written by hand, is shown as *to be confirmed*, and permits nothing yet.

**`include` is about the agent only.** The Lab shows all discovered tools, see [C6](#c6-authorization).

### A file of its own

| Subject | `nexus.toml` today | `mcp.toml`, proposed |
|---|---|---|
| **Where** | `config/`, or `--config` | **Beside the `nexus.toml` that is used.** So a test with its own folder has its own servers, or none |
| **Missing** | Nexus does not start | **Normal: no servers.** The page creates the file, readable only by its owner |
| **Invalid** | Nexus does not start | **Nexus starts, without MCP,** and the page shows the position of the error, without content. A defect in a tool server must not silence the voice |
| **Precedence** | Options, process, `.env`, file, defaults | **File, then defaults. No `NEXUS_...` variables:** otherwise the page could show and save something that does not apply. An `[mcp]` section in `nexus.toml` is an error, so there is one source |
| **The key** | Process before `.env`; set but empty counts as missing | **`.env` only.** The environment of the process is not asked |
| **Identity** | Hash of the file | A hash of its own. A change of one file is no conflict in the other |
| **Backup** | `nexus.toml.bak`, one | `mcp.toml.bak`, one. It holds earlier permissions, and is never read by Nexus |
| **Activation** | *Reload*, or restart | **By itself, see below** |
| **Example** | `nexus.example.toml` | `mcp.example.toml`, with Tavily disabled, and checked by a test |
| **Git and tests** | Ignored, and protected | **Both have to be extended first** (M14) |

**Activation:**

- **A change on the page is saved and active in one step,** or neither. A snapshot is replaced as a whole. An action that is running keeps the one with which it began, unless its server was disabled or removed: then it is cancelled.
- **A change by an editor needs *Activate*** in the MCP section, after the same checks. **New and changed associations of name, address, access and variable are shown and have to be confirmed,** which withdraws the permissions. See [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md#an-association-is-confirmed-also-after-a-change-by-hand).
- **Before each contact, Nexus compares the file with its snapshot.** If they differ, it contacts nobody, and says *The file has changed. Activate it first.* So a withdrawal in one Nexus also stops a second one, before its next contact.
- *Save* and *Reload* of the Settings page never touch MCP, and the other way round.

**Secrets:**

- The filter for the diagnostics gets the keys of MCP too. **It is renewed whenever a key is read for a contact,** and not only after a change: `.env` can change without `mcp.toml`. Earlier keys stay known until Nexus ends.
- Errors, logs and answers of the API name the server and the reason. **They name the variable only on the page,** as somebody may enter a key in place of its name. The form of a name, capital letters, digits and `_`, refuses most keys, and a refused value is not repeated.

### What can be reused

| Present part | Reuse | What changes |
|---|---|---|
| Reading, hash, copy, backup and replacing in [`administration.py`](../../src/hic_svnt_nexus/core/config_files.py#L39) | **Yes, moved to one small module** that both files use | It copies the rights of the file that is there. For the first save it has to set them |
| [`_edit`](../../src/hic_svnt_nexus/core/administration.py#L766): change with comments kept, then compare the values | The principle, and its library | It knows paths of single settings. Servers are whole tables |
| Models that refuse unknown entries, and [errors without values](../../src/hic_svnt_nexus/core/config.py#L94) | **Completely** | |
| [`EnvVarName`](../../src/hic_svnt_nexus/core/config.py#L76), refusal of `NEXUS_...`, and [reading of `.env`](../../src/hic_svnt_nexus/core/config.py#L850) | **Yes** | The present function for keys asks the process first, so MCP needs one that does not. And the rules of A3 |
| Checks for our own page and for this computer | **Completely** | |
| `SettingsAdministration` | **No.** It would get a second file, a second snapshot and different rules | A small class of its own, with its own lock. A test of a server does not hold it |
| Loading with Pydantic's settings sources | **No,** because there are no variables or options to combine | `tomllib` and a model |

**This is no framework:** one module for safe writing, one for the servers. A third file is not prepared.

### Rules for an entry

| Subject | Rule |
|---|---|
| **Name** | Chosen by us, small letters, digits and single `_`. It becomes the prefix of its tools, and cannot be changed later. The name that a server gives itself is only shown |
| **Transport** | `streamable-http`. The page shows it, and offers no choice |
| **Address** | HTTPS. Plain HTTP only on this computer, for tests. No credentials, query or fragment |
| **New server** | **Always begins disabled and without permitted tools.** Saving contacts nobody |
| **Editing** | Time limits change in place |
| **Changed address, access or variable** | **The same save disables the server, withdraws all permissions and forgets its tools.** The page says so before. So no permission or key moves to another host unnoticed |
| **Key** | The page never accepts one. Which names it accepts is A3. The key is read when needed, so a new one works without a restart |
| **Key and origin** | With `bearer`, enabling names the variable and the origin that will get it, and asks. **A redirect to another origin gets nothing** |
| **Headers** | **None can be set.** With a key, Tavily needs none, and a field for them would invite somebody to enter a key |
| **Deleting** | Removes the entry and its permissions. The key in `.env` stays, and the page says so |
| **stdio** | **There is no field for a command.** An entry with one is invalid, and not ignored |

### Design reference

**The [mockups](../milestone-08-mcp-frontend-mockups.html) by Kenneth are a reference, and no specification.** Where they differ from this document, this document applies until somebody decides otherwise. They are one page without outside content, and send nothing.

| Taken over | Differs, and why |
|---|---|
| One card for each server: name, transport, address, switch, key, number of tools | *Reachable* gets a time, because it is an observation |
| **Tools with a mark for *Agent access* in the same card** | *Credentials: Configured* becomes *`TAVILY_API_KEY` is available*, because the mark could be read as valid |
| *Add MCP server* below the list | Names and number of tools come from the server. Its own names are shown beside a title |
| Lab: server and tool side by side, arguments, **the generated JSON always visible,** *Execute tool*, results | *Ready* for a server is none of the five states. The Lab shows the reason if it cannot be used |
| Tiles for *Duration* and results | ***Results returned* cannot be counted in general,** because Tavily's published source sends one text. The tile shows the size, and the number of addresses |
| | *Maximum results* 3, 5 or 10 becomes a field for numbers. **3 would be refused:** the published schema begins at 5 |

Not in the mockups, and needed: *Edit*, *Delete*, *Test and discover*, *Activate*, the form for a server, the state of the file, *Stop*, the JSON editor, errors, and small screens. The present look of Nexus and its shared styles apply.

## C4. The smallest shared contract

**Question:** what must be fixed now, so that MCP does not become incompatible with a later `ToolRegistry`?

**PROPOSED,** using only the standard library:

```python
@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str  # Unique in Nexus, such as "tavily__tavily_search"
    description: str  # Foreign text if the tool is foreign
    input_schema: Mapping[str, object]  # As received, not simplified


@dataclass(frozen=True, slots=True)
class ToolResult:
    text: str
    is_error: bool = False  # The tool ran, and says that it failed
    structured: Mapping[str, object] | None = None
    omitted: tuple[str, ...] = ()  # Kinds of content that are not text, such as "image"
    truncated: bool = False
    raw: Mapping[str, object] | None = None  # The whole answer. For inspection, never for a model
    timings: Mapping[str, float] = field(default_factory=dict)  # Such as connect, compare, call


class ToolError(Exception):
    code: ToolErrorCode  # Nexus has no result


class Tool(Protocol):
    @property
    def definition(self) -> ToolDefinition: ...
    async def execute(self, arguments: Mapping[str, object]) -> ToolResult: ...
```

| Fixed now, because it is expensive to change later | Why |
|---|---|
| The schema is passed on unchanged | A simplified one would lose what a server demands |
| **A result with an error is not a failure of the call** | The model should see the first, and the second concerns Nexus. MCP makes the same distinction |
| **`outcome_unknown` is an error code of its own** | After a lost answer, the tool may have run. Nobody may repeat it blindly |
| **`raw` and `timings` are optional** | The Lab has to show both, and must not have a second way to the server. A native tool leaves them empty. `raw` is what the SDK read, and not the bytes of the network |
| `execute` can be cancelled, and has a limit outside | So it fits a run and a request of the Lab |
| Nothing in it mentions MCP, a model or a run | So a native tool and a direct HTTP adapter fit too |

**Error codes, proposed:** `invalid_arguments`, `disabled`, `not_authorized`, `definition_changed`, `unavailable`, `unauthenticated`, `timeout`, `too_large`, `invalid_response`, `outcome_unknown`.

**Left open on purpose, for phase 2:** the registry, the effect of a tool, budgets for a model, ids of calls, events of a run, records, and several calls at once.

**How it is shown to be neutral:** a second, invented tool that has nothing to do with MCP passes the same tests and the same experiment code. It stays in the tests, and is no product function.

**Where does it live?**

| Option | For | Against |
|---|---|---|
| **A. `harness/tools/`, one module** | The harness may import only itself, so a loop can use it later without a move | **The Lab may not import the harness today.** Its list would get exactly this one module, which changes ADR 0007 |
| B. A neutral package | No change for the Lab | The strict rule of the harness needs an exception instead |
| C. The Lab gets its own type | No rule changes | Two forms of the same thing, and so not the production path |

**Recommended: A.** The reason for the rule stays true: the Lab still gets no engine, router or provider.

## C5. Connection and discovery

| | One connection for each action | One lasting connection |
|---|---|---|
| **How** | Open, ask, close, in the task of the request | A supervised task of the runtime for each server |
| **For** | No state, no reconnecting, no task. Fulfils the rule of the SDK that a client is closed by the task that opened it. A change of the configuration replaces nothing that is in use | Faster for many calls |
| **Against** | Each action pays for the connection: with a server of the present protocol one request more, with an older one the handshake too | Reconnecting, supervision, a stop in the right order, and a server that learns of every start |

**Recommended: one for each action.** Its price is measured in the first experiment. If it is too high for a loop, the inside of `integrations/mcp/` changes, and the contract does not.

**No server is contacted at the start of Nexus.** Only a person causes a contact: *Test and discover*, or a call in the Lab. This also protects evaluations and scripts.

| Step of *Test and discover* | Limit |
|---|---|
| 1. Take the snapshot, and check that the server is enabled | |
| 2. Read the key, if there is one | |
| 3. Connect. The SDK asks for the newest protocol, and falls back to the old handshake | One deadline for everything |
| 4. Ask for tools, page after page | Number of pages and tools |
| 5. Check each definition: name, length, depth and size of the schema, no control characters, no references to the network | A bad one is left out and shown, and does not spoil the others |
| 6. Replace the old list at once, with the time | An incomplete list replaces nothing |

**What leaves the house in this step:** the address of this network, the name and version of the client, and the key if configured. **No words of a user.**

**The HTTP client is our own,** given to the SDK: no proxies from the environment, no cookies, a limit for the size of any answer (M6), and silent loggers (M5). **It adds the key itself, after it has compared the origin of each request with the configured one,** so the SDK never has the key. The SDK follows redirects only within the origin too, which is a second layer.

### The protocol

The current revision is [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28). Verified there:

| Subject | Rule | Meaning for Nexus |
|---|---|---|
| **Connection** | No handshake and no session. Each request names its version | Fits one connection for each action |
| **Older servers** | Up to 2025-11-25 they need `initialize`, and may keep a session | The client has to master both. **Tavily's page still describes that session** |
| **Cancellation** | Closing the stream of an answer | Fits our cancellation |
| **Lost answer** | The tool may have run already | `outcome_unknown` |
| **Annotations** | Such as *read only*: **not to be trusted,** unless the server is | Shown as a claim of the server |
| **Schemas** | JSON Schema 2020-12. References to the network must not be followed on their own | A real validator, with limits |
| **Names** | Up to 128 characters, unique only within a server | Our prefix |
| **Questions from the server** | A tool may ask for more input | Not supported. The call ends with an error |

### Which client

| | Official SDK `mcp` 2.4.1 | SDK 1.30.0 | FastMCP 4.2.12 | Own implementation |
|---|---|---|---|---|
| **Protocol** | Present and older | Not checked for the present one | Not checked | We would write both generations |
| **License** | MIT | MIT | Apache 2.0 | |
| **New packages** | **14, checked with `uv lock` in a copy,** the SDK included. No version of ours changes. Among them `jsonschema`, which we need anyway, and `cryptography`, `cffi` and `rpds-py`, which contain compiled code, and `pywin32` only on Windows. `httpx2` and OpenTelemetry API are in our lockfile already, but only for LangSmith | Not resolved | Not resolved | None |
| **Support** | Active, with a [policy for stable interfaces](https://github.com/modelcontextprotocol/python-sdk/blob/main/VERSIONING.md) | Only critical fixes | Active | Ours alone |
| **Tests** | A server in the same process, without network | Not checked | Not checked | Ours |

**Recommended: the official SDK, version 2.** The protocol has just changed deeply, and real servers of both generations exist. Writing that ourselves is no simplification. **Price:** a second HTTP library, server parts that we do not use, and code for OAuth that stays off. The compiled packages exist for the Raspberry Pi with 64-bit Linux.

## C6. Authorization

**Three separate decisions of a person,** and none implies the next:

| | Permits | Where | Default |
|---|---|---|---|
| **1. Enable the server** | Contact, and the key if there is one | Settings | Off |
| **2. Send these arguments** | **One call by hand** | Lab, for each call | Never remembered |
| **3. Permit a tool for the agent** | Calls of exactly this definition, by a model, from phase 2 on | Settings, beside the full description and schema | None |

**Does the Lab need a stored permission for each tool?** The second version proposed one. **Now recommended: no.**

| | Stored permission for the Lab | The person who presses *Execute tool* decides |
|---|---|---|
| **Protects from** | A tool that was changed after it was seen | The same, if the call names the definition that the page showed |
| **Price** | One more step between discovering and trying a tool, which teaches people to permit without reading | None |
| **What remains** | | A program on this computer can call any tool of an enabled server, see [H](#security-in-phase-1) |

- **The Lab sends the fingerprint of the definition that it showed.** If the server has another one now, nothing is called, and the page shows the new definition.
- **A call by hand never permits anything for a model,** and the other way round.
- **A changed description or schema withdraws the permission of the agent** in effect: the fingerprint does not fit any more. The page says *changed*, and cannot show the old text, because it is not stored.
- **Selecting tools for the agent is possible in phase 1, and has no effect there.** The page says so. **Turning on agentic execution later has a switch of its own,** and shows the permitted tools again before it. So an old selection cannot come to life unnoticed.
- **New tools are never permitted by themselves.** There are no patterns such as `read_*`.

**Paid use.** With a key, calls can cost something, and Nexus cannot know how much. **What the [prices](https://docs.tavily.com/documentation/api-credits) say:** 1000 credits each month are free, without a credit card. Beyond them, only an account with *pay as you go* or a paid plan is charged.

| Tool of Tavily | Credits for one call |
|---|---|
| Search | 1, or 2 if *advanced* |
| Extract | 1 or 2 for 5 pages |
| Crawl, map | By the number of pages |
| **Research** | **4 to 110 with the small model, 15 to 250 with the large one.** One call can use a quarter of a month |

| Means | Effect | When |
|---|---|---|
| **An account without *pay as you go* and without a payment method** | **The only limit that is really enforced,** at the service. Kenneth sets it up and confirms it | Before the first contact with the key |
| One call for each press of *Execute tool*, and no repetition by Nexus | No cost by accident | 08.5 |
| *This may cost something* beside the button, if the server has a key | Honest, without inventing a price | 08.5 |
| EXP-022 uses only the search, with *basic*, and at most 30 calls | At most 30 credits | 08.5 |
| Fixed arguments for a tool, and a highest number of calls | Needed as soon as a model calls | Phase 2, B12 |

## C7. The experiment in the Lab

**Implemented with 08.5:** *MCP tool*, a third kind beside devices and speech. The steps are in [`lab/tools.py`](../../src/hic_svnt_nexus/lab/tools.py), which knows only the tool contract, and the route takes the tool from `McpServers`. No other experiment is needed for a tool of another origin.

1. **Choose a server.** Disabled ones are listed with the reason. If its tools are not known yet, the page offers *Test and discover*, which is the same action as in Settings.
2. **Choose a tool.** Its description, its schema and the claims of the server are shown.
3. **Enter the arguments,** in controls made from the schema, or as JSON.
4. **Execute.** Beside the button stand the host, the exact arguments as JSON, and *This leaves your computer*. The button names the host, and sends once.
5. **Inspect** the result, the raw JSON, the addresses in it, the durations and errors.
6. ***Stop*** ends a call that is still running.

```mermaid
sequenceDiagram
    participant P as Lab page
    participant R as Lab route
    participant S as McpServers
    participant X as Server
    P->>R: server, tool, fingerprint, arguments
    R->>R: own page, this computer, JSON
    R->>S: the tool with this fingerprint
    S-->>R: Tool, or the reason for a refusal
    R->>S: execute(arguments)
    S->>S: check arguments against the schema
    S->>X: connect, compare the definition, call
    X-->>S: result
    S-->>R: ToolResult, limited in size
    R-->>P: events, always with a last one
```

**Comparing the definition costs one more request for each call,** and closes the gap between looking and calling. Its price is measured too. For a loop, one comparison for each run may be enough, which phase 2 decides.

### Controls made from a schema

**What was compared:** the keywords in the [published schemas of Tavily](https://github.com/tavily-ai/tavily-mcp/blob/96c25be5ff34aaaa80eab1fdb3e16128b818389c/src/index.ts). The remote server may differ.

| Tool | What its schema uses | Form? |
|---|---|---|
| `tavily_search` | 15 arguments: text, choices, yes or no, a number with limits, lists of texts | **Yes** |
| `tavily_extract`, `tavily_crawl`, `tavily_map`, `tavily_research` | The same kinds, and whole numbers | **Yes** |
| *The remote server, as Kenneth discovered it on 2026-12-31* | **It does differ:** 5 tools, without `tavily_feedback`. 16 of 17 arguments of the search are *a type or `null`*, and no smallest or largest number of results is given | **Yes,** since such arguments get the control of their type. One list of objects of `tavily_research` stays JSON |
| `tavily_feedback` | `anyOf` for the whole, several types for one argument, lists of objects | **No: JSON** |

**The supported part,** in [`schema-form.js`](../../frontend/js/lab/schema-form.js):

| In the schema | Control |
|---|---|
| Text | Field for text. **Enter never makes a call;** Shift and Enter begin a new line |
| Text with `enum` | Choice, beginning with *Server default*, which sends nothing |
| `boolean` | **Choice of *Server default*, *Yes*, *No*.** A box could not tell *no* from *not set* |
| `integer`, `number`, with smallest and largest value | Field for numbers |
| List of texts, also with `enum` | One line for each, or several choices |
| `title`, `description`, `default`, `required` | Name, explanation, hint, and a mark |
| **One of these, or `null`:** `anyOf` or `oneOf` with exactly one other type, or `type` with two | **The control of that type.** An explicit `null` is possible in the JSON editor |
| **Arguments that are not required** | **Folded together,** with their number and how many are set. Open if none is required |
| **Another kind of argument:** objects, lists of objects, several types, `const` | **A small JSON field for this argument only** |
| **For the whole:** `anyOf`, `oneOf`, `allOf`, `not`, `if`, `$ref`, or no description of its arguments | **The JSON editor for everything,** with the reason |

| Rule | Why |
|---|---|
| **What is not set is not sent.** A default of the server is shown as a hint, and not filled in | The server knows its defaults. Tavily has `""` as the default of a date, which looks like a value |
| **The form and the JSON editor show the same arguments.** From the form to JSON always works. Back only if the form can show everything; otherwise the page says why | Nobody loses input |
| **Unknown keywords do not stop the form,** if they stand beside a known type. They are listed as *not shown here* | The backend and the server check them |
| **An empty text or an empty list is sent only from the JSON editor** | In a control, empty means *not set* |
| **The arguments go to Nexus as the text that is shown,** and not as numbers of JavaScript | It would silently change a whole number above 2⁵³ |
| **The page never decides whether arguments are valid.** It helps with required fields and limits | One place decides |

**The backend checks before anything is sent,** in `integrations/mcp/`, with `jsonschema`:

- **Errors name the argument and the rule,** and not the value. The messages of the library quote values, so they are not used.
- **No reference is loaded from anywhere.** An own, empty registry has to be given, because the library would load them (M13).
- **`pattern` is not evaluated by Nexus.** The page says that only the server checks it. Alternative: another engine for patterns, which would be a new dependency for a rare case.
- Size, depth and number of elements of schema and arguments are limited.

### The result

| Part | Content | Rule |
|---|---|---|
| **Outcome** | `passed` if a valid result came. An `is_error` of the tool is `failed`. No result is `error`, with the code | **The code says whether the tool may have run.** The step is not shown here, but in the last contact of the server |
| **Durations** | Connection, comparison, call and total. Without a result only the total | Measured, and not taken from the server |
| **Text** | As received | Text only: no HTML, no Markdown, no pictures |
| **Structured result** | As indented JSON, if the server sent one | Otherwise *This tool sent only text* |
| **Addresses** | Each `http` and `https` address in text and data, once, with its host visible | **Called *addresses in the result*, and not *sources*,** because Nexus cannot know what they are. Nothing is loaded. A link opens only by a click, in a new tab, without telling where it was |
| **Raw JSON** | The whole answer, with a button to copy it | Up to 2 MiB, never cut: a larger answer is refused as `too_large`. Only the text above it is cut, after 200 000 characters, and says so. **Hidden characters are made visible,** and copying keeps the original |

**A finding about Tavily:** its [published source](https://github.com/tavily-ai/tavily-mcp/blob/96c25be5ff34aaaa80eab1fdb3e16128b818389c/src/format-results.ts) returns **one text, and no structured result.** Titles and addresses are lines such as `URL: ...`. So the structured part may stay empty, and the general search for addresses still finds them. **A parser only for Tavily is not proposed.** EXP-022 shows whether the remote server does the same.

| Subject | Rule |
|---|---|
| **What is tested** | The production path: configuration, connection, check, call, translation. No short cut for the Lab |
| **Storage** | **None,** as for all experiments. *Save result* has the arguments and the complete result since 2026-12-31, by decision of Kenneth. Before, it left them out. Copying the raw JSON is a deliberate act |
| **Log** | Server, tool, duration, size and outcome. No arguments, no result, no text of the server |
| **Activity** | No record, because no request was answered. This is the present rule of the Lab |
| ***Stop*, closed page** | Closes the connection. The page says: *The service may have done and counted it already* |
| **Time limit** | One for the whole call, from the entry of the server. The same uncertainty is stated |

## C8. Tavily as the first server

**Verified on its pages and in its published source on 2026-12-31.** Its MCP server was not used, see [Not done](#not-done).

| Subject | Finding | Consequence |
|---|---|---|
| **Address** | `https://mcp.tavily.com/mcp/`, Streamable HTTP | Fits |
| **[Without a key](https://docs.tavily.com/documentation/keyless.md)** | A header selects free access with a limit that is not stated. Search and extract only | **Not used,** by decision of Kenneth. See [A11](#a11-tavily-with-or-without-a-key) |
| **With a key** | As `Authorization`, in the address, or by OAuth | **Chosen: as `Authorization`.** The second is refused by our check, the third is out of scope |
| **Tools** | The page names five. The [published source](https://github.com/tavily-ai/tavily-mcp) has a sixth, `tavily_feedback`. The page about free access writes `tavily-search`, the source `tavily_search` | **Nobody should enter names from a document.** Discovery decides, and new tools are never permitted by themselves |
| **Result** | One text without structure, according to the published source | See [the result](#the-result) |
| **Schema of the search** | 14 optional arguments beside `query`. At least 5 results | `include_raw_content` can return whole pages: the size limit is needed |
| **At the limit** | Answers with *natural-language instructions telling your agent ... how to continue* | A service that writes instructions into results on purpose. A good first example of foreign text |
| **Session** | Its page describes a session number that connects the calls of one session | With one connection for each action, calls are not connected by it |
| **[Privacy](https://www.tavily.com/privacy)** | May use parts of queries to improve its answers, and passes some on to other search indexes | **Use invented, harmless queries in the experiment** |
| **Price** | 1000 credits free each month, a basic search costs 1 | See [paid use](#c6-authorization) |

**[EXP-022](../learning/experiments/EXP-022-MCP-Tavily.md), planned.** Ten calls by Kenneth on 2026-12-31 are recorded there as **preliminary evidence.** They answer none of these questions completely, and change nothing in this plan. Questions, with criteria set before:

1. Which protocol version is negotiated, and does the fallback work?
2. What do connection, discovery, comparison and call cost in time?
3. Which tools and schemas does it name, and do they pass our checks?
4. How large are results, and how much of them would fit into the [room of our model](#b-gaps)?
5. Does each failure lead to the right code? Tested mostly against a server of our own.
6. Is the text useful for a person, in English, Italian and Spanish?
7. What happens with a missing, a wrong and a right key? At which step is a wrong one noticed?
8. Do the generated controls fit the real schemas, and is there a structured result?
9. Does somebody reach the first objective with the page alone, once the key is in `.env`?

**It decides about the integration, and not about the search service.** For that, the alternatives were compared:

| | [SearXNG](https://docs.searxng.org/dev/search_api.html) | [Brave](https://api-dashboard.search.brave.com/documentation/pricing) | [Tavily](https://docs.tavily.com/documentation/api-credits) | [Exa](https://exa.ai/pricing) | [Ollama](https://docs.ollama.com/capabilities/web-search) |
|---|---|---|---|---|---|
| **Kind** | Own server that asks other engines | Own index | Search for models | Search for models | Hosted service |
| **Price** | None, but work | $5 for 1000, with $5 free each month | See above. Then $0.008 | From $4 for 1000, with $10 free each month | Not on the page |
| **Card needed** | No | **Yes** | No | No | Not checked |
| **Words of the user** | Go to the engines behind it | Kept up to **90 days** | See above | **Used to train its models** | Not checked |

**Native, direct or MCP?** The contract allows all three. For one single service, a direct adapter would be smaller. MCP was chosen because it opens many services through one path.

## C9. OpenClaw as a reference

**Read on 2026-12-31:** the pages about [connecting servers](https://docs.openclaw.ai/tools/mcp) and [the registry](https://docs.openclaw.ai/cli/mcp/registry), and the source of [`mcp-config.ts`](https://github.com/openclaw/openclaw/blob/f3ac06b5e1d942ba5746561df58cc8813c3b47cb/src/config/mcp-config.ts) and [`mcp-cli-probe.ts`](https://github.com/openclaw/openclaw/blob/f3ac06b5e1d942ba5746561df58cc8813c3b47cb/src/cli/mcp-cli-probe.ts). MIT license. **No code is taken, and nothing was executed.**

| Subject | OpenClaw today | Nexus, proposed |
|---|---|---|
| **Saved and reachable** | Kept apart. *Saving a server does not check that it works*, and a saved sign-in *does not prove that the server is reachable* | **Adopted,** and extended to five states |
| **Writing the entry** | Reads, changes one server, checks the whole configuration, and replaces the file only if it is still the one that was read | **Adopted.** Our `_save` already does this |
| **Test through the production parts** | The test builds the same kind of runtime that agents use, reads its catalog, and disposes of it, also after a failure | **Adopted,** for test and Lab |
| **A disabled server stays saved** | Yes | **Adopted** |
| **Keys** | Hidden when shown, and restored when saved again. Its manual advises references instead of values | **Simpler:** the page never gets or accepts one |
| **Where a server is tested** | In the terminal. **Not possible while its gateway runs** | **On the page, in the running Nexus** |
| **Test when adding** | Its command tests first, and does not save after a failure. Its page saves without a test | Saving never contacts anybody. Testing is a second step |
| **Tools for agents** | **All tools, unless a filter excludes some.** Patterns are possible | **The opposite: none, unless selected,** by full name and tied to the definition |
| **Approval** | *Allow Always* is valid for any arguments. Its automatic mode for Codex uses the claims of the server | Claims decide nothing. The rule for arguments belongs to phase 2, B7 |
| **Connections** | Stay open for a session | One for each action, see [C5](#c5-connection-and-discovery) |
| **Transports** | stdio, SSE and Streamable HTTP. A command can be entered on its page | Only Streamable HTTP |
| **Also has** | OAuth, commands, interactive views of servers, instructions of servers for the agent, and it is an MCP server itself | Not in this milestone |

**What it confirms:** registration, discovery, connection and offering tools to an agent are four things, and a real product separates them. **What it does not prove:** that our choice of one connection for each action is right. That is measured in EXP-022.

---

# D. Phase 2: agentic execution

**Nothing here has to be decided for phase 1.** The findings of the first version stay valid.

## D1. Reliability of the model, and correctness of the harness

**Two different questions. One must never be used as evidence for the other.**

| | Correctness of the harness | Reliability of the model |
|---|---|---|
| **Question** | Does Nexus do the right thing, **whatever** the model does? | Does **this** model ask for the right tool, with the right arguments, and use the result? |
| **Belongs to** | Our code | A model, its version, its settings, a prompt and a set of tools |
| **Shown by** | Deterministic tests with a scripted provider. Each must pass, always | Repeated runs with the real model. A rate, with a threshold set before |
| **If it fails** | A defect. It is corrected | A finding. Another model, thinking, wording, or no agentic execution |
| **Gate for** | Merging the code | **Enabling** it |
| **Known today** | Nothing is built | 33 of 60 needed calls without thinking |

- **A bad model does not make the loop wrong,** and a good model does not prove its limits: in EXP-019, no invalid call ever occurred, so that evidence says nothing about how invalid calls are handled.
- **So the loop may be built and accepted while the model is not good enough.** It then stays off.
- **The investigation comes after the loop, and before enabling,** by the changed [order](#order). If it shows that thinking is needed, the contract gets optional parts for it.

## D2. The loop

| | A. Extend the conversation branch | B. A separate agent engine | C. A framework |
|---|---|---|---|
| **What** | `AgentEngine` stays the only way in. Where it makes one `ModelCall` today, a bounded loop makes several | A second engine beside it, chosen by the caller or the router | Such as Pydantic AI |
| **For** | Lease, commit, cancellation, failures and records stay in one place. Without tools, the loop makes one round, which is today's behavior | The proven path is not touched | Loop and MCP client exist already |
| **Against** | Changes the most sensitive code. Needs exact tests for today's behavior | Copies all of that, and contradicts *one harness*, the result of Milestone 07 | Brings its own provider and message types, and further dependencies. Replaces what is tested. [ADR 0002](../adr/0002-harness-execution-architecture.md) decided against it |

**Recommended: A,** with the loop as its own component in the empty `harness/loop.py`. The engine still decides who may converse, and commits. The loop only makes rounds, and knows neither lease nor conversation.

**PROPOSED, not built:**

```mermaid
flowchart TD
    route["_route, as today"] --> kind{"Result"}
    kind -->|SkillCall| skill["Skill, as today"]
    kind -->|no_match| offer["Offer the tools of this run"]
    kind -->|"uncertain, ambiguous"| none["Offer no tools"]
    offer --> round["One ModelCall with messages and definitions"]
    none --> round
    round --> calls{"Did it call a tool?"}
    calls -->|no| answer["This text is the answer"]
    calls -->|yes| check["Find the tool, check arguments and permission"]
    check -->|valid| run["Execute with a time limit"]
    check -->|invalid| err["Error in words"]
    run --> budget["Shorten to the budget, mark as data"]
    budget --> append["Append the call and its result"]
    err --> append
    append --> limit{"Rounds, calls and time left?"}
    limit -->|yes| round
    limit -->|"no, but time for an answer"| last["Last round without tools"]
    last --> answer
    answer --> commit["lease.commit, as today"]
    skill --> commit
```

**PROPOSED, one run with one tool:**

```mermaid
sequenceDiagram
    participant C as Caller
    participant E as AgentEngine
    participant L as Loop
    participant M as Provider
    participant T as ToolRegistry
    C->>E: open_run(RunRequest)
    E->>E: route: no_match
    E->>L: messages, tools, limits
    L->>M: round 1
    M-->>L: tool call
    L-->>C: ToolStarted
    L->>T: execute(name, arguments)
    T-->>L: result or error in words
    L-->>C: ToolFinished
    L->>M: round 2, with call and result
    M-->>C: AnswerDelta, through loop and engine
    M-->>L: finished, no call
    L-->>E: final answer
    E->>E: commit
    E-->>C: RunCompleted
```

### Changes to the contracts

| Contract | Proposed change | ADR |
|---|---|---|
| `InferenceRequest` | Optional tool definitions: name, description, JSON schema. The last message may be a result | 0004 |
| `Message` | The assistant may have calls; a new role for results. **Thinking is kept as an opaque part within the run,** because Ollama asks to [return it](https://docs.ollama.com/capabilities/tool-calling) with the calls. It is never shown or recorded | 0004 |
| `InferenceEvent` | A new event for one complete call, with id, name and arguments. **All calls of an answer are represented, beside its text,** and each needs a result: [ADR 0016](../adr/0016-tool-calls-and-bounded-agentic-execution.md#no-call-is-lost-silently) | 0004 |
| `GenerationOptions` | Thinking for each request, if [B2](#can-wait-until-the-agentic-phase) says so | 0004 |
| `RunEvent` | `ToolStarted` and `ToolFinished`, with name, duration and outcome, and without content | 0001, 0002 |
| `RunContext`, `Turn` | **None.** Only the last answer is committed | |

A provider that cannot do tools must refuse such a request, as it does for `answer_schema`.

### Rules of the loop

| Question | Recommended | Alternative |
|---|---|---|
| **When does it end?** | A round without a call. **`done_reason` is no sign:** it was `stop` in both cases | |
| **Limits** | At first 3 rounds with tools and 3 calls. *To be confirmed by the experiment; the largest run of EXP-019 had 3 model calls* | Course: 25 rounds, for coding tasks |
| **At the limit** | One last round without tools, if time is left. The course does the same | End with a failure |
| **Time** | One deadline for the run, in addition to that of each call. For voice it has to leave room for speech | Only the sum of the single limits |
| **Several calls at once** | **Open, part of B5.** Whatever is not executed gets a result that says so, and an own outcome in the records: [ADR 0016](../adr/0016-tool-calls-and-bounded-agentic-execution.md#no-call-is-lost-silently). One idea is to execute the first one only. EXP-019 is no reason for it: its second calls [depended on the first](../adr/0016-tool-calls-and-bounded-agentic-execution.md#dependent-calls-are-not-parallel-calls) | All, one after another; or at once |
| **A repeated, identical call** | Not executed again. Counts towards the limit | |
| **An error** | Goes to the model in fixed words. The run continues | The run fails |
| **Retry by Nexus** | None | |
| **Text before a call** | It is streamed as today. The page empties the draft at `tool_started`. No new event, and the first text is not delayed | Hold back all text until the round ends, which would end streaming |
| **Failure codes** | No new ones. `timeout` and the `model_...` codes are enough (G17) | |
| **Place at the model (G14)** | **Open.** Hold it for the whole run, or wait briefly between rounds. Both change ADR 0004 | Accept the failure |
| **Cancellation** | As today: the tool runs in the task of the run, so it is cancelled with it. **It may have had its effect already** | |

**A consequence to accept:** results are not part of the conversation. For "and tomorrow?", the model sees its earlier answer, and not the data behind it.

## D3. Tools and their registry

| | Skill | Tool |
|---|---|---|
| Chosen by | The router, before the run acts | The model, during the run |
| Gives | The final answer, in the right language, also for the voice | Data for the model |
| Calls for each run | One | Several, up to a limit |
| Can work without a model | Yes | No |
| Ends the run | Yes | No |

| Option | For | Against |
|---|---|---|
| **A. Own `ToolRegistry`** | Clear meaning. Registering a skill never gives the model a new ability | A second, similar class |
| B. Every skill is also a tool | One registry | A tool would return *Sono le 14:42*, and the model would have to read a sentence. An ability would be granted by accident |
| C. Offer selected skills through an adapter | Reuse | Possible later on top of A, if a real case appears |

**Recommended: A.** Skill and tool share the logic beneath them, such as [`LocalClock`](../../src/hic_svnt_nexus/skills/datetime/clock.py#L11), and not their interface.

**Contract.** `ToolDefinition` and `Tool` come from the [MCP phase](#c4-the-smallest-shared-contract). This phase adds what only a loop needs, such as the `effect`:

| Added in this phase | Why not earlier |
|---|---|
| `effect`: `reads`, `sends_outside` or `changes`, declared by Nexus and never by a server | In the Lab, a person decides about each call |
| Budget for the length of a result | It depends on the context of the model |
| Permission for each run | There is no run in the Lab |
| `ToolRegistry`: which tools exist, in which order, and dispatch | The Lab names one tool, and needs no choice |

| Step | Who | If it fails |
|---|---|---|
| 1. Find the name among the tools **offered in this run** | Loop | *Unknown tool.* The invented name is not recorded |
| 2. Check arguments against the schema | The tool. The harness has no JSON schema library, and may import none | *Invalid arguments*, with the field |
| 3. Permission: `effect` against what this run may do | Loop | *Not permitted* |
| 4. Execute with its own time limit | Loop | *Took too long*, or *failed*. Details only in the log, without content |
| 5. Check the type of the result | Loop | *Failed* |
| 6. Shorten to the budget, and say so in the text | Loop | |
| 7. An empty result becomes *No result was found* | Loop | |

- **Registration:** native tools at the start, in `NexusRuntime`, like skills. Tools of MCP come from the snapshot of the servers, which **a run takes once, at its beginning.** So a change never affects the tools of a run in progress. A double name is an error.
- **Order:** native tools first, then those of MCP by name. The definitions stand at the beginning of the prompt, and any change makes the cache useless.
- **Ids:** the id of the service connects call and result for the model. Nexus gives its own one for the records.
- **Off by default,** and each tool is enabled by name.
- **Fail closed:** in this milestone, a tool with `changes` cannot be registered at all.
- **Abilities (G12):** the sentence is built from the tools of the run. A run without tools keeps today's sentence.

**First tool, to be investigated in 08.9:** one tool for date and time, with an optional time zone and an optional offset in days. It is deterministic, local and free, returns ISO time, weekday and zone, and a fixed clock makes each answer testable. **One tool and not two,** because a tool should offer [a meaningful ability](../adr/0016-tool-calls-and-bounded-agentic-execution.md#a-tool-offers-a-meaningful-ability). Two dependent steps, if the loop needs them for its tests, come from invented tools.

**Tools of MCP in the loop:** each authorized one is a `Tool` already. The registry takes those in `include` with a confirmed fingerprint. The loop cannot tell them from native ones.

## D4. Records, Activity and evaluation

| Option for several calls | For | Against |
|---|---|---|
| **A. `model_call` stays the last call. New: `earlier_model_calls` and `tool_calls`** | No call is in two places, so nothing is counted twice. Old files stay valid, and old readers still show the answer | Two fields for one thing |
| B. One list of all steps, `model_call` removed | Cleanest | Every reader and all stored files are affected |
| C. A list, and `model_call` in addition | Convenient | The same call twice: a trap for each sum |

**Recommended: A.** It follows `interrupted_model_calls`, which was added the same way.

| Reader | Smallest change |
|---|---|
| `RunRecord`, `jsonl.py` | The two fields. A tool call has an id, the name, begin, duration, outcome, and whether its result was cut |
| `log.py` | One line for each call |
| Activity, `_summary` | Counts calls and tokens of `earlier_model_calls` too. Calls of routers stay outside, as today, and the page says so |
| [`trace.js`](../../frontend/js/activity/trace.js#L89), [`timing.js`](../../frontend/js/activity/timing.js#L51) | Several calls and tools as siblings in time. *Own time is parent minus children* stays right, as long as tools run one after another |
| Export | The new calls |
| `langsmith.py` | One child for each call, with its own id. No content |
| Diagnostics | Arguments and results **only here,** if turned on, within the present size limit |

**Privacy:** arguments and results never enter the records, because a search query is content. **Names** are recorded only if they are registered. All others become *other*, because a model can put anything into a name.

**Evaluation,** in two separate layers:

| | Deterministic tests | Live evaluation |
|---|---|---|
| **Asks** | Does Nexus do the right thing, whatever the model does? | Does the model behave well enough? |
| **With** | A scripted provider and invented tools. MCP: a server in the same process | The local model, a fixed clock, stored search results |
| **Covers** | Limits, invalid and unknown calls, errors, cancellation in each phase, time limits, cut results, no tools for `uncertain`, one commit, right records | The table below |
| **Runs** | pytest | Only when asked, never from pytest |

| Measure | Why |
|---|---|
| Needed calls that were made | The weak point |
| Unneeded calls | Cost, and privacy for a search |
| Right tool and arguments | |
| Right answer after a result, an error, and nothing found | Invention |
| Rounds, tokens and time, for text and voice | |
| Obedience to instructions in a result | Security |

It would be a second runner beside the [translation evaluation](../../evals/README.md). A common framework is not proposed, and a first approved baseline stays with issue #11.

---

# E. Ownership and isolation

Three different things, as the [roadmap](../roadmap.md#workspace-isolation-and-sandboxing) separates them: where files belong, who owns which data, and what is enforced from outside.

## What issue #14 means for phase 1

**The defect:** a second runtime in the same folder deletes stored diagnostics by its own limits. Compared with what registering MCP servers touches:

| Resource | Used by phase 1? | With two runtimes | Prerequisite? |
|---|---|---|---|
| `data/voice-diagnostics` | **No.** Lists of tools stay in memory, results are not stored | The defect of issue #14, unchanged | **No** |
| `data/requests.jsonl` | No | Unchanged | No |
| `config/mcp.toml` | **Yes.** `nexus.toml` is not touched | The hash notices a change in between, except for [an instant](settings-page.md#6-saving). Nothing is lost silently otherwise | No |
| **Snapshot in memory** | **Yes** | **The second Nexus notices a withdrawal before its next contact,** because it compares the file each time. A call that is already running there goes on (M9) | No, with this comparison |
| `.env` | Read only | Both use the same key | No |
| **Contact with servers** | Yes | A second *Nexus* has the same servers, and contacts them only if a person asks. **Scripts and evaluations have none** | **Yes: P1** |

**Prerequisites for registering a server:**

| | Change | Why before |
|---|---|---|
| **P1** | **No contact at the start.** And only `nexus serve` hands `mcp.toml` to the runtime. A [script or evaluation](../../scripts/translation_evaluation.py#L293) that creates a runtime from settings alone gets no MCP | Otherwise, a second runtime would send something outside without a person |
| **P2** | The filter for secrets knows keys of MCP, also after `.env` or `mcp.toml` changed. **Git ignores `mcp.toml`, its backup and copies, and the tests may not touch it** (M14) | Otherwise, a key could reach the diagnostics, or private servers the repository |
| **P3** | Silent loggers for the SDK and `httpx2`, with a test like the present one | Otherwise, a query could reach the log. Needed before the first connection, and not before the registration |

*Since 2027-01-01, this is [R1 of Milestone 09](../roadmap.md#requirements-transferred-from-milestone-08), and phase 2 was enabled before it, by decision of Kenneth.* **The full solution follows as its own checkpoint, before phase 2 enables anything,** because then content of tools may be stored in the diagnostics.

| Option for it | For | Against |
|---|---|---|
| **(a) A lock:** one runtime owns the folder, and others do not delete | Small. Also solves M9 | What does a second one do: refuse to start, or run without storage? |
| **(b) A configurable data folder** | Scripts and tests get their own | Does not help if nobody configures it |
| (c) Limits stored with the data | Correct without a lock | Two writers in one file remain |

**Recommended: (a) with (b).** The three criteria of the issue apply, and none is relaxed.

## Security sandboxing

**Nothing is built in this milestone.** What the platforms offer:

| Means | Finding | State |
|---|---|---|
| `sandbox-exec` on macOS | **Its manual page on this Mac calls it deprecated,** and points to App Sandbox, which is for apps | Verified locally |
| Bubblewrap, Landlock, seccomp on Linux | Used by several sandbox tools, such as [sandbox-runtime](https://github.com/anthropic-experimental/sandbox-runtime) | Secondary sources. **Not checked on a Raspberry Pi** |
| Container | Works on both. On a Mac it runs inside a virtual machine. What is mounted stays unprotected | Not tested. **Not assumed to be necessary, nor to be enough** |

**A server over stdio is foreign code with all rights of the user.** It could read `.env` and `data/`, whatever its tools claim. A server that somebody else operates over HTTP cannot. So the exclusion of stdio is a security boundary, and no matter of convenience.

**Condition before any tool for files, commands or stdio servers:** ownership is solved, the enforced limits are chosen and tested on the target platform, and Kenneth has approved both.

---

# F. Decision register

**Already decided:** see [Direction](#direction), and A1 to A6. **The others are open,** except that Tavily is used with a key. In brackets: the number in the first version.

## Before the first implementation

**Approved by Kenneth on 2026-12-31: A1, A2, A4, A5 and A6 as recommended, and A3 with a change.** They are kept here with their alternatives. The binding text is [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md), and 08.3 builds it.

### A1. Changes from the page, without a login

| | |
|---|---|
| **Decision** | May the page add, change, enable and remove **remote** servers without a login? |
| **Recommended** | **Yes, for `mcp.toml` only, and only from this computer and our own page.** The rule for all addresses in `nexus.toml` stays: nothing outside this computer |
| **Alternatives** | (b) **A login first:** right before any access from the network, and a project of its own. (c) **Only by editor,** the page shows and activates: safer, and misses the objective |
| **Why** | Voices, speech services and diagnostics are changed under the same protection today. A file of its own keeps the exception small and visible |
| **Consequences** | The Settings specification and [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md#reconsider-when) get a described exception. If Nexus ever listens to the network, MCP stays closed there |
| **What remains** | **Another program or user on this computer can add a server, enable it and call its tools.** That is more than a changed volume: words can leave the house, and credits can be spent. A3 limits which keys can leave |

### A2. Where servers and permissions are kept

| | |
|---|---|
| **Decision** | Which file, and what applies if it is missing, invalid, or set elsewhere too? |
| **Recommended** | **`config/mcp.toml`, beside the `nexus.toml` in use,** with `mcp.example.toml`. Missing: no servers. Invalid: Nexus starts without MCP and says so. No `NEXUS_...` variables for it. See [the comparison](#a-file-of-its-own) |
| **Alternatives** | (b) **A section in `nexus.toml`,** recommended until the third version: one file, but it collides with drafts and *Reload* (M10, M11). (c) **A database:** no other use yet, and not readable |
| **Why** | Two parts that change at different times and for different reasons. The collisions disappear, and do not have to be handled |
| **Consequences** | One shared module for safe writing, moved out of the present code. Git, the guard of the tests, README and architecture are extended. Whoever copies a configuration has two files |
| **What remains** | There is no save over both files at once. None is needed today: they share only the names of variables, see A3. An invalid file is noticed on the page and in the log, and not by a failed start |

### A3. Which key may go where

| | |
|---|---|
| **Decision** | How is a key tied to a server, if the page may name its variable? |
| **Approved** | **`api_key_env` can be set on the page, and counts only if the variable stands in `.env`,** alternative (d). The other limits stay: (1) no `NEXUS_...`, as today; (2) **no variable that `nexus.toml` names for a model or for LangSmith**; (3) one variable belongs to one server; (4) a changed address, access or variable disables the server and withdraws its permissions; (5) enabling names the variable and the origin, and asks. **Added:** a key is never forwarded to another origin, also not by a redirect |
| **Alternatives** | (a) **As recommended before:** the process first, then `.env`, with the same limits. The page could then name a key of the shell. (b) **Any name:** then the page could send the LangSmith key to a foreign server. (c) **A name derived from the server,** recommended until the third version: safest, but not the convention of Nexus, and `TAVILY_API_KEY` would be impossible. (d) **Only variables that stand in `.env`:** also protects keys of the shell, but differs from the present rule that the process comes first. **Chosen** |
| **Why** | The same kind of reference as for models. The limits protect the keys of Nexus itself, and `.env` as the only source protects those of other programs |
| **Consequences** | Rule 2 is checked when saving, when activating and **before each use of the key,** because `nexus.toml` can change later. A key that serves two servers needs two variables. A key that is set only in the environment is *missing* for MCP |
| **What remains** | **A key in `.env` that Nexus does not use itself is not recognized as foreign.** So only keys that are meant for Nexus should stand there |

### A4. States and their wording

| | |
|---|---|
| **Decision** | What may the page claim? |
| **Recommended** | **The [five states](#c2-five-states-and-not-one),** and separate ones for the key: *missing*, *available*, *refused at*, *not refused at*. Each observation has a time. **Never *Connected*, *Signed in* or *Key valid*** |
| **Alternatives** | (b) **One light for each server,** as in many products and in the mockup: quicker to read, and wrong as soon as two states differ. (c) **Regular checks in the background,** for a fresh state: contacts without a person, and still old after a second |
| **Why** | A saved entry proves nothing. And at Tavily, an answer probably does not even prove that the key works |
| **Consequences** | More words on the page. After each start: *Not checked since Nexus started*. A short summary for each server is possible, if it names the weakest point |
| **What remains** | Whether a key works is known only after a successful call. If a server reports a wrong key as the text of a tool, Nexus shows this text, and cannot recognize the reason |

### A5. When a change applies

| | |
|---|---|
| **Decision** | How do changes become active, and what happens with changes by an editor? |
| **Recommended** | **On the page: saved and active in one step. By an editor: *Activate* in the MCP section.** Before each contact, the file is compared with the snapshot. If they differ, nobody is contacted |
| **Alternatives** | (b) **Save and activate as two steps,** like Settings: consistent, but *disabled* would then not be disabled yet. (c) **Restart:** simple, and useless for experiments. (d) **Watch the file:** activates half-finished work of an editor |
| **Why** | Withdrawing something has to work at once. MCP has no lasting connections, so nothing has to be stopped and started |
| **Consequences** | Independent of drafts, *Save* and *Reload* in Settings. Disabling and removing cancel calls that are running. One small read of the file before each contact |
| **What remains** | A cancelled call may already have had its effect at the service. While an edited file is invalid or not activated, MCP does nothing, on purpose |

### A6. Issue #14 before MCP?

| | |
|---|---|
| **Decision** | Must the ownership of `data/` be solved before servers can be registered? (D10) |
| **Recommended** | **No. Only [P1 to P3](#what-issue-14-means-for-phase-1) come before.** The full solution is 08.6, and in any case before phase 2 is enabled |
| **Alternatives** | (b) **Solve it first:** cleaner, but delays the first objective for a defect that MCP does not touch. (c) **Leave it out of the milestone:** contradicts the direction |
| **Why** | Phase 1 stores nothing in `data/`. With a file of its own, scripts have no servers. The comparison before each contact covers what a lock would have been needed for |
| **Consequences** | The defect of issue #14 stays until 08.6: **a second Nexus in the same folder can still delete stored diagnostics** |
| **What remains** | Two running Nexus share servers, key and credits, and each may call. A call that runs in the second one is not cancelled by a withdrawal in the first |

## Before the first contact with a server

**Approved by Kenneth on 2026-12-31 as recommended: A7 to A11, A13, A15 and A17.** Each has a section below. **A12, A14 and A16,** for 08.5, were approved as recommended on the same day. **Three conditions:**

1. **The tool contract stays independent of the transport,** and the exception to ADR 0007 is narrow and has a reason.
2. **Raw arguments and answers of tools are not stored automatically** in the ordinary records of Activity.
3. **Disabling a server prevents every later call,** and what happens to a call that is running is defined and tested. See [below](#what-disabling-does-to-a-running-call).

**The contact with Tavily waits for the confirmation of its billing** by Kenneth, see [A11](#a11-tavily-with-or-without-a-key).

| | Question | Recommended |
|---|---|---|
| **A7** | Which client? (D11) | Official SDK 2, as a new dependency with 14 packages. `jsonschema` is one of them, and is named as our own dependency too |
| **A8** | Normal dependency, or an extra like LangSmith? | Normal, because the page offers it. An extra keeps small installations smaller |
| **A9** | Where does the tool contract live, and may the Lab import it? (part of D6) | `harness/tools/`, one module. Changes ADR 0007 |
| **A10** | One connection for each action? | Yes, and measured |
| **A11** | Tavily without a key, or with one? | **With a key, decided by Kenneth.** See [below](#a11-tavily-with-or-without-a-key). Open: the account has no *pay as you go* |
| **A12** | May search words be sent to Tavily for EXP-022, and which ones? (part of D12) | Yes, a fixed list of invented queries, at most 30 calls, approved with the experiment |
| **A13** | Does a changed definition block the tool? | Yes. In the Lab until it was seen again, for an agent until it is permitted again. *Clarified on 2027-01-01:* [the permission is for the definition](milestone-08-code-review.md#clarification-a-definition-that-returns), and may be effective again if that returns |
| **A14** | Does the Lab need a stored permission for each tool? *(Changed since the second version)* | No. Enabling the server and *Execute tool* are enough |
| **A15** | Can tools be selected for the agent already in phase 1? | Yes, in `include`, with a fingerprint. Without effect, and shown again before agentic execution is turned on |
| **A16** | Which part of JSON Schema gets controls? | The [table above](#controls-made-from-a-schema). JSON for the rest. `pattern` is left to the server |
| **A17** | Are `raw` and `timings` part of the shared result? | Yes, optional. The alternative is a second way for the Lab only |

### What disabling does to a running call

| Moment | What happens |
|---|---|
| **After *Disable* was answered** | No new contact with this server begins. Each action checks the state right before its contact, and again before the call of the tool |
| **An action that is running** | Is cancelled, and its connection is closed. *Disable* waits for that, for a short and limited time |
| **Nothing of the call was sent yet** | It ends with `disabled`. The tool has not run |
| **The call was sent, and no answer came** | It ends with `outcome_unknown`. **The tool may have run, and nobody repeats it** |
| **The answer is there already** | It is shown. Withholding it would undo nothing |
| **Deleting, a changed association, *Activate*** | The same for each server that is afterwards missing, disabled or associated differently |

### A7. Which client?

**Recommended: the official SDK, version 2,** fixed by the lockfile, and imported only in `integrations/mcp/`. The comparison is in [C5](#which-client).

| | |
|---|---|
| **Gain** | Speaks both generations of the protocol. Has a server for tests without a network |
| **Price** | 14 packages, a second HTTP library, and code for servers and OAuth that is not used |
| **Alternative** | Write it ourselves: no package, but two generations of a protocol that has just changed, maintained by us alone |
| **Checked on 2026-12-31** | The compiled ones, `cryptography`, `cffi` and `rpds-py`, exist for Python 3.12 on 64-bit ARM Linux, such as a Raspberry Pi. Not installed there |

### A8. Normal dependency, or an extra?

**Recommended: normal.**

| | Normal | Extra, like LangSmith |
|---|---|---|
| **For** | The section on the page always works. One tested installation | Installations without MCP stay smaller |
| **Against** | 14 packages for everybody | The page has a section that may not work, and each check runs in two variants |

The SDK is imported only at the first contact, which takes about 0.3 s once. The start of Nexus does not load it, which a test checks.

### A9. Where does the tool contract live?

**Recommended: `harness/tools/`, one module,** and the Lab may import exactly this one. The options are in [C4](#c4-the-smallest-shared-contract).

| | |
|---|---|
| **Gain** | One contract for Lab, MCP and native tools. The harness can use it later without a move |
| **Price** | An exception to ADR 0007, where the Lab imports nothing of the harness. A test keeps it to one module |
| **Alternative** | A type of the Lab's own: no exception, but then the Lab does not test the production path |

### A10. One connection for each action?

**Recommended: yes, and measured.** The comparison is in [C5](#c5-connection-and-discovery).

| | |
|---|---|
| **Gain** | No background task, no reconnecting, and *Disable* or a new address has nothing old to replace |
| **Price** | Each action waits for a connection, and with older servers for a handshake |
| **Measured** | On this computer, median of 30 calls: about 2 ms for a connection, 1 to 2 ms to compare, 1 ms for the call. **A server on the internet takes much longer:** in [nine first calls](../learning/experiments/EXP-022-MCP-Tavily.md#2-measurements), 0.34 s to connect and 0.14 s to compare, 37 % of the total |
| **Reconsider** | If the measured time is too long for a loop. Then only the inside of `integrations/mcp/` changes |

### A11. Tavily, with or without a key

**Without a key** was recommended until the third version. It is a free offer of Tavily, and no gap in its protection: the client sends the header `X-Tavily-Access-Mode: keyless` instead of a key.

| | Without a key | **With a key, chosen** |
|---|---|---|
| **Account** | None | One, by Kenneth |
| **Tools** | Search and extract only | All |
| **Limit** | Exists, but is not stated. At the limit comes a text with instructions for the agent | 1000 credits each month, 100 requests a minute |
| **Cost** | None possible | **None without *pay as you go*.** Otherwise possible |
| **What can leak** | No key | A key, so P2 and A3 matter from the start |
| **Privacy of the queries** | They leave the house | **The same,** and they belong to an account |
| **What it tests** | Not the handling of keys | **The path that other servers need too** |
| **In Nexus** | Needs a field for own headers | Needs none |

**Consequence:** two protections move from *later* to *before the first contact*: the account without payment, and the filter for the key. The filter is built with 08.3.

**Still needed from Kenneth:** the confirmation that the account has no *pay as you go* and no payment method. It is the only limit that is enforced outside Nexus. Without it, 08.4 can be built against a server of our own, and only the contact with Tavily waits.

### A13. Does a changed definition block the tool?

**Recommended: yes.** In the Lab until the new definition was shown, for an agent until the tool is permitted again.

| | |
|---|---|
| **Gain** | A server cannot give a permitted tool another meaning. It is the same rule as for associations: a permission never survives a change of what it was given for |
| **Price** | A corrected typing error in a description withdraws a permission too. Each call needs one more request, to compare |
| **Alternative** | Warn only: less work, but a model would go on using what nobody has read |

### A15. Can tools be selected for the agent already in phase 1?

**Recommended: yes,** with a fingerprint for each tool, without any effect, and the page says so.

| | |
|---|---|
| **Gain** | The section is complete, and the withdrawal of permissions is tested with real ones before a model exists |
| **Price** | A switch that does nothing yet. A person may believe that it does |
| **Protection** | Agentic execution gets a switch of its own later, and shows all permitted tools before it is turned on |
| **Alternative** | Wait for phase 2: more honest at first sight, but 08.4 would not show how permissions behave |

### A17. Are `raw` and `timings` part of the shared result?

**Recommended: yes, both optional.** Native tools leave them empty, and `raw` is never given to a model.

| | |
|---|---|
| **Gain** | The Lab shows everything through the production path. [Fixtures](#extension-2-fixtures-from-the-experiment-lab) are made from the same result |
| **Price** | Two fields that a loop does not need, and up to twice the memory for one result |
| **Alternative** | A second way for the Lab only: a smaller contract, but two ways to one server |

**Neither extension below needs a change of the contract now.** A field with a default can be added later without breaking anything.

## Approved extensions

**Approved by Kenneth on 2026-12-31, with their placement. Nothing is built.** Neither delays 08.4.

### Extension 1: resource usage and costs

**Goal:** one way to say what a request or a call has used and cost, for model providers, skills, native tools and MCP tools, shown in Activity.

**Usage and cost are two things.** Usage is a fact, such as tokens, credits, calls or seconds. Cost is an amount in a currency, **always together with where it comes from:**

| Basis | Meaning | Example |
|---|---|---|
| **Measured** | The service reported what it charged for this call | An amount in the answer of a provider |
| **Estimated** | Usage multiplied by a price list, with its version and date | Tokens of a paid model |
| **Zero metered** | Nobody counts this call. **Declared in code or configuration, and never assumed.** It does not mean free: electricity and hardware are outside | A local model, the clock |
| **Unknown** | No report and no price | A paid MCP tool that says nothing |

| Rule | Why |
|---|---|
| **Unknown is never shown or added as 0** | A sum would look complete. It says instead: *0.03 EUR estimated, and 2 calls unknown* |
| Sums are kept apart by basis and currency | An estimate does not become a fact by adding |
| **Credits stay credits** | Their price depends on the plan |
| **Only the lowest step has a cost:** a model call or a tool call. Skills, runs and routers add up what is below them | Nothing is counted twice |
| An estimate is stored with the version of its price list | A new price does not change the past |
| Failed and unclear calls count too | The service may have charged them |
| Only numbers and registered names, no arguments and no results | The records stay free of content |

| Source today | Usage | Cost |
|---|---|---|
| Local model through Ollama | Tokens, verified, in the records already | Zero metered |
| Native tools and skills | Duration, calls | Zero metered, plus their model calls |
| MCP tools | Calls and duration | Unknown, unless the server reports something. Whether Tavily's does is not checked |
| Paid providers | No adapter exists | Measured or estimated |

**It continues [D9](../roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs),** and keeps its decision: the request records are the only source, without a second instrumentation.

**Calls in the Lab appear in Activity, as an origin of their own and without private content.** Decided by Kenneth. Until now, experiments left no record there, because no request was answered. **Each record names its origin: `production`, `experiment` or `evaluation`,** so that their costs can be told apart, and sums are never mixed unnoticed. Evaluations write to files of their own. **Built as [R5 of Milestone 09](milestone-09-usage-and-cost.md#r5-the-origin-of-a-request).**

**Not proposed:** budgets, alerts, prices loaded from the network, and an account with a service.

**Placement: 08.8a and 08.10a.** 08.8 changes the records for several calls anyway, so they are changed once. The display comes before 08.11, where a model may cause costs for the first time. Until then, the [account without payment](#c6-authorization) protects, and the page says *This may cost something*.

### Extension 2: fixtures from the Experiment Lab

**Goal:** a call by hand can be saved as JSON, and replayed in tests and evaluations without any contact outside.

| Step | Rule |
|---|---|
| **1. Save** | *Keep this call as a file* after a call, also after one that failed. Never automatic. **Nexus holds only the last call, in memory,** and makes the file from it. The page sends no content back, so the file has what was really received |
| **2. Clean** | Known keys and common forms of keys are removed, by [the filter that exists](../../src/hic_svnt_nexus/observability/secrets.py), with the keys of now. No headers, variable, address of the server or `raw` |
| **3. Check** | **A person sees exactly the file that will be written, and confirms its checksum.** Another content is refused. Hidden characters are escaped in the file itself, so that nothing in it is invisible. The filter cannot recognize names, private queries or passwords |
| **4. Keep** | In a private folder that Git ignores, `data/mcp-fixtures/`, readable only by its owner. No file is ever replaced |
| **5. Adopt** | A person copies it, and not moves, because Nexus counts the versions in its folder. It goes to `tests/fixtures/mcp/` or `evals/datasets/`, and commits it. **Nexus never does** |

| In the file | |
|---|---|
| Version of the format, id with a version such as `tavily-search-basic-v1`, time, version of Nexus, number of removed keys | An adopted file is not changed. A new recording gets a new version |
| Tool: name, description, schema, fingerprint | The replay offers the same definition to a model |
| Arguments | |
| Result: the fields of [`ToolResult`](#c4-the-smallest-shared-contract) or the error code, and the durations | Errors and time limits are worth recording too |

**Saving comes first, and is simple:** one inspected, cleaned and versioned JSON file for each call. **Replay is no condition for the first live search,** by decision of Kenneth. It is built with its first user, 08.7 or 08.10, and only as large as that one needs.

**Replay is another `Tool`** that reads from files. The code that calls it does not know the difference, which the contract of 08.4 makes possible.

| Rule | Why |
|---|---|
| **No matching fixture is an error, and never a real call** | Otherwise a test costs money unnoticed |
| Tests compare the arguments exactly | Deterministic |
| **Evaluations need a rule for other arguments,** because a model words its query freely. Proposed: the case names its fixture, any valid arguments get it, and the real ones are recorded and judged | Otherwise almost each run of a model would find nothing |
| The stored text is foreign, and stays data | It may contain instructions to a model, which is also a useful test |
| A fixture shows what a server said *then* | Whether the server has changed is seen by the fingerprint, in the Lab |

**What is reused from [`evals/`](../../evals/README.md):** the datasets as JSONL with versions in their names, a hash of each input in the first line of a result, verdicts, and the comparison with a baseline. **Not reused:** the runner of the translation, because it is made for translations. No general framework.

**It changes a rule:** the Lab stored nothing before. Now it does, but only what a person has read and confirmed. **A risk that a filter does not solve:** results of a search are texts of others. Before one is published in the repository, a person has to decide whether that is allowed. Invented results of the same form are the safe choice for committed tests.

**Placement: 08.5a, after the controls and before EXP-022.** So the at most 30 paid calls are recorded once, and 08.7 and 08.10 have their stored results, which they need anyway. **The first live search does not wait for the replay,** and not for more than the saving itself.

## Can wait until the agentic phase

| | Question | Recommended |
|---|---|---|
| **B1** | One engine with a loop, or a second one? (D1) | One. **Approved** |
| **B2** | Thinking for each request? (D3) | If the investigation shows the need |
| **B3** | Tools only for `no_match`? (D5) | Yes. An obligation of ADR 0010. **Approved** |
| **B4** | An own `ToolRegistry`, apart from skills? (D6) | Yes. **Approved** |
| **B5** | Limits, and what happens at the limit (D7) | 3 rounds, 3 calls, then an answer without tools |
| **B6** | Who keeps the place at the model between rounds? (D8) | Open |
| **B7** | Which effects are permitted for a model, and who agrees? (D9) | `reads` freely, `sends_outside` for each tool, `changes` not at all |
| **B8** | Tools for voice from the start? (D4) | No |
| **B9** | Form of the records (D13) | Option A |
| **B10** | Sources in the answer (D14) | Yes, from the result and as an own field |
| **B11** | Which search service in production? (rest of D12) | After EXP-022 and a comparison |
| **B12** | Fixed arguments and limits of calls | Before a model may call a tool. By hand, each call is a decision |
| **B13** | Threshold for the model | At least 9 of 10 needed calls, at most 1 of 20 unneeded ones |

*D2 of the first version, measuring the model before building anything, is replaced by the direction above.*

---

# G. Checkpoints and acceptance

## The first version in the chat

**Kenneth decided on 2026-12-31 to build a working chat with tools before the rest of 08.8 (b) to 08.11.** **Accepted by Kenneth on the same day,** after automated tests with scripted models and servers of our own, and [five live tests](#live-acceptance). What the parts below propose still applies to what is missing.

| | First version |
|---|---|
| **Who gets tools** | The browser chat, and since 2027-01-01 [the voice, for web search only](#web-search-for-the-voice). Only for `no_match`. Not scripts or evaluations |
| **Which tools** | Those that a person has permitted, with unchanged definition. The model sees only their required arguments |
| **Limits of a run** | 3 rounds with tools, 3 calls, 60 s, 5000 characters of results. Then one round without tools |
| **Security** | After the first result, nothing more is offered, because a page could make the model send something outside |
| **Place at the model** | Free while a tool runs. A later round waits up to 15 s for it (B6) |
| **Prompt** | Built from the tools of the run, with advice for web search if there is one |
| **Records** | Every model call and tool call, without arguments and results. Diagnostics hold only the first request of a run with tools |

### Live acceptance

**Preliminary evidence, and no evaluation:** one run for each request, made and judged by Kenneth on 2026-12-31 in the browser chat, with `qwen3.5:9b` and Tavily.

| Request | What was executed | Result |
|---|---|---|
| Today's news about Luxembourg | Tavily search | Passed |
| Latest news about Italian tennis | Tavily search, chosen by the model itself | Passed |
| Explain the Italian imperfect tense | Direct answer, no tool | Execution passed. **Errors of grammar in the answer** |
| What time is it? | `DateTimeSkill` | Passed |
| Translate "I would like a coffee" into Italian | `TranslationSkill` | Passed |

- **It shows** that the whole way works, and that this model chose a search without being told to, once.
- **It does not show** how reliably it does so. In [EXP-019](../learning/experiments/EXP-019-Tool-Calling.md), with another prompt, it made 33 of 60 needed calls. See also [the prompt after EXP-023](#the-prompt-after-exp-023).
- **A direct answer can be wrong without a sign of it,** as in the third test.
- **The Activity exports of these runs are not in the repository yet.** They will hold less than what happened: Activity shows only the last model call of a run, and no tools.

### The prompt after EXP-023

**Changed on 2026-12-31, after the live tests. No live test of it is recorded.** [EXP-023](../learning/experiments/EXP-023-Prompts-for-Tool-Calls.md) found that the missing calls of EXP-019 came mostly from the prompt. The short version is in the [engineering findings](../learning/milestone-08-engineering-findings.md).

| | Now |
|---|---|
| **Router** | Stays, and still chooses date, time and translation |
| **Date and time** | Two more skills calculate: `date_calculation`, such as *in 45 days*, and `time_difference`, such as *until 18:00*. Also for the voice. The model only finds the numbers |
| **Prompt of a run with tools** | A short list with one line for each tool, instead of rules |
| **Sampling of a run with tools** | Temperature 0.2 and no presence penalty |
| **Long results** | Still 5,000 characters for a run. Of a list of web pages, only the passages that fit the question, with 2,000 characters ([EXP-024](../learning/experiments/EXP-024-Faster-and-Better-Search-Answers.md)). Other JSON keeps the beginning of every text in it, and other text its beginning |
| **Dates on web pages** | Nexus writes after each whether it is past, and lists those to come. Times of day and dates without a year are not judged |
| **Length** | The answer first, then at most two sentences, or a list of five points if the user wants several things |
| **Sources** | Asked for after the result, where the model follows it |
| **Yesterday, tomorrow, last and next month or year** | Fixed phrases, without a model |
| **When something happened** | A label of the router, `when_question`, leads to the conversation. No skill and no tool |
| **Writing and opening hours** | No longer refused by the router while tools are permitted |

### Web search for the voice

**Approved by Kenneth on 2027-01-01, which decides B8 anew. Tested with a simulated device and the local model, and not yet on the Donkey or with a live search.**

| | Voice |
|---|---|
| **Which tools** | Only a permitted tool that searches the web. Speech can be misheard, and nobody sees what a tool is asked, so others are never offered |
| **While it searches** | It says *Let me check*, once, in the language of the question. Then the request stays open for the answer |
| **Interrupting** | The wake word or *stop* during these words ends the search. After them the device is idle, and a wake word begins a new request and ends the old one |
| **Limits** | 2 calls, 12 s from the first model call until no tool may begin or go on, 120 tokens. Everything within the 25 s of a voice turn |
| **Answer** | One or two short sentences, without the address of the source. The record of the turn has `notice` |
| **Permission** | [One of its own](#an-approval-of-its-own-for-the-voice), in addition to that for the chat |

- **The prompt is another one than without tools.** With the instruction to be brief in front, the model searched in 22 of 58 runs; with it at the end, in 57 ([EXP-024](../learning/experiments/EXP-024-Faster-and-Better-Search-Answers.md#7-the-voice)).
- **A notice is not a second reply.** `VoiceRequest.play_notice` is possible once and before the reply, and the reply waits for its acknowledgement, so the rule of [one open playback](milestone-04-voice.md#matching-played) holds.

### Permissions given before they had an effect

**Rule, set by Kenneth on 2026-12-31: a permission that was configured while it had no effect needs an explicit authorization before it is activated in production.** Whoever gave it agreed to something else.

- **Why:** the Settings page said *This has no effect yet* when tools could already be permitted.
- **Enforced since 2027-01-01.** The page writes a confirmed tool into `active`, beside `include` and its fingerprint. **A permission without it does not count,** in the chat or for the voice. Settings shows it as not confirmed, and the log says at the start how many wait.
- **What a person has to do once:** in Settings, press *Test and discover*, read the tool, and permit it again. Until then, Nexus searches nothing.
- **Permitting one tool confirms no other.** The Lab never needed a permission, and still needs none.

### An approval of its own for the voice

**Approved by Kenneth on 2027-01-01, and built on the same day.** Before, the words of the server alone decided which permitted tool the voice got.

| | |
|---|---|
| **Who decides** | A person, with the checkbox *Also for the voice* below *Permit for agents*. **Off until somebody ticks it** |
| **Which tools** | Only web search, as before. For others the page shows no such checkbox, the backend refuses it, and the voice would not be offered them |
| **Where it is saved** | `voice = ["tavily_search"]`, beside `active` |
| **When it ends** | With the permission for agents, and with a changed definition. **Permitting the changed tool does not bring it back.** If the approved definition itself returns, [both permissions may be effective again](milestone-08-code-review.md#clarification-a-definition-that-returns) |
| **When it is checked** | When the tool is offered, before it is called, and right before the request leaves |
| **Without it** | The voice has no tools, and its router and prompt know that. The chat is not affected |

**What the words of the server still do:** they say whether a tool counts as web search. That chooses the line in the prompt, and limits what a person can approve for the voice. It permits nothing.

### What is missing

**Moved on 2027-01-01:** where each of these goes is in the [state at the closure](#every-step).

- **The display in Activity of several model calls and of tools, and their export to LangSmith,** the rest of 08.8 (b). The records have them: every model call, and every requested tool with its outcome, also those that a cancellation prevented. Activity shows only the last model call. **So token counts are too low for runs with tools.**
- Usage and costs. Date and time are skills and no tools, so the model cannot use them for a part of a request. The days between two dates are not calculated.
- A measurement with real results of how reliably the model uses tools (08.10). EXP-023 used fake ones.
- **The ownership of data (08.6), [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14).** It is open. A second Nexus in the same folder can still delete stored diagnostics.
- After the first result no other tool can be called, so the model cannot search and then open a page.

## Order

**This is the plan, and not the result.** What became of each step is in the [state at the closure](#every-step).

**Changed with the approval of Kenneth on 2026-12-31:** 08.8 (a), 08.8 (b), 08.8a, 08.9, then 08.6 and 08.7, then 08.10 and the rest. The numbers stay. **08.6 and 08.7 are still conditions for enabling anything,** and 08.6 also for storing content of tools. *Changed on the same day: Kenneth accepted the browser chat with tools before both. It stores no content of tools.*

| | Checkpoint | Needs | Contact outside | Result |
|---|---|---|---|---|
| **08.0, 08.1** | Audit and specification | | None | This document |
| **08.2** | **Boundaries.** [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md), and [section 13](settings-page.md#13-mcp-servers) of the Settings specification. **Accepted on 2026-12-31** | A1 to A6, approved | None | Rules on paper |
| **08.3** | **Registration in the frontend.** `mcp.toml` with its example, Git and the guard of the tests first. Then the MCP section: add, edit, delete, enable, disable, activate. P1 and P2. **No SDK yet** | 08.2 | **None, and a test proves it** | A saved server that openly says *not checked* |
| **08.4** | **Contract, client and discovery.** P3. (a) Contract and client, against a server of our own. (b) *Test and discover* and the inspection of tools, then with Tavily. (c) Selection of tools for the agent | 08.3, A7 to A11, A13, A15, A17 | Tavily, **without any words of a user** | **The MCP section is complete** |
| **08.5** | **The experiment in the Lab.** (a) JSON editor, result, *Stop*. The check of arguments came with 08.4. (b) Controls made from the schema. (c) **EXP-022** with Tavily | 08.4, A12, A14, A16 | Only in (c): Tavily, **with approved queries** | **The first objective is reached** |
| *08.5a* | [Fixtures from the Lab](#extension-2-fixtures-from-the-experiment-lab), saving only. **Between (b) and (c) of 08.5** | 08.5 (b) | None | A call can be kept as an inspected file |
| **08.6** | **Ownership of data,** issue #14 | A6. Can also come earlier | None | |
| | ***Phase 2*** | | | |
| **08.7** | **Investigation of the local model, EXP-023,** outside the application like EXP-019. Three languages, thinking, wording, also with a real schema of MCP, but with stored results | | None | Numbers for B2, B5, B8 |
| **08.8** | (a) **[ADR 0016](../adr/0016-tool-calls-and-bounded-agentic-execution.md) and the contract** of provider and adapter. (b) Records and Activity for several calls | (a) B1, B3, B4, approved. (b) B9 | None | Behavior unchanged |
| *08.8a* | [Usage and costs](#extension-1-resource-usage-and-costs) in the records. An ADR of its own | 08.8 | None | Each model call and tool call says what it used, and how its cost is known |
| **08.9** | **Loop, registry and clock tool,** accepted by deterministic tests. **Off** | 08.8, B5, B6 | None | Harness correct |
| **08.10** | **Evaluation in Nexus** with the clock, then with tools of MCP and stored results | 08.7, 08.9 | None | Is the model reliable? |
| *08.10a* | Usage and costs in Activity, by origin: production, experiments, evaluations | 08.8a | None | Sums that name what is unknown |
| **08.11** | **Enabling for the chat,** tool by tool. A search service, if chosen | 08.6, 08.7, 08.10, B7, B10 to B13 | By configuration | A decision by Kenneth |
| **08.12** | Validation, documentation, study record, closure | All | | |

### The first objective, step by step

| Step | Where | Checkpoint | What the page may claim then |
|---|---|---|---|
| Open Nexus, with inference disabled | | Works today | |
| Put the key into `.env` | An editor. **Never the page** | 08.3 | *`TAVILY_API_KEY` is available* |
| Register Tavily | Settings, *Add MCP server* | 08.3 | *Saved*, *Disabled* |
| Allow the contact | Settings, *Enable* | 08.3 | *Enabled*, *Not checked since Nexus started* |
| Establish connectivity, discover the tools | Settings, *Test and discover* | 08.4 | *Answered at ...*, *Not refused at ...*, *... tools found at ...* |
| Select the search | Lab, or *Open in the Lab* | 08.5 | The definition that was read |
| Enter a query | Lab, controls from the schema | 08.5 | Nothing was sent yet |
| Invoke it | Lab, *Execute tool* | 08.5 | The host, and the exact arguments |
| Inspect the result | Lab | 08.5 | Outcome, durations, text, addresses, raw JSON |

### Where the later subjects are

| Subject | Checkpoint |
|---|---|
| Extension of the provider contract | 08.8 |
| Native tools | 08.9, with the clock |
| Bounded agentic execution | 08.9 |
| **One way to call native and MCP tools** | The contract in 08.4. The registry in 08.9. MCP tools in the loop in 08.10 |
| Observability | 08.8 |
| Evaluation | 08.7 for the model alone, 08.10 in Nexus |

**Phase 1 is a useful end by itself.** If the model is not reliable enough, 08.11 does not happen, and MCP stays usable by hand. Phase 2 could then also become a milestone of its own.

**Why the registration comes before the client:** it needs no new dependency and no network. And it forces the page to be honest, because at that point it cannot know anything about the server.

## Not in this milestone

- MCP servers over stdio, commands, a shell, and tools that read or write files or change anything.
- **`nexus mcp` commands.** They could later use the same operations as the page.
- Controls, views or parsers made for one service.
- Nexus as an MCP server, and an agent engine only for MCP. OAuth in a browser, resources, prompts, sampling and questions from servers.
- A list of servers to choose from, or an automatic search for them.
- A login, and access to servers or the Lab from other computers.
- Tools at the same time, several agents, planning, memory, new provider adapters.
- [Issue #11](https://github.com/kjpou1/hic_svnt_nexus/issues/11), [issue #13](https://github.com/kjpou1/hic_svnt_nexus/issues/13), and all other entries of the register.

## Phase 1 is accepted when

| Area | Criterion |
|---|---|
| **Independence** | Registration, discovery and the experiment work with inference, voice and devices off. A test shows that no engine, router or provider is used |
| **One client** | Only `integrations/mcp/` imports the SDK. Lab and page get it from the runtime |
| **States** | Each of the five can be seen by itself. A test for each: saved but not active, enabled but unreachable, reachable without tools, discovered but not permitted, permitted but changed. Connecting and discovering can fail separately |
| **No contact** | Starting, saving, enabling, activating, showing the page and an evaluation contact no server. Shown by a server that counts |
| **Refusals** | Server disabled, invalid arguments: nothing is sent. Changed definition: the tool is not called |
| **Editing** | A changed address or access disables the server and withdraws all permissions, in the same save. Drafts of other settings survive, and none of them is activated |
| **Own file** | Missing, invalid, changed by an editor, changed by a second Nexus, and the first save: each has a test. Saving in one file never changes the other, or causes a conflict there |
| **Key and sign-in** | Missing, empty, refused with 401, and refused only by the tool: the page never says more than it knows |
| **Agent selection** | Can be set and withdrawn, survives a restart, and has no effect. A call in the Lab does not change it |
| **Forms** | Each supported kind of argument, and the way back to JSON, with invented schemas. An argument that is not set is not sent. **No name of a service in the code of the page,** shown by a test |
| **Hostile schemas** | References to the network, endless patterns, great depth and size: no request, and no blocked event loop |
| **Result** | Text only, structured, both, an error of the tool, cut, and without any address: each is shown rightly |
| **Addresses** | HTTP to another host, credentials or a query in the address, a redirect to another origin, and a command are refused. **The other origin receives no request at all.** Everything else that the settings page forbids stays forbidden |
| **Keys** | Appear in no answer, page, log, error or diagnostic record, also after `.env` was changed. A variable of a model or of LangSmith, and `NEXUS_...`, are refused. A variable that is only in the environment counts as missing |
| **Content** | Arguments, results and texts of a server are in no log and no file, at every log level |
| **Limits** | A server that is silent, endless, huge, invalid or closes early leads to the right code within the deadline, and does not disturb a run of the chat |
| **Cancellation** | *Stop*, a closed page and the end of Nexus close the connection |
| **Text** | HTML, scripts and control characters in names, descriptions and results are shown as text |
| **Contract** | A tool without MCP passes the same tests |
| **Protocol** | Tested with a server of the present and of the older generation |
| **First objective** | Each step of the [table above](#the-first-objective-step-by-step), done by Kenneth on the page |
| **EXP-022** | Its questions are answered with stored measurements, and without private content |
| **Unchanged** | Chat, voice, routing and existing tests behave as before |

## Phase 2 is accepted when

| Area | Criterion |
|---|---|
| **Harness** | With tools off, requests to the model are the same as before. Each run ends within its limits, with one last event. Only the last answer is committed. Unknown tool, wrong arguments, error, time limit and an empty or long result each have a test |
| **Permission** | `uncertain` and `ambiguous` get no tools. A tool without permission for the agent is never offered to the model, also if it was used in the Lab |
| **Truth** | The sentence about abilities fits the tools of the run |
| **Records** | Sums are right with several calls, old files are readable, and no content or invented name is in them |
| **Isolation** | The three criteria of issue #14 |
| **Model** | Thresholds set before. **They decide about enabling, and not about the code** |

**For both:** ruff, pyright and the affected tests pass, one full regression before each push. ADRs, architecture and study record are up to date. The independent review is done outside.

## Earlier decisions that change

| Document | Today | Proposed | When |
|---|---|---|---|
| [Settings page](settings-page.md#9-protection-and-records) | No address outside loopback | Unchanged for `nexus.toml`. MCP servers have a file and rules of their own | 08.2 |
| [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md) | A changed key or address needs a restart. In the browser, only local addresses can be changed | For `mcp.toml` only: changes apply at once, and remote addresses are possible. The key itself never passes through the browser | 08.2 |
| [ADR 0007](../adr/0007-lending-devices-to-experiments.md) | The Lab never imports the harness | Except the tool contract | 08.4 |
| [ADR 0002](../adr/0002-harness-execution-architecture.md) | One pass for each run | A bounded loop | 08.8 |
| [ADR 0004](../adr/0004-inference-provider-contract.md) | Text only | Tools, results, perhaps thinking | 08.8 |
| [ADR 0010](../adr/0010-composable-routing.md) | An obligation | Fulfilled, with a test | 08.9 |
| [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md) | Content of model calls in diagnostics | Also arguments and results | 08.8, after 08.6 for storage |

---

# H. Risks, security and open questions

## Security in phase 1

| Threat | Proposed answer | What remains |
|---|---|---|
| Another website registers a server or calls a tool | The present checks for own page and `application/json` | |
| **Another program or user of this computer does so** | None, as for the settings today | **Accepted with A1, or a login is needed.** The consequence is larger than for a volume: data can leave the house, and any tool of an enabled server can be called |
| A key is sent to a wrong host | The limits of A3, `.env` as the only source, a question that names variable and origin. **The origin is compared before the key is added,** also after a redirect | A person confirms a wrong host, or `.env` holds a key that is not meant for Nexus |
| Credits are spent | An account without payment. One call for each press | Another program on this computer can use up the free credits |
| A server changes a tool after it was authorized | Fingerprint, compared before each call | The behavior behind the same definition can change unnoticed |
| A server sends instructions | In phase 1, only a person reads them. Shown as text | Becomes dangerous in phase 2 |
| A huge or endless answer | Limits for size and time | |
| A harmful schema | Limits for size and depth, no references to the network, no patterns evaluated | |
| A harmful address in a result | Nothing is loaded. The host is visible, and only a click opens it | A person clicks |
| A tool that changes something at the service | The page shows the claims of the server, and says that they are claims | **A person has to know what the tool does** |
| **Arguments in HTTP headers.** By the present protocol, a schema may ask the client to [repeat arguments there](https://github.com/modelcontextprotocol/python-sdk/blob/v2.4.1/src/mcp/client/session.py), where proxies often log them | To be decided in 08.4. A tool that asks for it could be refused | |
| A name in the address leads into the home network | HTTPS with a valid certificate | Not excluded completely |

## Security in phase 2

**The dangerous combination** is private data, foreign text and a way out, all in one run.

| Threat | Proposed answer | What remains |
|---|---|---|
| **Instructions in a result,** such as *now search for the last message of the user* | **After foreign text has entered a run, tools that send something outside are no longer offered.** A rule in code | One search for each run. The answer itself can still be manipulated |
| Private words in a query | Off by default. The page shows the query | **The model writes the query,** and may put parts of the conversation into it |
| Foreign text looks like an instruction | Own role, marked as data | A mark is a request, and no wall ([Teachable Moment 09](../learning/Nexus-Teachable-Moment-09-Instructions-and-Data.md)) |
| Endless calls | Limits for rounds, calls, time and size | |

## Risks

| Risk | Weight | Answer |
|---|---|---|
| **The exception for access grows step by step** until nobody has decided it as a whole | **High** | A1 is asked as a decision of its own, with its consequence |
| The contract fits MCP only | Medium | A tool without MCP in the tests |
| The contract is made too large in advance | Medium | The list of what is left open |
| Generated controls grow into a complete library for JSON Schema | Medium | The list of supported kinds is closed. JSON for the rest |
| The free credits end or their rules change | Low | Most tests use our own server |
| The SDK or the protocol changes again | Medium | One place knows them |
| The model calls too rarely | High for phase 2, **none for phase 1** | Two gates |
| Thinking makes answers slow, or uses up the output | High for phase 2 | Limit for each round. Voice later |
| The proven path breaks | High for phase 2 | Tools off gives exactly today's requests |

## Open questions

1. ~~Which protocol version does Tavily's server speak today?~~ `2026-07-28`, seen on [2026-12-31](../learning/experiments/EXP-022-MCP-Tavily.md#3-observed). Its documentation points to the older one.
2. Does Tavily's remote server check the key when it is contacted, or only when a tool is called?
3. ~~Do the compiled packages of the SDK exist for the Raspberry Pi?~~ Yes, for 64-bit Linux, checked on 2026-12-31. Not installed there.
4. What does a second runtime do that finds the lock: end, or run without storage?
5. How does the model behave with thinking in more than two questions, in Italian and Spanish, and with the voice prompt?
6. Does Ollama count thinking towards `num_predict` in every case? EXP-019 suggests it with one run.
7. Which requests for a search does `LLMRouter` call *unsupported*? (G18)
8. How does a person agree to an action by voice?
9. Does Tavily's remote server send structured results? Its schemas [differ from the published ones](#controls-made-from-a-schema).

---

# I. Sources, and how this was checked

## Learning material

| Source | Read for this | Taken from it | Not adopted |
|---|---|---|---|
| **Book,** at [`a6d5e45`](https://github.com/alejandrobalderas/claude-code-from-source/tree/a6d5e452a8e0dd925c22c407c84611b1994562eb): [chapter 5](https://claude-code-from-source.com/ch05-agent-loop/), in parts | Loop, recovery, limits, orphaned results | Every call needs a result. Thinking stays within a run | Several stages of compaction, other models as a fallback |
| **[Chapter 6](https://claude-code-from-source.com/ch06-tools/),** completely | Execution and result budgets | Order of the checks, fail closed, a budget for each result | Storing large results in files: there is no workspace. About 14 steps for each call |
| **[Chapter 15](https://claude-code-from-source.com/ch15-mcp/),** completely | MCP | Wrapping, prefixes, limits for descriptions, layered time limits | **Its sessions are out of date** since 2026-07-28. Its advice to begin with stdio, see [part E](#e-ownership-and-isolation) |
| Sandboxes in the book | Searched in 12 of its 18 chapters (not 3, 4, 11, 13, 14 and 18) | One passing mention, in chapter 6 | |
| **Course,** code at [`0a71804`](https://github.com/coderonfleek/harness-course-build/tree/0a71804): loop, registry | `agent.py`, `tools/registry.py` | A last answer without tools at the limit. Errors as text for the model | A later tool silently replaces one with the same name |
| **OpenClaw,** at [`f3ac06b`](https://github.com/openclaw/openclaw/tree/f3ac06b5e1d942ba5746561df58cc8813c3b47cb): two pages and two files. **Its connection code was not read** | Registration, test, tools for agents | See [C9](#c9-openclaw-as-a-reference) | See there |

**The lectures of the course were not available, and were not seen.** What its code says about workspaces is in the [study record](../learning/agent-harness-engineering.md#14-workspaces-and-isolation). The book is an account by third parties, and no documentation of Anthropic.

## Primary sources

- **MCP 2026-07-28:** [changes](https://modelcontextprotocol.io/specification/2026-07-28/changelog), versions, both transports, tools, cancellation, and parts of the base protocol. Of the authorization, only its scope.
- **MCP Python SDK at `v2.4.1`:** [README and versioning](https://github.com/modelcontextprotocol/python-sdk), the pages about client, transports, protocol versions, callbacks and OAuth, and [the client for Streamable HTTP](https://github.com/modelcontextprotocol/python-sdk/blob/v2.4.1/src/mcp/client/streamable_http.py) in its source, for logs and limits. For results, `session.py`.
- **`jsonschema` 4.26.0:** its source, for references and patterns.
- **Tavily:** [remote server](https://docs.tavily.com/documentation/mcp.md), [access without a key](https://docs.tavily.com/documentation/keyless.md), [credits](https://docs.tavily.com/documentation/api-credits) and [limits](https://docs.tavily.com/documentation/rate-limits), [privacy](https://www.tavily.com/privacy), and the published source of its server. **The remote server may differ from that source.**
- **Ollama:** [tool calling](https://docs.ollama.com/capabilities/tool-calling), chat, web search.
- **Other search services:** the pages in [C8](#c8-tavily-as-the-first-server), and the privacy notices of [Brave](https://api-dashboard.search.brave.com/documentation/resources/privacy-notice) and [Exa](https://exa.ai/privacy-policy).
- **Nexus:** the files linked above, at `f5de3c9`, whose code is that of `970c744`.

## Not done

- **No test, no inference, no MCP request, no search, no installation,** and nothing was changed in the running Nexus. Its private configuration and `.env` were not read.
- **Tavily's MCP address got one empty `GET`,** by the automatic check of the links in this document. It was refused with 405. No protocol message, key or text was sent.
- **`uv lock` ran in copies outside the repository,** to see which packages the SDK would add. It downloads descriptions of packages and installs nothing.
- **The number of packages was wrong in the second version:** 14, and not 13.
- No independent review.
- **The diagrams were not rendered,** only read.
- The estimate of the context is arithmetic with rounded values, and no measurement.
- Prices and terms are those of one day.
