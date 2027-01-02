# Milestone 07 — Execution Architecture and Reusable Entry Points

**Date:** 2026-12-31  
**Checkpoints:** 07.0 audit, 07.1 specification, 07.1a navigable architecture documentation, 07.2 runtime lifecycle and ADR 0014, 07.3 recorded configuration of an evaluation, 07.4 data for the page, 07.5 execution flow, 07.6 performance, 07.7 validation and closure  
**Status:** **07.1a and 07.2 to 07.6 are accepted, with the [merge of the other branch](#integration-with-featuresettings-and-activity-controls), and decisions [D1 to D7](#d-decisions) are approved,** by Kenneth on 2026-12-31. **The milestone is closed:** accepted by Kenneth on 2026-12-31 after the [independent review](milestone-07-code-review.md), and merged into `main` as `0ee7dba`. **The live validation with the browser and the Donkey is pending on `main`.** [Handoff](../handoffs/milestone07.md)  
**Requirements:** [issue #10](https://github.com/kjpou1/hic_svnt_nexus/issues/10), in the register as [D29](../roadmap/deferred-work.md#d29-execution-pipelines-and-entry-points)

**Principle, by Kenneth:** *We are not trying to make the architecture more complicated. We are trying to make the architecture we already built visible, understandable and navigable.*

**Goal:** everybody can see how a request enters Nexus, which configuration applies to it, what was executed, and where the time went.

| Part | Content |
|---|---|
| [A. What exists](#a-what-exists) | What the audit established, and where it is documented |
| [B. Problems and gaps](#b-problems-and-gaps) | What the audit found |
| [C. Proposal](#c-proposal) | The smallest changes that close these gaps |
| [D. Decisions](#d-decisions) | What Kenneth decided |
| [E. Checkpoints, tests and acceptance](#e-checkpoints-tests-and-acceptance) | Order of work |

## The result in short

1. **A reusable entry point without HTTP or hardware exists already:** `NexusRuntime.text_engine.open_run(RunRequest)`. The evaluation uses it today. It was not documented as an interface before 07.1a.
2. **There is one harness.** No caller has its own engine, routing, skills or prompts. A formal pipeline abstraction would solve no problem that was found.
3. **The evaluation changes the configuration and does not say so in its results.** This is the clearest defect.
4. **Nearly everything for the two new views is recorded already.** No new measurement is needed. Four stored fields are not passed on to the page, and a request does not lead to its voice turn.
5. **Adding up the recorded times would count some of them twice.** In the stored evaluation, the sum was up to 2.0 times the real duration.

---

# A. What exists

**The permanent documentation has the facts, the diagrams and the references to the source.** They are not repeated here, so that there is only one description to maintain.

| Question of the audit | Answer in short | Documented in |
|---|---|---|
| Entry points | Browser, Donkey, evaluation and any program. All call `AgentEngine.open_run()` | [Execution entry points](../architecture.md#2-execution-entry-points) |
| Construction and ownership | `NexusRuntime` creates everything once. Two engines share all parts but the generation policy | [Runtime composition](../architecture.md#1-runtime-composition) |
| Request and conversation | `RunRequest`, a lease for each run, `RunContext` | [Execution](../components/execution.md#the-request) |
| Configuration | Resolved once. Router, provider and model change only with a restart | [Configuration and policies](../architecture.md#configuration-and-policies) |
| Life of a request, with cancellation, failure and cleanup | One task, one lease, one record at the very end | [Inside the harness](../architecture.md#3-inside-the-harness), [errors](../architecture.md#errors-cancellation-and-completion) |
| Routing, skills, inference | Phrases, then `LLMRouter` if enabled. Every call of a model goes through `ModelCall` | [How a skill is found](../architecture.md#how-a-skill-is-found), [routing](../components/routing.md) |
| Voice, language, playback | Five stages. The harness is one of them | [A request from the Donkey](../architecture.md#a-request-from-the-donkey) |
| Records and identifiers | `run_id` for a request, `call_id` for a model call. A voice turn names its run, and not the reverse | [What the records say](../architecture.md#what-the-records-say-about-it) |
| Evaluation | Its own runtime, with changed settings | [An evaluation](../architecture.md#an-evaluation), and below |
| Data for the new views | Nearly all of it exists | [Part B](#what-the-views-need-and-what-there-is) |

## What the evaluation changes

Checked by comparing the settings before and after `prepare_settings`:

| Setting | Becomes | Reason |
|---|---|---|
| **`routing.llm.enabled`** | **`true`**, default is `false` | Otherwise no translation is ever routed |
| `inference.enabled` | `true` | The model is asked |
| `devices`, `voice` | No devices, voice off. `voice.languages` stays | No hardware |
| `skills.*.voice_mode`, `voices` | Default, empty | Voices need speech |
| `observability.jsonl`, `inference_diagnostics` | On, in a temporary folder, up to 50 MB | The runner reads its facts there |
| `observability.langsmith` | Off | Nothing leaves this computer |
| `backend` | Defaults | No server |
| `assistant.max_conversations` | Number of requests | No conversation is discarded |

**What it does differently from the chat without any setting:** no HTTP, a new conversation for each request, a warm-up, no two requests at once, no `.env` for the runtime. It uses the text engine, so **it says nothing about the voice engine.**

---

# B. Problems and gaps

| | Finding | Weight |
|---|---|---|
| **G1** | **The result file does not say that `LLMRouter` was turned on,** nor name any other change. The benchmark says so by hand ([README](../../evals/benchmarks/translation/README.md)) | **High.** Nobody could reproduce a result from its file alone. **Closed by 07.3** |
| **G2** | The same file lacks settings that influence answers: limits of output and history, policies of skills, time zone, and the name of the engine | Medium. **Closed by 07.3,** except the time zone, which is [withheld](#c2-recorded-configuration-of-an-evaluation-g1-g2) |
| **G3** | The programmatic entry point was not documented as an interface. One had to read the evaluation to find it | Medium. **Closed by 07.1a** |
| **G4** | Start and stop were written twice, and differently. In [`execute`](../../scripts/translation_evaluation.py#L285), `start()` was outside `try`, so a failed start would not have been cleaned up. The server did it right | Low. **Closed by 07.2** |
| **G5** | The events are enough for the answer and the outcome of a run. Times, routing and model calls are only in the record, and it goes only to observers. So the evaluation waits for a file to get them | Low. It works, and one caller needs it |
| **G6** | **Activity shows a request as *completed* if nobody could answer it.** `response` is stored, but [`StoredRun`](../../src/hic_svnt_nexus/observability/activity.py#L229) dropped it | **High** for an honest execution flow. **The API has it since 07.4, the page since 07.5** |
| **G7** | Time that a client held the stream (`delivery_seconds`) and the time until the conversation was released are stored and dropped in the same way. **A slow browser looks like a slow model** | Medium. **The API has them since 07.4, the page since 07.6** |
| **G8** | **A request does not lead to its voice turn.** The way back existed only from the turn to the request | High for the end-to-end view. **Possible since 07.4, and used by the page since 07.5** |
| **G9** | Voice turns are stored only with voice diagnostics on, for 24 h by default. Without them, no end-to-end view is possible afterwards ([D16](../roadmap/deferred-work.md#d16-voice-turns-in-the-standard-records)) | A decision, see [D5](#d-decisions) |
| **G10** | The bars in the details show route, skill and model, but not the call within routing. Nothing says what is nested | Medium |
| **G11** | [Nexus execution flow](../learning/nexus-execution-flow.md) described `00a5651`, before Milestones 05 and 06. 34 of 104 cited passages had changed since | Medium. **Closed by 07.1a** |

**Not a problem:**

- **Duplicated orchestration.** None was found. Tests enforce it: `test_pipelines_leave_all_answering_to_the_harness` and `test_only_the_runtime_provides_engines` in `tests/unit/test_boundaries.py`.
- **That text has a route and voice a class.** Voice has state, five stages and a deadline. Text has none of them. Kenneth rejected a `TextPipeline` on 2026-12-29 for this reason.

## What the views need, and what there is

| Needed | There? | Where |
|---|---|---|
| Order and result of each router | Yes | `route.attempts` |
| Start of each attempt | **Can be calculated:** start of routing plus the duration of earlier attempts. The export to LangSmith does this in [`to_runs`](../../src/hic_svnt_nexus/observability/langsmith.py#L74) | |
| Start of a routing call | Same. **Its own offset counts from its attempt,** unlike all other offsets | `attempt.model_call` |
| Start and duration of skill, conversation call and routing | Yes | `measured_by_nexus` |
| Whether the answer was an answer | Yes, **since 07.4** | `response` |
| Time held by the client | Yes, **since 07.4** | `delivery_seconds` |
| Times reported by Ollama | Durations only, **without a start.** They have no place on a time axis | `reported_by_service.timings` |
| Stages of a voice turn | Yes, if stored | `stages`, from the start of the turn |
| A common clock for turn and run | **Can be calculated:** the run begins with the stage `run` | |
| Response latency | Yes, by Nexus: from the last speech until the reply was handed to the connection | `response_seconds` |
| When somebody heard the answer | **No, and it cannot be known.** Playback is acknowledged, not heard | |
| Which router was interrupted, and when it began | **No** ([ADR 0013](../adr/0013-inference-observability-and-diagnostics.md#3-a-cancelled-call-stays-visible)) | |
| Time of the commit | No. It is a change in memory, and part of the remainder | |

## Nested times, checked with real data

Calculated from the [stored evaluation](../../evals/benchmarks/translation/20261231T075621Z-d5f29af.jsonl) of 2026-12-31, 126 requests and 219 model calls. Nothing was run for it.

| Question | Result |
|---|---|
| Do routing, skill and conversation explain the whole run? | Yes. The remainder is 0.16 ms in the median, 5.1 ms at most |
| What if model calls are added too? | **1.2 to 2.0 times the real duration, 2.0 in the median.** Each call lies within routing or a skill |
| Do the parts reported by Ollama fit into its total, and that into the call? | Yes, in all 219 calls |

*This covers the text path without a slow client. For voice turns, nothing was calculated.*

---

# C. Proposal

**Approved by Kenneth on 2026-12-31, as described here.** Not built unless a checkpoint in [part E](#e-checkpoints-tests-and-acceptance) says so. Principle: show and document what exists, and add code only where a gap was found.

## C1. Entry points (G3, G4)

**No pipeline class, registry or factory.** The interface for programs is what the evaluation uses already, as [documented](../components/execution.md#using-it-from-a-program). **New** is only a shorter form:

```python
async with NexusRuntime(settings) as runtime:
    request = RunRequest(runtime.conversations.create(), ClientId("my-program"), "What time is it?")
    async with runtime.text_engine.open_run(request) as events:
        async for event in events:
            ...
```

- **Built in 07.2:** `async with` for the runtime, and nothing else. `__aenter__` starts it, and `__aexit__` stops it. `start()` and `stop()` stay. The server and the evaluation both use it.
- **A failed start needs its own cleanup.** Python does not call `__aexit__` if `__aenter__` raises an error. So `__aenter__` itself must stop what was started, and then raise the error of the start:

  | Case | Required |
  |---|---|
  | `start()` fails halfway | Everything that was started is stopped. The caller gets the error of the start |
  | The cleanup fails too | The error of the start is not lost |
  | The runtime was already started | The error, and **the running runtime is not stopped.** `start()` refuses this case before it starts anything |
  | An error or a cancellation inside the block | The runtime is stopped, and the error goes on |
- **The documentation is written** (07.1a), with the form that exists today. Since 07.2, its example uses the shorter form.
- **The evaluation keeps reading its facts from the records** (G5). One caller does not show what a second one needs, and so the evaluation also proves that the records are right.

## C2. Recorded configuration of an evaluation (G1, G2)

**Built in 07.3.** The head of a result file has three more fields. Shortened:

```json
{
  "entry_point": "text_engine",
  "overrides": [
    {"setting": "routing.llm.enabled", "configured": false, "used": true, "changed": true,
     "reason": "translations are routed by the model"},
    {"setting": "devices", "configured": "withheld", "used": "none", "changed": true,
     "reason": "there is no hardware"}
  ],
  "effective": {"routing.llm.enabled": true, "inference.max_output_tokens": 1024}
}
```

- **The list is calculated,** by comparing the settings before and after, and not written by hand. A change without a reason in the code fails before the first request, and in a test.
- **An override is listed even if the file had the same value,** with `changed: false`, and in the report as *already so*. Then a reader knows that the runner insists on it.
- **Values only from a list of permitted settings.** Results are committed to Git. So addresses, names of devices and keys, paths and text of prompts are never written. For others, only the name and *withheld*. A custom prompt is named by its fingerprint.
- **`format` stays 1,** because the fields are only added. The old snapshot stays readable and unchanged. A comparison says *not recorded* once for each new field, instead of `None`.
- **The time zone is withheld,** although G2 names it. It says where somebody lives, and influences no translation.
- **What the runner changes stays the same.** Datasets, expectations and scoring are [issue #11](https://github.com/kjpou1/hic_svnt_nexus/issues/11).

## C3. Data for the page (G6, G7, G8)

| Change | Size |
|---|---|
| `GET /api/activity` passes on `response`, `delivery_seconds`, `delivery_before_first_text_seconds` and `conversation_held_seconds` | Four optional fields that are **stored already.** Old files have them too, or `null` |
| `GET /api/voice/turns?run=<run_id>` | One filter for the list that has no texts. Same rules of access |

**No new field in a request record, and `schema_version` stays 1.** The page does not use `GET /api/inference/runs/{run_id}` to find a turn, because that answer has what was said, and nobody has clicked for it.

**Built in 07.4.** Both only read. What the values mean:

| Field | Meaning | `null` |
|---|---|---|
| `response` | `answered`, or `unsupported` if Nexus could only say that it has no answer | For a run that is not `completed`: there was no response. For a completed one: not recorded |
| `measured_by_nexus.conversation_held_seconds` | From the start until the conversation was free for the next request | Not recorded |
| `model_call.measured_by_nexus.delivery_seconds` | How long the consumer of the events held them. **It is part of `seconds`,** and must not be added to it | Not recorded. Without a model call, `model_call` itself is `null` |
| `model_call.measured_by_nexus.delivery_before_first_text_seconds` | The part before the first text, and so part of `first_text_seconds` | Not recorded, or no text arrived |

- **0 is a measurement, `null` is not.** Older records without the fields stay readable. The copies of the Activity page have all four fields, as JSONL and as CSV, where `null` is an empty cell.
- **The consumer is not always a browser.** For a voice turn, it is the voice pipeline, and for a call of a router it is Nexus itself. So only a request from the browser can say something about a slow client.
- **`run` finds at most the turn of this request.** Devices, reasons, comparison and expiry in the answer are then about this turn only.
- **An empty list has several possible reasons,** and the API does not guess: written in the browser, voice diagnostics off, expired, or cleared. The page can tell the first from `client_id`, and the second from `GET /api/voice/diagnostics`. **Expired and cleared look the same,** because what was deleted leaves no trace. If the store cannot be read, the answer is 503 and not an empty list.

## C4. Three views of a request

The Request details have three views. Everything that existed before stays, in *Diagnostics*. **The views and *Execution* are built in 07.5, *Performance* in 07.6.**

| View | Answers | Content |
|---|---|---|
| **Diagnostics** (first) | Why exactly? | Routing, model calls, tokens, language, history, *Inspect* and copies, as today |
| **Execution** | What happened? | **A flowchart** of the stages that ran, with their results and durations |
| **Performance** | Where did the time go? | **Summary, duration bars, distribution and waterfall,** see [C5](#c5-performance) |

**The flowchart is a requirement,** and not only a list with indents:

```mermaid
flowchart TD
    A["Listening · 5.84 s"] --> B["Speech recognition · 1.11 s"]
    B --> C["PhraseRouter · no match"]
    C --> D["LLMRouter · 1.11 s<br/>general question"]
    D --> E["Conversation model · 0.70 s"]
    E --> F["Speech synthesis · 2.26 s"]
    F --> G["Playback · 7.39 s"]

    classDef model fill:#15803d,stroke:#14532d,color:#ffffff
    class D,E model
```

*The form that is wanted, with the numbers of the reference that Kenneth supplied. They are not a measurement of this milestone. Green stages asked the language model.*

- **Boxes with arrows,** from top to bottom. Each has its name, its result and its duration. The state is shown by a word and a colour, and never by colour alone.
- **It is drawn from the record of this request.** It is no picture of what should happen.
- **Only stages with a record appear.** What was not reached is not drawn. One line says where it ended.
- **A model call leads to its place in *Diagnostics*,** where *Inspect* asks for the content by a click, as today. Changing the view forgets the content, like hiding it does now.
- **Proposed: HTML and CSS.** The boxes are items of an ordered list, so a keyboard and a screen reader can use them, and the arrows are drawn with CSS. The flow has no crossing paths. Mermaid would look the same, but would be a new dependency of the page.
- **The same component shows a voice turn without a run,** such as one that was not understood. It then ends after recognition.

### How a result is derived

| State | Derived from |
|---|---|
| **Completed** | The step has a record, and a later step or the end of the run proves that it ended normally |
| **Not answered** | `response` is `unsupported`. If routing said `no_match` and there was no model call: *no model was available* |
| **Rejected** | An attempt with a `reason`, or a stage of the turn with `rejected` |
| **Failed** | `failure`: `routing_failed` belongs to routing, `skill_failed` to the skill. `timeout` and errors of the model belong to the skill if it began, otherwise to the conversation call if there is one, otherwise to routing |
| **Cancelled** | `cancelled`, at the call or the routing that says so. **If neither does: *cancelled, position not known*** |
| **Not known** | `internal_error` after routing, interrupted attempts, and everything that an old record does not have |

**A refused request has one line:** it was refused, and why. Nothing ran.

### As built in 07.5

[`trace.js`](../../frontend/js/activity/trace.js) derives the steps from the records and draws nothing. [`execution.js`](../../frontend/js/activity/execution.js) draws them, and looks for the voice turn. There is no new dependency.

| State | Sign besides the colour | Example |
|---|---|---|
| Done | Check mark | *LLMRouter · Decided* |
| No match | Dash, dashed border | *PhraseRouter · No match* |
| Decision | Diamond | *General question · Routing decision* |
| Not supported, or not accepted | Crossed circle | *No skill can do this* |
| Failed | Cross | *Conversation model · The model was unavailable* |
| Cancelled or interrupted | Square | *Playback · Interrupted by somebody* |
| Not known | Question mark, dashed border | *Whether it completed is not recorded* |

- **Copies of one request** as JSON and as CSV are above the views, so that all of them have it. The code is from `6f816b0` on the branch `feature/settings-and-activity-controls`, unchanged, because this branch began before it. Since the [merge](#integration-with-featuresettings-and-activity-controls), it is the same code on both.
- **The routing decision has a box of its own,** as in the design that Kenneth supplied for 07.5. It has no duration, because it is not a piece of work.
- **The box *Harness* of a voice request separates two things** (corrected in 07.7): what became of the request, by its own record, and what the voice pipeline made of it, with its reason. An answer can be complete in the harness and still be too long to be spoken. A reason that is not recorded is called that.
- **The end is always one box:** *Answered*, *Not answered*, *Failed*, *Cancelled* or *Refused*. A request that completed without an answer says *Not answered* here, and *not answered* in the table.
- **A voice request has its harness steps within the box *Harness*.** A model call is within its step, and says that its time is a part of it. So nothing invites to add them up.
- **The order is *Diagnostics*, *Execution*, *Performance*, and each request begins with *Diagnostics*,** whatever view was open for the last one. Kenneth decided this on 2026-12-31 during the review of 07.5, instead of *Execution* first ([D6](#d-decisions)). It keeps the way of working that exists, and the new views are one click away.
- **A view is made when it is first opened.** So the voice turn is not looked for before *Execution* is.
- **The voice turn is asked for only if the record says that the request was spoken,** or is too old to say anything about it (corrected in 07.7). The name of a client proves nothing. The answer has no texts. If there is no turn, the page says so, with the reason if it is known, and *Look again*.
- **A voice turn shows the same flowchart** in *Voice turns*, also if it never reached the harness. Since 2027-01-01, an opened turn has the tabs *Diagnostics* and *Execution*, as a request has, and begins with *Diagnostics*. Before, the flowchart was above the details. The copies are above the tabs.
- **While details are open beside the table,** that part of the page is higher than before. Otherwise, a flowchart would hardly be visible below many voice turns.

**Filter by client,** asked for by Kenneth during 07.5: *Client* beside *Model* and *Outcome*. `GET /api/activity` has the parameter `client`, and names all clients that occur in `clients`. Like the model, it applies to the summary, the timeline and the table.

## C5. Performance

**Four parts, all required:**

| Part | Shows |
|---|---|
| **Summary** | The [durations below](#names-of-the-durations) that apply, as large numbers |
| **Duration bars** | One horizontal bar for each stage, with its time, on one scale |
| **Distribution of measured time** | One stacked bar. Its parts do not overlap, and together they are the whole turn or request |
| **Waterfall** | The same stages on a time axis, in the order in which they began, with nested model calls below their parents |

```text
Execution performance
Complete voice turn 18.42 s          Response latency 5.99 s

Listening                5.84 s  ████████████████
Speech recognition       1.11 s  ███
Routing                  1.11 s  ███
Conversation inference   0.70 s  ██
Speech synthesis         2.26 s  ██████
Playback                 7.39 s  ████████████████████

Distribution of measured time
[ Listening | STT | Routing | Model | Synthesis | Playback | Other ]
```

*The same reference as in C4, and no measurement of this milestone. The waterfall is not drawn here.*

**Response latency is not one of the bars.** It begins at the end of speech, while Nexus is still listening, so it overlaps the stages.

### Names of the durations

**Always with these names, and never added together:**

| Name | From | To | Source |
|---|---|---|---|
| **Whole turn** | Acceptance of the request after the wake word | End of the turn, playback included | `seconds` of the turn |
| **Request in the harness** | Claim of the conversation | Release of everything, including time that the client held | `seconds` of the run |
| **Response latency**, voice | End of speech | Reply handed to the connection. **Not when it was heard** | `response_seconds` |
| **First answer text**, browser. *First text* until 2027-01-01 | Start of the request | [First text of the final answer](milestone-09-calls-in-activity.md#first-text) in Nexus. **Not when it was seen** | `first_answer_text_seconds` |

A browser or programmatic request has no voice stages, and the view does not mention them.

**Rules for the breakdown:**

1. **A tree, not a list.** Turn → stage `run` → request → routing, skill or conversation → model call. A child is a part of its parent and is never added beside it.
2. **Own time = parent minus children.** The distribution uses only own times, so nothing is counted twice, and the rest is shown as *other*. A model call is the largest part of routing or a skill. What is left is *own time*. What is left of the request is *other work and waiting for the client*.
3. **One time axis, which says how each start is known.** With a turn, its start is zero. Without one, the start of the request is zero.

   | Start | Applies to | Shown as |
   |---|---|---|
   | **Measured** | Stages, from the start of the turn. Routing, skill and its model call, conversation call, from the start of the request | A solid edge |
   | **Calculated** | Attempts of routers, from the duration of earlier ones, and their model calls | *Calculated* |
   | **Approximate** | **Everything of a request on the axis of a voice turn.** It is placed where the stage `run` begins. The request really begins slightly later, and nobody recorded by how much | *Approximate* |

   The words are in the details of a bar and in its text for screen readers, and a legend explains them. **Durations are measured in all three cases.**
4. **It has to fit.** If a request is longer than its stage, or children are longer than their parent, by more than 50 ms, the page says that the times do not fit, and draws neither a combined axis nor a distribution. It never adjusts a number. **Within these 50 ms, there is still no distribution if a part is longer than what it is within,** because the parts would be more than the whole (corrected in 07.7).
5. **Reported times stay apart.** Loading, prompt and generation of Ollama are listed below the call as *reported by the service*, with *verified* or *not verified* as today. They have no start, so they get no bar.
6. **An interrupted routing call** is listed within routing without a position.
7. **Missing is not zero.**

**If a request was spoken and no turn is found,** which its record shows by a language from speech recognition, the page says so: *This request came from a voice terminal. Its turn is not stored,* with the reason if it is known, such as voice diagnostics being off.

### As built in 07.6

[`timing.js`](../../frontend/js/activity/timing.js) calculates and draws nothing. [`performance.js`](../../frontend/js/activity/performance.js) draws, with HTML and CSS. There is no new dependency, and no change of the API.

- **The distribution has one part for all model calls,** of routing, of a skill and of the conversation. So one can see at once how much of the time a model took. *Routing* and *Skill* are then only what they did beside it.
- **Time that a browser held the answer is a part of its own,** *Held by the client*, and is taken out of the model call. A slow browser no longer looks like a slow model. For a voice turn, the consumer is Nexus itself, so this part does not exist there.
- **The start of each bar has an edge:** solid for measured, dashed for calculated, dotted for approximate. The word is also beside the name, and a legend explains it.
- **Every value is written as text.** The bars are not needed to read them.
- **If times do not fit,** the summary and the durations stay, because each is right by itself. Also checked is that nothing begins before its parent, or before the step before it has ended.
- **If a duration is not recorded,** its time stays in the part around it, and the page names it.
- **Colours:** each stage has the same colour everywhere in this view. Neighbours were checked by a script for the common forms of colour blindness, in light and dark. Two pairs, routing with a skill or with a model, are only just far enough apart, which is acceptable because each part is also named and separated by a gap.

## C6. Not in this milestone

- Issues [#11](https://github.com/kjpou1/hic_svnt_nexus/issues/11) and [#13](https://github.com/kjpou1/hic_svnt_nexus/issues/13), and everything of Milestone 08.
- **Workspace management and sandboxing.** [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14) was found here, and is the reason why Kenneth added them to the [scope of Milestone 08](../roadmap.md#workspace-isolation-and-sandboxing). Until then, a program uses a [folder of its own](../components/execution.md#using-it-from-a-program).
- **An entry point for text into the voice engine.** Issue #13 will probably need it for its evaluation. It should be designed there, with that need in view.
- A command such as `nexus ask`, shared conversations for further channels ([D14](../roadmap/deferred-work.md#d14-conversations-for-further-channels)), requests that are still running, and trends over many requests ([D9](../roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs)).

---

# D. Decisions

| | Question | Decision | Alternative, and its cost |
|---|---|---|---|
| **D1** | Is a formal pipeline abstraction needed? | **No.** No other layer of orchestration either | A common class for text, voice and evaluation. It would hide differences that are real, and remove no duplication, because none was found |
| **D2** | `async with NexusRuntime(...)`? | **Yes.** A few lines, two users at once, and G4 is gone | Leave it, and only correct the evaluation |
| **D3** | How does a program get the record of its run? | **As now:** the outcome from the events, the details from the stored records | An `observer` argument of the runtime. Simpler for the evaluation, but a new public interface for one user |
| **D4** | How are overrides recorded? | **Calculated, with a reason, only permitted values, `format` 1** ([C2](#c2-recorded-configuration-of-an-evaluation-g1-g2)) | `format` 2: clearer, but the old snapshot needs a second reader |
| **D5** | What if voice diagnostics are off? | **No end-to-end view for that turn, and the page says why.** D16 stays deferred | Voice turns without text in the standard records. Works always and for longer. But it is a third kind of record, with consequences for LangSmith, totals and privacy, that Kenneth postponed on 2026-12-29 |
| **D6** | Where do the views go, and what do they show? | **Three views in the Request details:** *Diagnostics* first, then *Execution* and *Performance*, with the [flowchart](#c4-three-views-of-a-request) and the [four parts of *Performance*](#c5-performance) | *Execution* first, as approved at first and revised by Kenneth on 2026-12-31. One long page with two more sections. Nothing moves, but it is long already |
| **D7** | An ADR? | **Yes, a short ADR 0014:** no pipeline abstraction, the interface for programs, overrides are recorded | Only this specification. The question about pipelines has come up twice already |

**Kenneth approved D1 first, and D2 to D7 later on 2026-12-31,** after a review that led to the cases of a failed start in C1 and the visual requirements in C4 and C5.

*These numbers belong to this document only. D9, D14 and D16 in links are entries of the register.*

---

# E. Checkpoints, tests and acceptance

| Checkpoint | Content | Needs |
|---|---|---|
| **07.0, 07.1** | This audit and specification | Review by Kenneth |
| **07.1a** | [Navigable architecture documentation](#navigable-architecture-documentation-071a). No code | **Accepted by Kenneth on 2026-12-31** |
| **07.2** | `async with` for the runtime, ADR 0014 | **Implemented and accepted by Kenneth on 2026-12-31** |
| **07.3** | Recorded overrides in the evaluation | **Implemented and accepted by Kenneth on 2026-12-31** |
| **07.4** | Four fields and the filter `run` | **Implemented and accepted by Kenneth on 2026-12-31** |
| **07.5** | *Execution*, the division into views, and the filter by client | **Implemented, and accepted by Kenneth on 2026-12-31 after a visual review** |
| **07.6** | *Performance* | **Implemented and accepted by Kenneth on 2026-12-31** |
| **07.7** | Regression, [code review](milestone-07-code-review.md) by Kenneth, documentation, [handoff](../handoffs/milestone07.md), live check by Kenneth | **Accepted by Kenneth on 2026-12-31.** The live check is **pending** on `main` |

07.2 and 07.3 do not depend on 07.4 to 07.6.

## Navigable architecture documentation (07.1a)

Ordered by Kenneth on 2026-12-31, before any further implementation. **Whoever opens a diagram must be able to get from a box to the code behind it, and to the code that connects it with the next one.**

| Document | Role |
|---|---|
| [architecture.md](../architecture.md) | The authoritative map: diagrams, and for each box its source |
| [components/](../components/execution.md) | Contracts and responsibilities in detail: execution and [routing](../components/routing.md) |
| [nexus-execution-flow.md](../learning/nexus-execution-flow.md) | The current source, step by step |
| This specification | Findings, decisions, plan and criteria |
| [ADR 0014](../adr/0014-execution-entry-points-and-runtime-lifecycle.md) | The reasons |

**Accepted by Kenneth on 2026-12-31:**

- [x] The place where the runtime assembles the shared parts can be found.
- [x] Both `AgentEngine` objects can be located, and their difference is understood.
- [x] Browser, voice and evaluation can be followed into the shared harness.
- [x] Routing, skill execution, inference and observability can be located.
- [x] Every box of the main diagrams leads to the source that implements it.
- [x] The diagrams describe what is implemented. Proposals are marked.
- [x] All Mermaid diagrams parse, and all references to the source are verified.
- [x] The documents are useful without the specifications of past milestones.

**It stays a requirement for the whole milestone:** a later checkpoint that changes this code also updates the map.

## Tests

All with invented data or scripted services:

| Subject | Cases |
|---|---|
| Runtime | Start, stop, error and cancellation inside the block, and each case of a [failed start](#c1-entry-points-g3-g4). The server behaves as before |
| Example for programs | It ignores `NEXUS_` variables, and leaves older diagnostics in the folder where it was started |
| Overrides | Each difference is listed and has a reason. No address, key, path, device or prompt text in a result. The old snapshot stays readable, and the comparison says *not recorded* |
| API | The four fields, old records without them, the filter `run`, no text in its answer, access rules as before |
| *Execution* | Phrase, LLMRouter with skill, conversation, unsupported, no model, failed at each step, cancelled at each step, refused, turn without a run, browser only, old records |
| *Performance* | Nested calls counted once, turn and request on one axis, times that do not fit, unverified reports, slow client, missing turn |
| Existing | *Inspect*, copies, filters, forgetting of content and narrow screens keep working |

During the work, only affected tests run. One full regression runs before a push. **Live evaluations are never part of it, and Kenneth starts them.**

## Integration with feature/settings-and-activity-controls

**Merged into this branch on 2026-12-31, locally, as Kenneth decided on the same day.** It was planned for the end of the milestone. It was done earlier, because features that were only on the other branch seemed to be lost: first the copies of one request, then the custom range of time.

Both branches began at `8fcd62f`, the end of Milestone 06. The other one has two commits:

| Feature | Commit |
|---|---|
| **Copies of one request** as JSON and CSV. Taken over for 07.5 already, unchanged, in `7964522` | `6f816b0` |
| *Find run*: looks for a run ID, or its beginning, among requests and voice turns together | `6f816b0` |
| *Custom* range of time for requests, and `from`, `to` and `run` of `GET /api/activity` | `6f816b0` |
| Settings: confidence as a slider in percent, steps of 0.1 s, lead-in and pause that share their limit, and a hint if the pause has no effect | `f1a8eba` |

Nine files had conflicts. What was decided:

- **Both branches had invented `run` for `GET /api/voice/turns`, with different meanings. Both stay, with two names.** `run` is a complete identifier, and the answer is about this turn only, as accepted in 07.4. **`run_prefix` is new:** an identifier or its beginning, as a filter like the others, for *Find run*. With one name, a search would have emptied the lists of devices and reasons too. **`run` of `GET /api/activity` stays as the other branch made it,** and takes a beginning.
- **`client` and `run` were the same argument by position.** The filters are now passed by name only, so they cannot be confused.
- ***Client* behaves like the other filters:** it does not apply while a run is looked for, and comes back afterwards.
- **The copies of one request are only above the views,** and not in the old place too.

## The milestone is accepted when

Checked in 07.7. **One is pending:** Kenneth decided to accept the milestone, and to do the live validation on `main` after the merge.

| | Criterion | Evidence |
|---|---|---|
| [x] | The [architecture documentation](#navigable-architecture-documentation-071a) is accepted, and still matches the code at the end of the milestone | Accepted with 07.1a. All links to lines, excerpts, identifiers and diagrams were checked again on the integrated code: none is wrong |
| [x] | A new reader finds each entry point, and which one to use | [Execution entry points](../architecture.md#2-execution-entry-points) |
| [x] | A program can ask Nexus without HTTP and hardware, as documented, and a test does exactly that | `tests/integration/test_runtime_lifecycle.py` runs the published example |
| [x] | A result file names every setting that the runner has changed, and holds nothing private | `tests/unit/test_evaluation_settings.py`, and the [evaluation of `157be9d`](../../evals/benchmarks/translation/20261231T115423Z-157be9d.md) with the real model |
| [x] | *Execution* is a flowchart, shows only what was recorded, for all cases above, and never presents an unanswered request as answered | `tests/frontend/test_execution.py`, with the corrections of the [review](milestone-07-code-review.md) |
| [x] | *Performance* has summary, duration bars, distribution and waterfall. It counts no time twice, keeps measured and reported times apart, and marks each start that was not measured | The same file |
| [x] | From a request of the Donkey, its voice turn can be reached, if it is stored | Tests with a simulated Donkey |
| [x] | Request records, access rules and the switches for content are unchanged. **The copies have one more field,** `conversation_held_seconds`, and there are copies of a single request | The existing tests, and the difference to `main` |
| [x] | The [integration of the other branch](#integration-with-featuresettings-and-activity-controls) is decided by Kenneth and done, or postponed explicitly | Merged as `63c3f04`, accepted by Kenneth |
| [x] | Kenneth has reviewed the code | Done, with [three findings](milestone-07-code-review.md#findings-of-the-independent-review). Their corrections and the documented limitations were accepted on 2026-12-31 |
| [ ] | **Kenneth has checked one request each from the browser and the Donkey** | **Pending on `main`. Not performed yet.** All tests of the views use invented records |
| [x] | Final approval by Kenneth, then the merge into `main` and the end of issue #10 | Approved on 2026-12-31, merged as `0ee7dba`. Issue #10 is closed with it |

## Final regression

| Revision | Scope | Python | Browser tests (Chromium, Firefox, WebKit) |
|---|---|---|---|
| `63c3f04` | Full | 2598 passed | 804 passed |
| `fd6b0a6` | Full. **The last one** | 2598 passed | 837 passed |
| **After the independent review** | **Affected browser tests only:** *Execution* and *Performance*, Activity, voice turns, live trace | Not run again. No Python code of Nexus was changed | **480 passed** |

None failed and none was skipped in the full runs. **The corrections of the independent review are not part of any full regression.** Kenneth accepted them with the affected tests. Ruff, format and Pyright have no findings with them, also for the browser tests; [T2](../roadmap/deferred-work.md#test-maintenance) is corrected. **Not part of it:** a live evaluation, and the real Donkey.

## Risks

| Risk | Answer |
|---|---|
| The view suggests more than the records know | *Not known* is a state of its own, with tests for incomplete records |
| Moving existing content into *Diagnostics* breaks habits and tests | A separate checkpoint, with no change of the content itself |
| A setting that is added later is not recorded | The comparison is calculated, and a change without a reason fails |
| Milestone 08 brings several calls and tools for each run | The tree is built from a list of steps. It is not generalized before the loop exists |

## How this was checked

- **Read:** the modules that are linked, at `8fcd62f`, the ADRs, and issues #10, #11 and #13.
- **Calculated:** the nested times, from the stored evaluation. The list of overrides, with `prepare_settings` and the example configuration.
- **Checked by scripts:** that each diagram can be parsed, that each link to a line leads to the named code, that each excerpt equals the source, and that each identifier of a box is in its table. **These scripts are not in the repository,** so nothing notices yet if a later change makes a reference wrong.
- **Executed for 07.1a:** the example for programs, with the real `NexusRuntime` and without HTTP, device or model.
- **Tested for 07.2:** start and stop, each case of a failed start, an error and a cancellation in the block, a second entry, the server and the evaluation, and the example as published. Four defects were put into the code on purpose, and the tests found each. The affected suites ran, 785 tests. **The full regression, the browser tests and a live Nexus did not.**
- **Tested for 07.3:** with a scripted model only, the whole command included. Seven defects were put into the code on purpose, and the tests found each. The stored snapshot was read and compared, and not changed. **No live evaluation was run,** so no real result has the new fields yet.
- **Tested for 07.4:** answered, unsupported, failed, cancelled and incomplete records, records without the fields, and 0 against `null`. For the link: a turn of a simulated Donkey, a request of the browser, another run, an expired turn, storage turned off, damaged identifiers, and access from elsewhere. A test asks the page's two questions and looks for the spoken words in the answers.
- **Tested for 07.5:** in real browsers against the real backend and store, with invented records: each path of the table *Tests*, a turn that is missing, late or not readable, the way to a model call, and that the flowchart asks for nothing that was said. The layout was measured at 1600, 1100, 390 and 320 pixels, and inspected in light and dark. **No request of a real Donkey was used.**
- **Tested for 07.6:** that the parts of the distribution are together the whole, for eight kinds of request and a voice turn, with nested calls counted once. Also times that do not fit, small differences of the clocks, a slow client, missing times, interrupted calls, unverified reports and a missing turn, at 1600, 390 and 320 pixels. Seven defects were put into the calculation on purpose. The tests found six, and the seventh, a wrong start of a second router, after a test was added for it. **No request of a real Donkey was used.**
- **Found on the way:** a runtime deletes older diagnostics also if it stores none, [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14). It is not changed in this milestone unless Kenneth decides so.
- **Corrected after the review:** the first example was not safe beside a running Nexus. It read `NEXUS_` variables, and a test with an invented file showed that it deletes old diagnostics in the folder where it is started. The present one does neither.
- **Checked in 07.7:** the [full regression](#final-regression) and [reviews by Claude](milestone-07-code-review.md), which found a defect of *Execution* and three in its corrections. **The independent review by Kenneth** had three more findings, which are corrected.
- **Not done:** no diagram was checked by observing a running Nexus.
