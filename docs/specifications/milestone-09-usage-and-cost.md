# Milestone 09: review of the records (R3), and usage of tokens (R4)

**State: R3 is accepted and closed by Kenneth on 2027-01-02.** The four [decisions](#decisions-of-kenneth) for R4 are approved as recommended. **R4.1 is built, and accepted by Kenneth on 2027-01-02.** R4.2 and cost are not started. This follows the [direction](../roadmap.md#direction-for-the-rest-of-milestone-09): native records first, LangSmith not expanded, no new tracing subsystem.

The code was read at `06a8e35`. **Shown by running it** means that made-up records went through the real functions. No stored records of Kenneth were read.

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
              Tool call 1 · search       no tokens of its own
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
| **R4.2** | *Not sent* in the totals of the page, which still say *from 1 of 2 model calls* for it. These totals get routing beside the answers, and a division by model. The present numbers keep their meaning | New fields in `GET /api/activity`. None is removed |
| **Then** | Cost. First the [requirements](#to-be-agreed-before-cost), then an ADR | Configuration and records |

Each ends with a manual review. R4.2 also has to decide what the filter for a model means, because it selects requests by the model of the answer and not by that of a router. Today that is always the same one: routing and answers share the active profile.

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

## Decisions of Kenneth

Approved on 2027-01-02.

| | Question | Decision |
|---|---|---|
| **1** | Does the sum of a request contain routing? | **Yes,** as a group of its own, so that the answer can still be read alone. The column of the table keeps its meaning until R4.2 |
| **2** | Does a call that was never sent keep a sum incomplete? | **No.** It is known that it used nothing. This changes a ≥ in existing views |
| **3** | Do tools get a number of tokens? | **No,** only their relations |
| **4** | Does the tab come before there is any cost? | **Yes,** with the line *Not recorded yet* |

## To be agreed before cost

Not needed for R4.1 and R4.2. The rules of [extension 1](milestone-08-agentic-execution.md#extension-1-resource-usage-and-costs) are approved: measured, estimated, zero metered or unknown, never mixed, and unknown never 0. **Open:**

- **Where *zero metered* is declared,** such as in the profile of a local model. It must not be assumed from an address.
- **Where prices come from, and in which currency.** By hand in a file with a date is the simplest. Loading them from the network was ruled out.
- **What a record keeps:** the cost, its basis and the version of the prices, at the time of the run. Otherwise a new price would change the past.
- **Older requests:** they have tokens and no cost. Proposed: they stay *not recorded*.
- **External tools (R7):** whether a server reports credits is not checked. To find out needs a real call.
