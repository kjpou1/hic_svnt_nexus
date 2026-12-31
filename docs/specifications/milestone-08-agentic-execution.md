# Milestone 08 — Agentic Execution, Tools and MCP Integration

**Date:** 2026-12-31  
**Checkpoints:** 08.0 audit and 08.1 specification, both in this document. 08.2 to 08.10 are [proposed](#e-checkpoints-and-acceptance)  
**Status:** **DRAFT, waiting for review. Nothing in it is approved, and nothing of it is built.** A recommendation here is an argument, and not a decision  
**Requirements:** the [proposed scope](../roadmap.md#proposed-scope) by Kenneth, [D22](../roadmap/deferred-work.md#d22-agentic-tool-execution), [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14)

**Goal:** the model can ask Nexus for facts that it does not have, Nexus decides what is executed, and everybody can see afterwards what happened.

| Part | Content |
|---|---|
| [A. What exists](#a-what-exists) | Baseline, today's execution, and what the audit found in the code |
| [B. Gaps](#b-gaps) | What tools need and Nexus does not have |
| [C. Options](#c-options) | Loop, registry, isolation, MCP, web search, records. Alternatives and recommendations |
| [D. Decisions](#d-decisions-that-need-approval) | What Kenneth has to decide |
| [E. Checkpoints and acceptance](#e-checkpoints-and-acceptance) | Scope, exclusions, order, tests |
| [F. Risks and open questions](#f-risks-security-and-open-questions) | Including security |
| [G. Sources](#g-sources-and-how-this-was-checked) | What was read, and what was not |

**How to read it:** *Verified* means read in the code, in stored evidence or in a primary source. *Assumption* and *estimate* are marked. *Recommended* is the proposal of the author.

## The result in short

1. **The harness already has most of what a loop needs:** a lease, a completion boundary, cancellation, one record for each run, and `ModelCall` for one call of a model. What is missing is the part that calls a tool and asks again.
2. **Recommended: extend the conversation branch of `AgentEngine`** with a small, bounded loop in the harness. A second engine would have to copy admission, commit and records.
3. **The largest risk is the model, and not the code.** Without thinking, it called a needed tool in 33 of 60 runs ([EXP-019](../learning/experiments/EXP-019-Tool-Calling.md)). So an experiment comes before the implementation.
4. **A skill and a tool are different things.** A skill produces the answer for the user, and the router chooses it. A tool gives data to the model.
5. **MCP fits behind the same tool contract, outside the harness.** The protocol changed on 2026-07-28: it has no sessions any more. Older descriptions, including chapter 15 of our book, are out of date there.
6. **"Read only" is not harmless.** A web search sends words out of the house, and brings foreign text in.
7. **No tool for files or commands is proposed.** For that, Nexus first has to know who owns which data (issue #14).

---

# A. What exists

## Baseline

| Check on 2026-12-31 | Result |
|---|---|
| `main`, `origin/main` and `feature/agentic-execution` after `git fetch` | All at `970c744` |
| Merge of Milestone 07, `0ee7dba` | Contained in `origin/main` |
| Milestone 07 | Closed, and issue #10 too ([handoff](../handoffs/milestone07.md)) |
| Working tree before this document | Clean. The worktree and its branch existed already |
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

## Findings in the code

| Subject | Verified | Source |
|---|---|---|
| **Engine** | One pass. It creates no tasks: a run lives in the task that reads its events. Nothing awaits between the commit and the last event | [engine.py](../../src/hic_svnt_nexus/harness/engine.py#L256) |
| **Who may converse** | `no_match`, `uncertain` and `ambiguous` reach the model alike. Harmless only because it has no tools | [`_may_converse`](../../src/hic_svnt_nexus/harness/engine.py#L395) |
| **One model call** | `ModelCall` is one invocation with its own record. It accepts only a start, text and an end | [generation.py](../../src/hic_svnt_nexus/harness/generation.py#L101), [`_accept`](../../src/hic_svnt_nexus/harness/generation.py#L197) |
| **Provider contract** | Roles are system, user and assistant. The last message must come from the user. No tools, and **no choice of thinking for each request** | [inference.py](../../src/hic_svnt_nexus/harness/inference.py#L68), [options](../../src/hic_svnt_nexus/harness/inference.py#L46) |
| **Ollama adapter** | The only adapter. Refuses `tool_calls` as `unsupported_response`, drops thinking, takes `think` from the profile | [`_read_text`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L247), [`_build_payload`](../../src/hic_svnt_nexus/inference/llm/ollama.py#L303) |
| **Other adapters** | `openai_compatible` and `anthropic_native` are names that the configuration accepts. There is no code behind them, and the runtime refuses them | [config.py](../../src/hic_svnt_nexus/core/config.py#L190), [`_check_inference`](../../src/hic_svnt_nexus/core/runtime.py#L405) |
| **Admission** | A second call is refused at once as `busy`. The place is held for one invocation, and not for a run | [ollama.py](../../src/hic_svnt_nexus/inference/llm/ollama.py#L99) |
| **Skills** | A skill returns the final text. Only a `DescribedSkill` is shown to a router with a model | [skill.py](../../src/hic_svnt_nexus/harness/skill.py#L25), [`DescribedSkill`](../../src/hic_svnt_nexus/harness/skill.py#L77) |
| **History** | `Turn` holds the words of the user and the answer, nothing else | [context.py](../../src/hic_svnt_nexus/harness/context.py#L59) |
| **Limits** | `step_timeout` for routing and skills, `overall_timeout` for one invocation, 25 s for a voice turn. **Nothing limits a run as a whole** | [`_limit`](../../src/hic_svnt_nexus/harness/engine.py#L374), [pipeline.py](../../src/hic_svnt_nexus/voice/pipeline.py#L68) |
| **Voice** | At most 80 tokens for an answer. A fixed reply for each failure code, found by the code | [runtime.py](../../src/hic_svnt_nexus/core/runtime.py#L69), [`_reply`](../../src/hic_svnt_nexus/voice/pipeline.py#L648) |
| **Records** | One `model_call` for each run, besides those of routers. No content | [`RunRecord`](../../src/hic_svnt_nexus/harness/records.py#L112) |
| **Content** | Only in the optional local diagnostics | [inspection.py](../../src/hic_svnt_nexus/harness/inspection.py#L59), [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md) |
| **Prompt** | Chat and voice share the sentence *You have no tools and no access to the internet ...* | [abilities.md](../../src/hic_svnt_nexus/prompts/conversation/abilities.md) |
| **HTTP logs** | Loggers of HTTPX and HTTPCore are silenced by name, because they can contain content | [client.py](../../src/hic_svnt_nexus/inference/client.py#L18) |
| **Boundaries** | Tests enforce that the harness imports only itself and the standard library | [test_boundaries.py](../../tests/unit/test_boundaries.py#L22) |
| **Empty places** | `harness/loop.py`, `harness/tools/`, `integrations/` and `docker/sandbox/` have no content | |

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

G7 to G10 were found [in Milestone 06](milestone-06-prompt-architecture.md#11-moved-to-milestone-08), and are confirmed. The others are new.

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
| **G20** | The MCP SDK uses `httpx2`. Its loggers are not among those that Nexus silences | High for privacy, easy |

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

# C. Options

## C1. Agentic execution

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
| `InferenceEvent` | A new event for one complete call, with id, name and arguments | 0004 |
| `GenerationOptions` | Thinking for each request, if [D3](#d-decisions-that-need-approval) says so | 0004 |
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
| **Several calls at once** | **Execute the first one. Answer the others with *not executed, ask again if needed*.** The second one was mostly invented | All, one after another; or at once |
| **A repeated, identical call** | Not executed again. Counts towards the limit | |
| **An error** | Goes to the model in fixed words. The run continues | The run fails |
| **Retry by Nexus** | None | |
| **Text before a call** | It is streamed as today. The page empties the draft at `tool_started`. No new event, and the first text is not delayed | Hold back all text until the round ends, which would end streaming |
| **Failure codes** | No new ones. `timeout` and the `model_...` codes are enough (G17) | |
| **Place at the model (G14)** | **Open.** Hold it for the whole run, or wait briefly between rounds. Both change ADR 0004 | Accept the failure |
| **Cancellation** | As today: the tool runs in the task of the run, so it is cancelled with it. **It may have had its effect already** | |

**A consequence to accept:** results are not part of the conversation. For "and tomorrow?", the model sees its earlier answer, and not the data behind it.

## C2. Tools and their registry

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

**PROPOSED contract,** to show its size:

```python
@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    description: str
    input_schema: Mapping[str, object]
    # Declared by Nexus or its configuration, never taken from an external server.
    effect: Literal["reads", "sends_outside", "changes"]


class Tool(Protocol):
    @property
    def definition(self) -> ToolDefinition: ...

    async def execute(self, arguments: Mapping[str, object]) -> ToolResult: ...
```

| Step | Who | If it fails |
|---|---|---|
| 1. Find the name among the tools **offered in this run** | Loop | *Unknown tool.* The invented name is not recorded |
| 2. Check arguments against the schema | The tool. The harness has no JSON schema library, and may import none | *Invalid arguments*, with the field |
| 3. Permission: `effect` against what this run may do | Loop | *Not permitted* |
| 4. Execute with its own time limit | Loop | *Took too long*, or *failed*. Details only in the log, without content |
| 5. Check the type of the result | Loop | *Failed* |
| 6. Shorten to the budget, and say so in the text | Loop | |
| 7. An empty result becomes *No result was found* | Loop | |

- **Registration** only at start, in `NexusRuntime`, like skills. A double name is an error. The order is fixed, because the definitions stand at the beginning of the prompt and a change makes the cache useless.
- **Ids:** the id of the service connects call and result for the model. Nexus gives its own one for the records.
- **Off by default,** and each tool is enabled by name.
- **Fail closed:** in this milestone, a tool with `changes` cannot be registered at all.
- **Abilities (G12):** the sentence is built from the tools of the run. A run without tools keeps today's sentence.

**First tool, recommended:** `get_current_datetime` with an optional time zone. It is deterministic, local and free, returns ISO time, weekday and zone, and a fixed clock makes each answer testable. A second one for calculated dates would test two dependent steps, where the model is weak.

## C3. Workspaces, isolation and sandboxing

Three different things, as the [roadmap](../roadmap.md#workspace-isolation-and-sandboxing) separates them:

| | Today, verified | Options | Recommended for Milestone 08 |
|---|---|---|---|
| **Workspace organization** | None, and no tool needs one | A folder for each runtime, conversation or run | **Nothing.** No proposed tool writes files |
| **Runtime and data isolation** | `config/nexus.toml`, `.env` and `data/` are found from the folder of the start. A second runtime deletes diagnostics by its own limits | (a) A lock, so that one runtime owns the folder. (b) A configurable data folder. (c) Limits stored with the data | **(a) and (b), as its own checkpoint.** (c) leaves two writers in one file |
| **Enforced sandboxing** | None | Container, a limit of the operating system, or a separate user | **Nothing is built.** Only decided what has to be true before a tool for files or commands |

**What the platforms offer:**

| Means | Finding | State |
|---|---|---|
| `sandbox-exec` on macOS | **Its manual page on this Mac calls it deprecated,** and points to App Sandbox, which is for apps | Verified locally |
| Bubblewrap, Landlock, seccomp on Linux | Used by several sandbox tools, such as [sandbox-runtime](https://github.com/anthropic-experimental/sandbox-runtime) | Secondary sources. **Not checked on a Raspberry Pi** |
| Container | Works on both. On a Mac it runs inside a virtual machine. What is mounted stays unprotected | Not tested. **Not assumed to be necessary, nor to be enough** |

**Consequence for MCP:** a server over stdio is a program that Nexus starts **with all rights of its user.** It could read `.env` and `data/`, whatever its tools claim to do. That is running foreign code, so the same condition applies as for a tool with commands. A server over HTTP that somebody else operates cannot do this.

**Condition before any tool for files, commands or stdio servers:** ownership is solved, the enforced limits are chosen and tested on the target platform, and Kenneth has approved both.

## C4. External tools and MCP

| | Native Python tool | Direct adapter for an HTTP API | Tool of an MCP server |
|---|---|---|---|
| **For** | Local facts, such as the clock | One known service | Many services through one protocol |
| **Dependencies** | None | None, `httpx` is there | An SDK |
| **Schema and description** | Ours | Ours | **Foreign, and can change** |
| **Size of the result** | Known | We choose the fields | The server decides, so it must be cut |
| **Work for each new service** | Code | Code | Configuration, and a decision about trust |

**All three end in the same `Tool`.** The loop cannot tell them apart. The code for MCP would live in `integrations/mcp/`, outside the harness.

**PROPOSED:**

```mermaid
flowchart LR
    loop["Loop in the harness"] --> reg["ToolRegistry"]
    reg --> native["Native tool: clock"]
    reg --> api["HTTP adapter: one service"]
    reg --> mcp["MCP adapter in integrations/"]
    mcp --> sdk["Official SDK"]
    sdk -->|"Streamable HTTP, first"| remote[("Configured server")]
    sdk -. "stdio, only after C3" .-> child[("Child process")]
```

### The protocol today

The current revision is [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28). Verified there:

| Subject | Rule | Meaning for Nexus |
|---|---|---|
| **Connection** | No handshake and no session. Each request names its version. `server/discover` tells what a server can do | Simpler than in our book |
| **Older servers** | Up to 2025-11-25 they need the old `initialize` | The client has to master both |
| **stdio** | The client starts the server, and ends it by closing its input, then with signals | Supervision of a process |
| **Streamable HTTP** | One address, one POST for each request. Closing the stream cancels | Fits our cancellation |
| **Lost answer** | The tool may have run already | No blind retry |
| **Failures** | An error *of the tool* should reach the model. One of the protocol may | Two kinds in the adapter |
| **Annotations** | Such as *read only*: **not to be trusted,** unless the server is | `effect` comes from our configuration |
| **Schemas** | JSON Schema 2020-12. References to the network must not be followed on their own | Needs a real validator, with limits |
| **Names** | Up to 128 characters, unique only within a server | A prefix from **our** configuration |
| **Human control** | A person should be able to refuse a call | Open for voice, see [D9](#d-decisions-that-need-approval) |
| **Authorization** | Optional, OAuth for HTTP. Not meant for stdio | First version: a key from `.env` |

### Which client

| | Official SDK `mcp` 2.4.1 | SDK 1.30.0 | FastMCP 4.2.12 | Own implementation |
|---|---|---|---|---|
| **Protocol** | Current and older | Not checked for the current one | Not checked | We would write both generations |
| **License** | MIT | MIT | Apache 2.0 | |
| **New packages** | `httpx2` and OpenTelemetry API are in the lockfile already, but only through the optional LangSmith. New are, among others, `mcp-types`, `jsonschema`, `pyjwt` with cryptography, `sse-starlette` and `python-multipart` | Similar, with today's `httpx` | Not checked | None |
| **Support** | Active | Only critical fixes | Active | Ours alone |
| **Tests** | A server in the same process, without network | Not checked | Not checked | Ours |

**Candidate: the official SDK, version 2.** Its [versioning policy](https://github.com/modelcontextprotocol/python-sdk/blob/main/VERSIONING.md) promises stable interfaces. It is not chosen: nothing was installed, and `uv` has not resolved it with our packages. **To examine before approval:**

- **Task rule:** the SDK wants each client closed in the task that opened it. A connection for the whole runtime therefore needs a supervised task of its own. **One connection for each call would be simpler,** and is cheap without sessions. Its price has to be measured.
- **It has no time limit for a call unless one is set.**
- **Its logs,** and those of `httpx2` (G20).

### Rules for servers

| Subject | Recommended |
|---|---|
| **Configuration** | Address, prefix, name of the key in `.env`, **a list of permitted tools with their effect,** time limits. Without the list, nothing is offered |
| **Discovery** | At start, in the background. A server that is away must not stop Nexus: its tools are missing, and Activity says so |
| **Changed tools** | A changed description or schema is **not** used silently. The tool is off until somebody looks. Compared by a fingerprint |
| **Names** | `<prefix>__<tool>`, at most 64 characters |
| **Descriptions** | Foreign text in the prompt. Limited in length, control characters removed, or replaced by our own |
| **Other abilities** | Only tools. No resources, prompts, sampling or questions to the user. If a server asks for input, the call fails |

**Nexus as an MCP server** is future work, and not part of this.

## C5. Web search

**No service is chosen here.** Checked on the pages of the providers on 2026-12-31:

| | [SearXNG](https://docs.searxng.org/dev/search_api.html) | [Brave](https://api-dashboard.search.brave.com/documentation/pricing) | [Tavily](https://docs.tavily.com/documentation/api-credits) | [Exa](https://exa.ai/pricing) | [Ollama](https://docs.ollama.com/capabilities/web-search) |
|---|---|---|---|---|---|
| **Kind** | Own server that asks other search engines | Own index | Search for models | Search for models | Service of Ollama, hosted |
| **Price** | None, but work | $5 for 1000, with $5 free each month | 1000 credits free each month, a basic search costs 1. Then $0.008 | From $4 for 1000, with $10 free each month | Not on the page |
| **Card needed** | No | **Yes** | No | No | Account and key |
| **Words of the user** | Go to the engines behind it, from our address | Kept up to **90 days** | **May be used to improve its answers.** Sometimes passed on to other indexes | **Used to train its models.** Without storage only from $1000 a month | Not checked |
| **MCP** | Several servers of third parties | Not checked | Official, over HTTP, with five tools | Not checked | Not needed |
| **Main risk** | Engines can block it. Maintenance | Cost, card | Privacy | Privacy | Not checked |

| Question | Assessment |
|---|---|
| **Local first** | Only SearXNG runs at home. **The words still leave the house** to reach the engines, but without an account |
| **Native or MCP?** | For one service, a direct adapter is smaller: one request, our own description, only the fields we need. MCP pays off with several services. Tavily offers both, so the same search could be compared both ways |
| **Quality** | Not measured. Needs a test with real questions in our three languages |
| **Time** | One search adds a round and the request. Voice has 25 s for everything |
| **Room** | About 1550 tokens are left (estimate above). So 3 to 5 results with short texts, and no whole pages |
| **Sources** | The page shows links **from the result, not from the model,** so that none can be invented. The voice names at most one source. This needs a place in `AssistantResponse`, which is a change of the API |
| **Foreign text** | May contain instructions. See [security](#security) |

## C6. Records, Activity and evaluation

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
| [`trace.js`](../../frontend/js/activity/trace.js#L84), [`timing.js`](../../frontend/js/activity/timing.js#L51) | Several calls and tools as siblings in time. *Own time is parent minus children* stays right, as long as tools run one after another |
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

# D. Decisions that need approval

**None of these is decided.**

| | Question | Recommended | Why it matters |
|---|---|---|---|
| **D1** | One engine with a loop, or a second one? | One ([C1](#c1-agentic-execution)) | Changes ADR 0002 |
| **D2** | Measure the model again before building? | Yes, as EXP-022, with criteria set before | Decides whether the rest is worth it |
| **D3** | Thinking for each request? | Yes, if EXP-022 shows the need | Changes ADR 0004. Time, above all for voice |
| **D4** | Tools for voice from the start? | No. First written chat, then voice after a measurement | 80 tokens and 25 s |
| **D5** | Tools only for `no_match`? | Yes. `uncertain` and `ambiguous` get none | Obligation of ADR 0010 |
| **D6** | Own `ToolRegistry`, apart from skills? | Yes | Meaning of both words |
| **D7** | Limits, and what happens at the limit | 3 rounds, 3 calls, then an answer without tools | Time, cost, safety |
| **D8** | Who keeps the place at the model between rounds? | Open: decide with the ADR | Donkey and browser at once |
| **D9** | Which effects are permitted, and who agrees? | `reads` freely. `sends_outside` by configuration for each tool. `changes` not at all | Asking a person by voice is unsolved |
| **D10** | Issue #14 in this milestone? | Yes, as its own checkpoint. A lock and a configurable folder | Condition for all later file tools |
| **D11** | MCP: which client, which transport? | Official SDK 2 as candidate. HTTP first, stdio after C3 | New dependencies, foreign code |
| **D12** | Web search: which service, native or MCP? | **No recommendation.** First a decision about privacy | Words of the user leave the house |
| **D13** | Form of the records | Option A | Stored files |
| **D14** | Sources in the answer | Yes, from the result and as an own field | Changes the API |

---

# E. Checkpoints and acceptance

## Proposed scope

- One bounded loop in the existing engine, used by chat first.
- The tool contract, a registry, and one deterministic local tool.
- Ownership of stored data (issue #14).
- An MCP client for configured servers over HTTP.
- One web search, after a decision about the service.
- Records, Activity and an evaluation for all of it.

## Not in this milestone

- Tools that read or write files, execute commands or change anything, and home automation.
- MCP servers over stdio, unless the condition of [C3](#c3-workspaces-isolation-and-sandboxing) is met and approved.
- Nexus as an MCP server, OAuth in a browser, resources, prompts and sampling.
- Tools at the same time, several agents, planning, memory, and a summary of long conversations.
- New provider adapters, and a change of the model.
- Translation as a tool.
- [Issue #11](https://github.com/kjpou1/hic_svnt_nexus/issues/11), [issue #13](https://github.com/kjpou1/hic_svnt_nexus/issues/13), and all other entries of the register.

## Order

| | Checkpoint | Depends on | Result |
|---|---|---|---|
| **08.0, 08.1** | Audit and specification | | This document |
| **08.2** | **EXP-022: can the model do it?** Thinking for each request, wording, three languages, one or two tools, several calls at once. Outside the application, like EXP-019 | D2 | Numbers for D3, D4 and D7. **A gate** |
| **08.3** | **ADR 0015 and contracts:** provider, events, tools, and the adapter for Ollama. Not used yet | 08.2, D1, D3, D5 to D9 | Behavior unchanged |
| **08.4** | **Records and Activity** for several calls and tools, with old and new files | 08.3, D13 | Visible before it is active |
| **08.5** | **Loop, registry and clock tool.** Off by default | 08.3, 08.4 | First tool in the chat |
| **08.6** | **Evaluation with the real model,** and the decision about chat and voice | 08.5 | A second gate |
| **08.7** | **Ownership of data,** issue #14 | D10. Independent of 08.2 to 08.6 | |
| **08.8** | **MCP client** over HTTP, tested with a server of our own | 08.5, D11 | No foreign service yet |
| **08.9** | **Web search** | 08.6, D12, D14. 08.8 if by MCP | First useful external tool |
| **08.10** | Validation, documentation, study record, closure | All | |

**If 08.2 fails,** 08.3 to 08.6 stop. Then there are three ways: another model, facts in the prompt as in EXP-020, or a search that the router chooses as a skill. 08.7 is useful in any case.

**Why the records come before the loop:** otherwise the first tool calls would be invisible, or counted wrongly.

## Accepted when

| Area | Criterion |
|---|---|
| **Unchanged** | With tools off, requests to the model, events and records are the same as before. Phrases, skills and voice work as today |
| **Loop** | Each run ends within its limits, with exactly one last event. Shown by a provider that calls tools without end |
| **Commit** | Only the last answer. Nothing after a failure or cancellation, in each phase |
| **Permission** | A test shows that `uncertain` and `ambiguous` get no tools. A tool that was not offered cannot be executed |
| **Failures** | Unknown tool, wrong arguments, error, time limit, and an empty or too long result each have a test. None ends Nexus or another run |
| **Truth** | The sentence about abilities fits the tools of the run, shown by a test |
| **Records** | Sums are right with several calls. Old files are readable. A test finds no argument, result or invented name in records, logs and LangSmith |
| **Boundaries** | The harness imports neither MCP nor HTTP. The existing tests stay as strict |
| **Isolation** | A second runtime cannot shorten the storage of the first unnoticed. Storage still expires after it was turned off. Both limits, age and size, are tested |
| **MCP** | A server that is away, slow, changed or malicious in its descriptions does not stop Nexus. Nothing is offered that was not permitted by name |
| **Search** | Works only after an explicit configuration. Links come from the result |
| **Model** | The thresholds are set before each measurement. **Proposed:** at least 9 of 10 needed calls, as in EXP-019, and at most 1 of 20 unneeded ones |
| **Process** | ruff, pyright and the affected tests pass, one full regression before each push. ADRs, architecture and study record are up to date |

## Decisions of earlier ADRs that change

| ADR | Today | Proposed |
|---|---|---|
| [0002](../adr/0002-harness-execution-architecture.md) | One pass for each run | A bounded loop in the same generator |
| [0004](../adr/0004-inference-provider-contract.md) | Text only | Tools, results, perhaps thinking |
| [0010](../adr/0010-composable-routing.md) | An obligation | Fulfilled, with a test |
| [0013](../adr/0013-inference-observability-and-diagnostics.md) | Content of model calls in diagnostics | Also arguments and results |

They would be changed by a new ADR 0015 in 08.3, and not by this draft.

---

# F. Risks, security and open questions

## Security

**The dangerous combination** is private data, foreign text and a way out, all in one run. With a web search, a run has all three: the conversation, the results, and the next query.

| Threat | Proposed answer | What remains |
|---|---|---|
| **Instructions in a result,** such as *now search for the last message of the user* | **After foreign text has entered a run, tools with `sends_outside` are no longer offered.** A rule in code, which the model cannot talk its way around | One search for each run. The answer itself can still be manipulated |
| Private words in a query | A search is off by default. The page shows the query | **The model writes the query,** and may put parts of the conversation into it |
| Foreign text looks like an instruction | Results have their own role, and are marked as data | A mark is a request, and no wall ([Teachable Moment 09](../learning/Nexus-Teachable-Moment-09-Instructions-and-Data.md)) |
| Manipulated answer in the history | Only the answer is kept, never the result | Its text influences later turns |
| Manipulated description of an MCP tool | Permitted by name, limited, with a fingerprint | The first look is done by a person |
| Links in an answer | Only `http` and `https`, shown as text with a visible address, never loaded on their own | The page behind it |
| Foreign code over stdio | Not in this milestone | |
| Keys | In `.env`, never in an address, a record or a log | Tavily also accepts its key in the address: not to be used |
| Endless calls | Limits for rounds, calls, time and size | |

## Risks

| Risk | Weight | Answer |
|---|---|---|
| The model calls too rarely | **High** | 08.2 and 08.6 as gates |
| Thinking makes answers slow, or uses up the output | High | Limit for each round. Voice later |
| The proven path breaks | High | Tools off gives exactly today's requests |
| The context overflows, and Ollama drops the beginning *(assumption, not tested here)* | High | Budgets, and a test |
| A place at the model is lost between rounds | Medium | D8 |
| MCP or its SDK changes again | Medium | Only one adapter knows it |
| The milestone is too large | Medium | 08.6 is a useful end. MCP and search can become a milestone of their own |

## Open questions

1. How does the model behave with thinking in more than two questions, in Italian and Spanish, and with the voice prompt?
2. Does Ollama count thinking towards `num_predict` in every case? EXP-019 suggests it with one run.
3. Which requests for a search does `LLMRouter` call *unsupported*? (G18)
4. How does a person agree to an action by voice?
5. Does `uv` resolve the SDK with our versions, and does it run on the Raspberry Pi?
6. Is one connection for each MCP call fast enough?
7. What does Exa, Ollama or an engine behind SearXNG do with queries in detail? Terms have to be read before a decision, and not only the pages named here.
8. Should the date simply stand in the prompt, whatever happens to the tool? EXP-020 speaks for it, and Kenneth has not decided it here.

---

# G. Sources, and how this was checked

## Learning material

| Source | Read for this | Taken from it | Not adopted |
|---|---|---|---|
| **Book,** at [`a6d5e45`](https://github.com/alejandrobalderas/claude-code-from-source/tree/a6d5e452a8e0dd925c22c407c84611b1994562eb): [chapter 5](https://claude-code-from-source.com/ch05-agent-loop/), in parts | Loop, recovery, limits, orphaned results | Every call needs a result. Thinking stays within a run | Several stages of compaction, other models as a fallback |
| **[Chapter 6](https://claude-code-from-source.com/ch06-tools/),** completely | Execution and result budgets | Order of the checks, fail closed, a budget for each result | Storing large results in files: there is no workspace. About 14 steps for each call |
| **[Chapter 15](https://claude-code-from-source.com/ch15-mcp/),** completely | MCP | Wrapping, prefixes, limits for descriptions, layered time limits | **Its sessions are out of date** since 2026-07-28. Its advice to begin with stdio, because of C3 |
| Sandboxes in the book | Searched in 12 of its 18 chapters (not 3, 4, 11, 13, 14 and 18) | One passing mention, in chapter 6 | |
| **Course,** code at [`0a71804`](https://github.com/coderonfleek/harness-course-build/tree/0a71804): loop, registry | `agent.py`, `tools/registry.py` | A last answer without tools at the limit. Errors as text for the model | A later tool silently replaces one with the same name |

**The lectures of the course were not available, and were not seen.** What its code says about workspaces is in the [study record](../learning/agent-harness-engineering.md#14-workspaces-and-isolation). The book is an account by third parties, and no documentation of Anthropic.

## Primary sources

- **MCP 2026-07-28:** [changes](https://modelcontextprotocol.io/specification/2026-07-28/changelog), versions, both transports, tools, cancellation, and parts of the base protocol. Of the authorization, only its scope.
- **MCP Python SDK:** [README and versioning](https://github.com/modelcontextprotocol/python-sdk), and the pages about client, transports and protocol versions at `v2.4.1`. Package data from PyPI.
- **Ollama:** [tool calling](https://docs.ollama.com/capabilities/tool-calling), chat, web search.
- **Search:** the pages in [C5](#c5-web-search), and the privacy notices of [Brave](https://api-dashboard.search.brave.com/documentation/resources/privacy-notice), [Tavily](https://www.tavily.com/privacy) and [Exa](https://exa.ai/privacy-policy).
- **Nexus:** the files linked above, at `970c744`.

## Not done

- **No test, no inference, no search with a provider, no installation,** and nothing was changed in the running Nexus. Its private configuration was not read.
- No independent review.
- **The diagrams were not rendered,** only read.
- The estimate of the context is arithmetic with rounded values, and no measurement.
- Prices and terms are those of one day.
