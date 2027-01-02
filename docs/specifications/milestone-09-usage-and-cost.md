# Milestone 09: review of the records (R3), and usage of tokens (R4)

**State: R3 is accepted and closed by Kenneth on 2027-01-02.** The four [decisions](#decisions-of-kenneth) for R4 are approved as recommended. **R4.1 is built, and accepted by Kenneth on 2027-01-02.** **R4.2 is built, and accepted by Kenneth on 2027-01-02.** **[R6](#r6-what-a-request-cost), the cost, is built, and accepted by Kenneth on 2027-01-02.** **[R7](#part-3-usage-of-external-tools-r7), the configured credits, is built, and accepted by Kenneth on 2027-01-02.** **[R5](#r5-the-origin-of-a-request), the origin of a request, is built, and accepted by Kenneth on 2027-01-02.** **[Part 3](#part-3-usage-of-external-tools-r7), configured credits for external tools, is specified and not built.** This follows the [direction](../roadmap.md#direction-for-the-rest-of-milestone-09): native records first, LangSmith not expanded, no new tracing subsystem.

The code was read at `06a8e35`. **Shown by running it** means that made-up records went through the real functions. No stored records of Kenneth were read.

**The full regression for R4 to R7 [passed at `a5edd77`](../learning/experiments/EXP-025/regression-2027-01-02-a5edd77.txt)** on 2027-01-02. Where a validation below calls it outstanding, that was its state at that checkpoint.

## Part 1: what Nexus records (R3)

**Result: nothing found here needs another tracing subsystem.** Each model call and tool call of a run has an identifier, its relations, times and an outcome. The gaps are in adding up and in what is never written, and a second instrumentation would have them too.

### How the records are connected

| From | To | By |
|---|---|---|
| Request | Its model calls: routing, answer, skill | They are inside the [record of the run](../../src/hic_svnt_nexus/harness/records.py) |
| Tool call | The model call that asked for it, and the one that first got its result | `requested_by`, `result_sent_to` |
| Voice turn | Request | The identifier of the run. Two stores, which may expire at different times |
| Stored content | Model call | `call_id` and the identifier of the run |
| Line in the log, trace in LangSmith | Request | The identifier of the run |

### Gaps

| | Gap | Consequence | Where it belongs |
|---|---|---|---|
| **1** | **Tokens of routing are in no sum.** They are recorded, and *Diagnostics* shows them for each router. [`_summary`](../../src/hic_svnt_nexus/observability/activity.py) and `sumTokens` leave them out, on purpose since Milestone 06. *Shown by running it:* 900 tokens of routing and 300 of the answer give a sum of 300 | No place says what a request used | **R4, now** |
| **2** | **A call that was never sent counts as unknown usage.** One that is refused because the model is busy never reaches the service, and its record shows that: it has no provider. *Shown by running it:* the sum gets a ≥, although it is complete | A complete sum looks incomplete | **R4, now** |
| **3** | **Usage of a call that failed, timed out or was cancelled is lost.** Ollama reports it only at the end. Known since [ADR 0004](../adr/0004-inference-provider-contract.md) | Unknown, and shown like that. Harmless for a local model | Before any paid provider |
| **4** | **The model is the configured one,** and not what a service says it used | Enough today. A price needs to know which one was charged | Cost |
| **5** | **A record is written when the run ends.** If the process dies before that, the request is missing. Records that could not be stored are counted and logged, and Activity does not show that number | Sums over a period may lack requests without saying so | With sums over a period |
| **6** | **What a tool adds to the prompt is not counted separately** | See [tools](#tools) | Not solvable exactly |
| **7** | The Experiment Lab and the evaluations leave no record in Activity | Their usage is missing | R5 |
| **8** | Repeated attempts at a busy model are not recorded ([D34](../roadmap/deferred-work.md#d34-recording-the-attempts-at-a-busy-model)) | Time without an explanation. **No tokens,** because nothing was sent | Stays deferred |

**No gap:** LangSmith gets neither tools nor earlier model calls, [on purpose](../../src/hic_svnt_nexus/observability/langsmith.py). Its sums are therefore too small for a request with several calls. Activity is the place to look.

**R3 is closed with this review.** 1 and 2 are solved by part 2, and the others have their place.

## Part 2: tokens of a request, and what used them (R4)

**The records already have everything for this step.** Nothing new is stored, their format does not change, and older requests can be shown too.

### What belongs to what

The only thing with tokens is a model call. Everything above it is a sum.

| Group | Its calls |
|---|---|
| **Routing** | Of each router, also if routing was interrupted |
| **Answer** | Each round, in its order |
| **Skill** | The one call that a skill may make |
| **Request** | All of them, each exactly once |

- **Cached input is part of the input,** and never added to it.
- **Input is what the model was given, in all calls together.** With tools, a later call gets the earlier text again, and it counts again. The page says so.
- **Output may contain tokens that nobody sees,** such as for thinking.

### When a number is missing

| State | When | In a sum |
|---|---|---|
| **Reported** | The service counted, and the answer ended as it should. This includes one that was cut at the limit | Added |
| **Not sent** | The record names no provider, which Nexus does just before it asks the service, and the outcome is *busy*, *invalid request*, *cancelled* or *timeout*. **Any other outcome proves nothing** | Adds 0, and the sum stays complete |
| **Not reported** | Sent, but no count arrived: failed, cancelled, or left out by the service | Unknown: **≥** |
| **Not verified** | There is a count, but the answer did not end as it should | Shown beside the sum, and not added: **≥** |
| **Not recorded** | The record is too old to have all calls, or routing was interrupted and has no call | Unknown: **≥**, with the reason |

A sum says from how many calls it comes. If none is known, it is not known (—), and never 0. **0 means that it was reported, or that nothing was sent.** Input, cached input and output are judged separately, because a service may report only one of them.

### Tools

**A tool has no tokens of its own.** The model calls around it have them: one asked for the tool, and another read its result. The tab shows the tool between them, with both relations.

**Not proposed: a number for what a tool cost in tokens.** The difference between two calls also contains the model's own request, the repeated task, and the descriptions of tools that are no longer offered. It would look measured, and would be a guess.

### The tab

*Diagnostics | Execution | Performance | **Usage & Cost***, for requests and for voice turns:

```text
Usage & Cost                                  [Copy text] [Copy JSON] [Copy image]

Request     input 4,120 (cached 1,980)   output 212        from 3 of 3 model calls

Routing     Model call · <model>         input   910 (cached 880)   output  24
Answer      Model call 1 · <model>       input 1,120 (cached 700)   output  38
              Tool call 1 · search       1 credit, configured
                                         asked for by model call 1, read by model call 2
            Model call 2 · <model>       input 2,090 (cached 400)   output 150

Cost        Not recorded yet
```

The numbers are invented, and the page has them in a table. If a request used several models, a second table divides the sum by provider and model. The copy as JSON always has that division. **The line about cost stays until there is one,** so that its absence does not look like *free*. Speech recognition and speech output have no tokens, and the tab of a voice turn says so.

**Reused:** `createJoinedView` for both sides and the search for the other record, `listSteps` for the order, the three copies of 09.2e with their rules for privacy, and the styles. **New:** one module that adds up, one that draws.

### Checkpoints

| | Content | Changes |
|---|---|---|
| **R4.1** | **Built.** The tab for one request, with its copies. *Not sent* no longer makes a sum incomplete, in the table, *Diagnostics* and the CSV copy | Frontend only. Nothing in Python |
| **R4.2** | **Built, accepted.** *Not sent* in the totals of the page, which still say *from 1 of 2 model calls* for it. These totals get routing beside the answers, and a division by model. The present numbers keep their meaning | New fields in `GET /api/activity`. None is removed |
| **Then** | Cost. First the [requirements](#to-be-agreed-before-cost), then an ADR | Configuration and records |

Each ends with a manual review. **The filter for a model keeps its meaning in R4.2:** it selects requests by the model of the answer, and the totals have all calls of those requests, also those of a router with another model. The page says so. Today that is always the same one: routing and answers share the active profile.

### Acceptance criteria of R4.1

1. Each recorded model call is in exactly one group, and the sum of a request is the sum of its groups.
2. Unknown, *not sent* and a reported 0 look different, in the tab and in each copy.
3. Each sum says from how many calls it comes, for input, cached input and output separately.
4. Requests from before tools, from before purposes, with interrupted routing, without any model and with a skill are shown correctly.
5. A request and its voice turn show the same numbers.
6. Nothing that was said is shown or copied, and nothing more is stored.
7. Tests in Chromium, WebKit and Firefox.

### How it is built

- [`usage.js`](../../frontend/js/activity/usage.js) puts each call into its group and adds up. The page and the three copies are made from its result, so they cannot differ.
- **One definition of a sum for all views:** `sumTokens` in [`calls.js`](../../frontend/js/activity/calls.js).
- **A group follows from the place of a call in the record,** and not from its purpose, which earlier records do not have. The copies have the recorded purpose too.
- **Moved from the plan:** the totals of the page belong completely to R4.2, because Kenneth assigned everything about the whole page to it.

### Validation of R4.1

On 2027-01-02. **Automated,** affected tests only: 744 passed in Chromium, WebKit and Firefox, and the static checks had no findings. The records in them are made up, and their clipboard is simulated. Kenneth accepted it on the same day. **Outstanding:** the full regression. It was not run for R4.1, by decision of Kenneth, and the last one is that of [`d21fa9f`](milestone-09-workspaces.md#full-regression-r15).

### R4.2: totals of the page

- **`summary.usage` of `GET /api/activity`** has every model call of the selected requests, each once: in total, `by_purpose` and `by_service` (provider and model). Each sum says from how many calls it comes, and whether it is complete. `summary.model_calls_never_sent` is new too. No field was removed or has changed.
- **The page shows it below the summary,** closed at first, in *Tokens and cost by purpose and model*. *Verified tokens* above it stays without routing, and says so.
- **The backend adds up,** because the page has at most 200 requests, and the totals have all that were read. The rules are those of R4.1, so they exist twice: in [`activity.py`](../../src/hic_svnt_nexus/observability/activity.py) and `usage.js`. A test in the browser compares both for the same request.
- Like the summary, the totals follow the filters for time, model and client, and not the one for the outcome or the search for a run.
- **Copies have no totals of the page.**
- **Validated on 2027-01-02 with affected tests only:** 125 of the backend, and 312 in Chromium, WebKit and Firefox. The full regression is outstanding, as for R4.1.
- **Accepted by Kenneth on 2027-01-02, by using it:** the totals by purpose and by model agree with the sum, and requests that the deterministic `DateTimeSkill` answers add no tokens.

## R5: the origin of a request

**Built, and accepted by Kenneth on 2027-01-02.** The direction is that of [extension 1](milestone-08-agentic-execution.md#extension-1-resource-usage-and-costs): sums must not be mixed unnoticed.

| Origin | Which requests | In Activity |
|---|---|---|
| **Production** | Chat and voice | As before |
| **Experiment** | **A tool call in the Lab.** New: until now it left no record | A request from `lab` with one tool call |
| **Evaluation** | Those of `scripts/translation_evaluation.py` | **No.** They have the origin, and stay in the temporary file of the evaluation, as before |
| **Not recorded** | All from before R5. **Nobody guesses it afterwards** | As before |

- **The record has one new field,** `origin`, for requests and for refused ones. The version of the format stays 1, and earlier records stay readable. **An older Nexus skips the calls of the Lab as damaged lines,** because no model asked for them.
- **Only recorded.** It changes nothing about how a request is executed, and no client can choose it over HTTP.
- **A call in the Lab is stored with its tool, times, outcome and reason,** also if it failed or was cancelled. **Arguments and answers are not,** and its connection to a file that somebody keeps is not either.
- **Other experiments leave no record:** devices and speech have no model call and no tool call.
- **Activity has a filter *Origin*** beside the others. Like them, it applies to the summary and the totals too. Without it, *Requests* says *With 2 experiments*, because they are in all numbers, such as the average duration. Details and copies name the origin.
- **LangSmith gets neither the origin nor any experiment.**

**Validation on 2027-01-02.** Affected tests only: 767 of the backend, and 792 in Chromium, WebKit and Firefox. The full regression is outstanding, as for R4. **Accepted by Kenneth by using it:**

| Filter *Origin* | Requests | |
|---|---|---|
| Production | 4 | |
| Experiment | 1 | A tool call over MCP in the Lab. It adds no tokens of a model |
| All | 5 | The tokens agree: 4,306 input, of these 704 cached, and 193 output, from six model calls |

## R6: what a request cost

**Built, and accepted by Kenneth on 2027-01-02.** The decisions are in [ADR 0018](../adr/0018-cost-of-model-calls.md).

**A profile says what its calls cost.** For a local model:

```toml
[inference.profiles.ollama.cost]
basis = "zero_metered"
```

Prices need `basis = "estimated"`, a currency, the prices for a million tokens, and their date. See [`nexus.example.toml`](../../config/nexus.example.toml).

| On the page | Meaning |
|---|---|
| **Zero metered** | Somebody has said that nobody counts these calls. Not the same as free |
| **0.0066 USD estimated** | Reported tokens times the configured prices. No bill |
| **Not known** | No prices, or no reported tokens. **Also each tool call that may have been executed** |
| **Not recorded then** | The request is from before R6 |
| **≥** | Something else is not known, so it was at least this |

- **Where:** in *Usage & Cost* for the request and each model call, in its copies and the CSV, and in the totals of the page by purpose and by model. The duration of the request stands beside its cost. Its parts stay in *Performance*.
- **The same filters** as for tokens, with the one for the origin.
- **Calls that were never sent cost nothing,** and do not make a sum incomplete.
- **Not included:** costs of tools, which get credits with [R7](#part-3-usage-of-external-tools-r7); amounts that a service reports; budgets; conversion of currencies.

**Validation on 2027-01-02.** Affected tests only: 693 of the backend, and 507 in Chromium, WebKit and Firefox. The full regression is outstanding, as for R4 and R5. **Accepted by Kenneth by using it:** all seven new model calls are zero metered, 45 earlier ones stay without a recorded cost, and the cost of tools over MCP stays not known.

## Decisions of Kenneth

Approved on 2027-01-02.

| | Question | Decision |
|---|---|---|
| **1** | Does the sum of a request contain routing? | **Yes,** as a group of its own, so that the answer can still be read alone. The column of the table keeps its meaning until R4.2 |
| **2** | Does a call that was never sent keep a sum incomplete? | **No.** It is known that it used nothing. This changes a ≥ in existing views |
| **3** | Do tools get a number of tokens? | **No,** only their relations |
| **4** | Does the tab come before there is any cost? | **Yes,** with the line *Not recorded yet* |

## To be agreed before cost

**Answered with [R6](#r6-what-a-request-cost) and [ADR 0018](../adr/0018-cost-of-model-calls.md).** Kept as it was asked. Not needed for R4.1 and R4.2. The rules of [extension 1](milestone-08-agentic-execution.md#extension-1-resource-usage-and-costs) are approved: measured, estimated, zero metered or unknown, never mixed, and unknown never 0. **Open:**

- **Where *zero metered* is declared,** such as in the profile of a local model. It must not be assumed from an address.
- **Where prices come from, and in which currency.** By hand in a file with a date is the simplest. Loading them from the network was ruled out.
- **What a record keeps:** the cost, its basis and the version of the prices, at the time of the run. Otherwise a new price would change the past.
- **Older requests:** they have tokens and no cost. Proposed: they stay *not recorded*.
- **External tools:** what they use is the subject of [part 3](#part-3-usage-of-external-tools-r7). What a credit costs depends on the plan, and belongs here.

## Part 3: usage of external tools (R7)

**Decided by Kenneth on 2027-01-02, after the [investigation](#investigation-the-foundation-for-later): a reduced scope.** A person may configure how many credits one call of an MCP tool uses. Nexus records that number with each call, and adds it up. **Built, and [accepted by Kenneth](#validation-of-r7) on 2027-01-02.**

**Not part of it:** adapters for providers, reading usage from answers, prices, and a subsystem for accounting.

### Configuration

In `config/mcp.toml`, beside the permissions of the tools, and on the Settings page beside each tool:

```toml
[servers.tavily.tools.credits_per_call]
tavily_search = 1
```

| Rule | Why |
|---|---|
| **Without an entry, a tool is not configured.** That is not 0 | Nobody has said that it is free |
| 0 is allowed, if somebody writes it. Otherwise a finite number, not negative, also with decimals | |
| It permits nothing, and no permission depends on it. Permitting a tool again keeps it | Two different questions |
| A new address of the server removes it, like the permissions | It was meant for another service |
| **One number for each tool,** whatever the arguments | Kept simple on purpose. An *advanced* search of Tavily uses 2 credits, and would be recorded with 1 |

### Record

`ToolCallRecord` gets `configured_credits: float | None = None`. The name says what it is, also in the file and in each copy.

- **The number is the one that was valid when the call began.** It is stored with the call, so a later change of the configuration changes no record.
- **It is not part of the definition of the tool.** That is what a person has permitted, what is compared before each call, and what a model reads.
- **Each call that began gets it,** also if it failed or its outcome is unknown, because the service may have counted it. **One that was not executed gets none.**
- **Earlier records stay valid.** They have no number, and the version of the format stays 1. In a record, *not configured* and *older than this* look the same, so the page says *no credits recorded*, which is true for both.
- LangSmith gets no tool calls, and so none of this.

### Usage & Cost

- **Each tool call shows its credits,** such as *1 credit, configured*. The request shows their sum.
- **The page and each copy say: configured by you, and not reported by the service.**
- **A call without a number makes the sum incomplete,** as for tokens: *≥ 2 credits, from 2 of 3 calls*. Calls that were not executed do not count for that.
- **Credits of different servers are never added to each other,** because a credit of one service is not one of another. Each server has its own sum.
- **The credits replace the words *no tokens of its own*,** by decision of Kenneth on 2027-01-02. The cost of a tool stays *not known*, because credits are no money.
- Text, JSON, image, and the CSV and JSONL copies of requests have it too, through what exists.

**The totals of the page have the credits by server too,** beside the tokens by purpose and model of [R4.2](#r42-totals-of-the-page), for the same selected requests and by the same rules: from how many calls, ≥ if some have no number, and no sum over several servers. Added by Kenneth on 2027-01-02. **Nothing else is added:** the number still comes only from *credits per call*.

**The server is read from the name of the tool,** such as `tavily__tavily_search`, because the name of a server never has two underscores. Calls by hand in the Lab are counted too, and the filter *Origin* separates them.

### Acceptance criteria of R7

1. Without a configuration, nothing is recorded as 0, and nothing else changes.
2. After a change of the configuration, earlier calls keep their number and new ones get the new one.
3. Records from before are shown, and are not taken for 0.
4. Failed, unclear and not executed calls follow the rules above.
5. Two servers have two sums, for a request and in the totals of the page. The totals agree with the sum of the requests.
6. The Settings page keeps the numbers when a permission changes.
7. The [rules for settings](../../AGENTS.md#configuration-changes) are followed: example file, `docs/configuration.md` and tests. **An older Nexus refuses a `mcp.toml` with this entry,** because it allows no unknown settings.

### Validation of R7

On 2027-01-02. Affected tests only: 648 of the backend, and 501 in Chromium, WebKit and Firefox. The full regression is outstanding, as for R4 to R6. **Accepted by Kenneth by using it:**

| | Recorded |
|---|---|
| **Origins** | The browser, the Donkey and the Lab, with one call of Tavily and one configured credit each |
| **Totals of the page** | 5,137 input tokens, 9 of them cached, and 240 output tokens. Six model calls, all zero metered. Three credits of Tavily. **They agree exactly with the requests** |
| **Image** | The PNG has the usage, and says where the credits come from. **Also copied in the [real Safari](milestone-09-calls-in-activity.md#the-real-safari)** |

**Corrected with R7:** since R5, the Lab imported the records of the harness, against the [rule for the Lab](../../src/hic_svnt_nexus/lab/README.md). The focused tests of R5 did not include the one that checks it. Now the [route of the Lab](../../src/hic_svnt_nexus/backend/routes/lab.py) makes the record, and the rule is unchanged.

### Investigation: the foundation for later

**Kept by decision of Kenneth.** What follows from here to the end describes what was found, and a larger contract that is **not adopted**. It is the starting point if usage is ever read from a service.

### What was examined

On 2027-01-02, without calling a tool and without using a credit:

- The 13 complete answers that the Lab recorded for [EXP-022](../learning/experiments/EXP-022-MCP-Tavily.md), with the definition and the arguments of each call
- The list of tools that `mcp.tavily.com` advertises now (`tavily-mcp` 4.2.4), asked for without a key
- The public documentation of Tavily, and the way of an answer through the code at `bf4d841`

### What Tavily reports

| Tool | `include_usage` advertised | Credits, by the [published rules](https://docs.tavily.com/documentation/api-credits) |
|---|---|---|
| **`tavily_search`** | **No** | 1, or 2 if `search_depth` is *advanced* |
| `tavily_extract` | Yes | 1 or 2 for each 5 pages that succeeded |
| `tavily_crawl` | Yes | Those of map and extract together |
| `tavily_map` | Yes | 1 or 2 for each 10 pages |
| `tavily_research` | No | Dynamic, between a minimum and a maximum |

- **The one tool that Nexus uses today cannot be asked for its usage.** The schema of the search forbids other arguments, so Nexus refuses `include_usage` itself, before any contact. *Shown by running the check.* The REST API of Tavily does have it for the search. The MCP server does not pass it on.
- **The definition of the search has not changed** since it was recorded: the fingerprint is the same.
- **All 13 answers have `request_id`, `response_time` and `auth_mode`, and none has `usage`.** The `_meta` of the protocol names only the server and its version.
- **Documented form, where it is supported:** `"usage": {"credits": 1}`. **A reported 0 does not mean free:** extract and map count in steps of 5 and 10 pages, so a later call may carry the credit of earlier ones. Only the sum of several calls is right.

**Not established:** the real form of `usage` in an answer over MCP, and whether the header `DEFAULT_PARAMETERS`, which the documentation has for other arguments, would also turn it on for the search. Both need a [real call](#open-before-the-larger-contract).

### Where the information is lost

| Step | What happens | Usage |
|---|---|---|
| [`_convert`](../../src/hic_svnt_nexus/integrations/mcp/client.py) | Removes the key, cuts only the text, keeps `structured` and `raw` whole | **Still there** |
| `McpServers._call` | Adds the times | Still there, with the arguments and the definition beside it |
| `AgentLoop._execute` | Turns the result into text for the model | **Lost:** only outcome, reason, text and *cut* go on |
| `ToolCallRecord`, the file, Activity | | Never had it |

So shortening destroys nothing that could not be read before it. Three cases have no result at all: an answer above 2 MiB, one that is invalid, and a contact that broke off. Their usage is unknown. The Lab shows everything, and HTTP headers are read by nobody.

### Larger contract, not adopted

In [`harness/tools/contract.py`](../../src/hic_svnt_nexus/harness/tools/contract.py), without any word about MCP or Tavily:

```python
@dataclass(frozen=True, slots=True)
class UsageMeasurement:
    unit: str  # "credits", "tokens", "requests", "pages"
    amount: float  # Finite and not negative.
    basis: Literal["reported", "calculated", "estimated"]
    source: str  # The rule with its version, such as "tavily.search/1".


@dataclass(frozen=True, slots=True)
class ToolUsage:
    state: Literal["measured", "unknown", "not_applicable"]
    measurements: tuple[UsageMeasurement, ...] = ()  # Only if measured, and then not empty.
```

`ToolResult` and `ToolCallRecord` each get `usage: ToolUsage | None = None`.

| Word | Meaning | Example |
|---|---|---|
| **Reported** | The service said so, for this call | `usage.credits` of an extract |
| **Calculated** | A published rule, and everything it needs is known | A search that names its `search_depth` |
| **Estimated** | The same, but something had to be assumed | A search without `search_depth`: the documented default is assumed |
| **Unknown** | It may have used something | No rule, an unclear outcome, an unusable answer |
| **Not applicable** | Nothing is counted. **Declared by the tool, and never concluded from silence.** Also a call that was never executed | The clock |
| *None* | The record is older than this contract | |

- **No amount of money, no price and no currency.** What a credit costs depends on the plan.
- **Units are never converted or added to each other,** and reported, calculated and estimated amounts get sums of their own.
- **Tokens that a tool reports are its own.** They stay with the tool, and never enter the sum of the model calls. What a result adds to the prompt is in the input of the next model call already.
- **Each tool call counts once.** That it was called is known from the record, so *1 request* is not added as a measurement.

### Where it belongs

**In `McpServers._call`,** right after the answer. There, the result is complete, the key is removed, and the arguments are known. The Lab and the agent both go this way, so the Lab shows the same usage that is recorded.

```text
server -> _convert -> McpServers._call: read the usage -> ToolResult.usage
                                                            |-> Lab: shown
                                                            '-> AgentLoop: ToolCallRecord.usage
                                                                then shorten the text for the model
```

- **The loop only copies.** If a call began and there is no usage, it writes *unknown*. So a cancelled, failed or unclear call is unknown too.
- **Reading the usage can never fail a call.** An unexpected form gives *unknown*, and a line in the log without content.

### Declarative or an adapter

| | Declarative: a path in the configuration | **Small adapter for each provider** |
|---|---|---|
| **Example** | `usage.credits` is *credits* | A function: arguments and result in, `ToolUsage` out |
| **Reported values** | Yes | Yes |
| **Tavily's search** | **No:** there is nothing to read | Yes, by the published rule |
| **Steps, defaults, versions of rules** | No, or a small language of its own | Yes, and tested |
| **New provider** | No code | About 30 lines and a fixture |
| **Mistakes** | In the private file of a user, unseen | In the repository, reviewed |

**Recommended: adapters,** in a new `integrations/mcp/usage.py`, with a shared function that reads one number at a path. The declarative form can do nothing for the only tool in use. If several providers later need only a path, that function can become configurable.

**An adapter is chosen by the configured origin,** `https://mcp.tavily.com`. The name of a server is free, and what a server says about itself is not to be trusted. Any other server is *unknown*.

### Privacy and storage

- **Only unit, amount, basis and source are stored.** All words come from our adapters and are checked by the writer like every other field. No text of the server gets in.
- **LangSmith stays unchanged:** it gets no tool calls, and so no usage.
- **`request_id` is not stored at first.** It is useful for the support of Tavily, but it connects a local record with a query that Tavily may keep. The Lab shows it.
- **Historical records stay valid.** The field is optional, the version of the format stays 1, and an older Nexus ignores it. Their usage cannot be calculated later, because arguments were never stored.

### What is not recommended

| | Why not |
|---|---|
| **The header `DEFAULT_PARAMETERS`** | Not shown to work for this, and own headers would need a change of [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md) |
| **The address `/usage` of the API** | Another origin, to which the key must not go (ADR 0015). It has only sums of a period, and not what a call used |
| **Calling the REST API instead of MCP** | A second integration beside the one that exists |

### Questions for the larger contract

**Not decided,** except that nothing of it is built now, and that this work is R7.

| | Question | Recommended |
|---|---|---|
| **1** | Adapter or declarative? | **Adapter,** chosen by origin |
| **2** | Show the credits of a search although Tavily does not report them? | **Yes,** marked as calculated or estimated, and never as reported |
| **3** | May Nexus add `include_usage` itself where a tool advertises it? | **Yes, but later.** The agent uses only the search today. It changes what is sent, so the Lab has to show it |
| **4** | Store `request_id`? | **No** |

### Order of the larger contract

1. **Contract, record, file and reader,** with *unknown* for every MCP tool. Nothing visible changes
2. **The adapter for Tavily's search,** and usage in the Lab
3. ***Usage & Cost* shows it** beside each tool call, and sums by unit and basis. *Cost: Not recorded yet* stays
4. *Later:* `include_usage` for extract, crawl and map, sums over a period, and cost

### Open before the larger contract

**One call in the Lab, by Kenneth:** `tavily_extract` with `{"urls": ["https://example.com"], "include_usage": true}`. It uses at most one credit, and shows the real form of `usage`. **The reduced scope does not need it.**
