# Milestone 06 — Composable routing

**Date:** 2026-12-30  
**Status:** **design accepted by Kenneth on 2026-12-30** with a refinement of [R-C](#12-decisions), and implemented. **Checkpoint accepted by Kenneth on the same day,** after a [test with the Donkey](#results-on-2026-12-30). The reasons are in [ADR 0010](../adr/0010-composable-routing.md). Sections 1 and 2 describe the state before.

**Goal:** `decision = await router.route(context)`, whatever stands behind it. The design does not depend on the model that wins in the separate `decision-routing-lab`.

## 1. What existed

```text
AgentEngine._execute
  └─ _route(context) ── limit 30 s ──► Router.route(context) ─► SkillCall | None
        SkillCall ─► language policy ─► SkillLookup.get(name) ─► skill.execute(arguments, context)
        None ──────► provider? ─ yes ─► ModelCall
                               └ no ──► "Sorry, I can't help with that yet."
```

**Much of what we want is there already:**

| Wanted | Today |
|---|---|
| One interface for the engine | `Router`, a protocol in [router.py](../../src/hic_svnt_nexus/harness/router.py) |
| The engine knows no concrete router | True. It imports only the protocol |
| Injection at startup | True. The [runtime](../../src/hic_svnt_nexus/core/runtime.py) passes one `PhraseRouter` to both engines |
| Routing is apart from execution | True. A router returns a `SkillCall`, and the engine executes it |
| A new skill leaves the generic router alone | True. The rules stand beside the skill |
| Intent, capability and arguments | `SkillCall`: skill, arguments, language |

## 2. What was missing

| # | Gap |
|---|---|
| **R1** | **`None` has one meaning for several situations.** Its description even says *unsupported*, while the engine treats it as *ask the model*. A router cannot say *I am sure that nobody can do this* |
| **R2** | **Routers cannot be combined** without writing a new one by hand. Our frontend tests already do that, with `FirstWordRouter` |
| **R3** | **Every failure of a router ends the run** with `internal_error`. Right for a defect, but a service that does not answer is no defect |
| **R4** | **Records say how long routing took,** and not who decided or how |
| **R5** | A rule cannot take arguments from a request (G1) |
| **R6** | Skills have a description, but no description of their arguments |

**This design closes R1 to R4.** R5 belongs to translation (06.5). R6 is prepared in [section 7](#7-the-catalogue-of-capabilities), and not built.

## 3. The contract

```python
type Unrouted = Literal["no_match", "unsupported", "uncertain", "ambiguous", "failed"]


@dataclass(frozen=True, slots=True)
class RouteDecision:
    result: SkillCall | Unrouted
    attempts: tuple[RouteAttempt, ...] = ()  # filled by a composite router


class Router(Protocol):
    async def route(self, context: RunContext) -> RouteDecision: ...
```

`result` is either a call or a reason why there is none. A decision with both, or with neither, cannot be written.

| Result | The router says | Example |
|---|---|---|
| `SkillCall` | This one, with these arguments | *What time is it?* |
| `no_match` | **I have no opinion** | A phrase router for *Tell me a joke* |
| `unsupported` | **I am sure: no capability of Nexus can do this** | *Order a pizza* |
| `uncertain` | Something may fit, and I do not trust my choice | A classifier below its threshold |
| `ambiguous` | Several fit about equally | *Turn on the light*, with two lights |
| `failed` | I could not decide, because something I need does not work | The service does not answer |

**The most important line is between the first two refusals.** *I do not know this* invites the next router. *This cannot be done* does not. The lab came to the same distinction from another side: general questions and unsupported actions are kept apart there.

### Failures and defects

- **A failure that a router expects is a result:** `failed`. The router translates it, like the adapters of our model providers, and logs the reason.
- **Anything unexpected stays an exception** and ends the run, as today. The composite router catches **nothing.** So it cannot hide a defect, and a cancellation passes through by itself.

*Alternative:* a `RoutingError` that the composite catches. It would need a second way of reporting, and the record of the earlier attempts would be lost with it.

## 4. The composite router

```python
@dataclass(frozen=True, slots=True)
class RouteStep:
    name: str
    router: Router
    passes_on: frozenset[Literal["uncertain", "ambiguous", "failed"]] = frozenset()


class CompositeRouter:  # is a Router itself
    def __init__(self, steps: Iterable[RouteStep]) -> None: ...
```

It asks one router after the other, in the task of the run:

| A step returns | Then |
|---|---|
| `SkillCall` | Stop |
| `no_match` | Always ask the next |
| `unsupported` | **Always stop.** No setting can change this |
| `uncertain`, `ambiguous`, `failed` | **Stop, unless this step lists it in `passes_on`** |

- **Careful by default.** Whoever forgets the policy gets the answer *stop*, and not a silent fallback.
- **The policy belongs to the place in the chain,** not to the router. The same classifier may pass on its uncertainty when a stronger one follows, and stop when it is the last.
- **At the end of the chain,** the last reason that was passed on is the result, and `no_match` only if there was none. Otherwise `no_match` would claim that nobody had an idea.
- **Why the chain went on or stopped is recorded** with each attempt, see [section 6](#6-composition-and-records).
- **Each router is asked once.** No repetition, no parallel questions.
- **Time:** the limit of 30 s for all of routing stays. A router with a service needs a shorter one of its own and returns `failed`, as model providers do. Otherwise the first one could use up the time of all others.

## 5. What the engine does with a result

| Result | Engine |
|---|---|
| `SkillCall` | Executes, as today |
| `no_match` | Asks the model, or answers with the fixed sentence if there is none, **as today** |
| `uncertain`, `ambiguous` | **The same as `no_match`, for now.** Better would be a question to the user, but the reply to it needs state that a run does not have. **The conversation only talks, and never acts** |
| `unsupported` | The fixed sentence that exists already, written and spoken in three languages. **No model is asked** |
| `failed` | The run fails with `internal_error`, as when a router fails today |

This is one `match` over reasons, and never over routers or skills. Pyright reports a reason that is not handled.

**The four reasons stay distinct** until the end of the run, also where the user gets the same reply. The record keeps the outcome of the router, and not what was done about it.

**General conversation must not become another way to an action.** Today it cannot: a model call has no tools, and only a router can choose a skill. Milestone 08 will give tools to a model, and then has to keep them from requests whose outcome was `uncertain` or `ambiguous`.

**Only the first two can happen after this change,** because the phrase router returns nothing else. The others are tested with invented routers. Two texts have to be reviewed when a real router first returns them: Activity explains *unsupported* as *"no skill matched, and no model is configured"*, and `failed` may deserve a reason of its own instead of `internal_error`. *Both were done with [`LLMRouter`](milestone-06-llm-router-design.md): the reason is `routing_failed`.*

## 6. Composition and records

```python
# core/runtime.py: the only place that knows concrete routers
routes = [RouteStep("phrases", PhraseRouter(PHRASES))]
CompositeRouter(routes)
```

A chain with one element is not needed for its decision. It gives the step its name in the records, and shows where the next one goes. **There is no setting yet.** A choice in `nexus.toml` makes sense when there are two strategies to choose from.

**Recorded for each run, additionally:** the final outcome, and for each router asked its name, its outcome, its time, and why the chain went on or stopped.

```json
"route": {"offset_seconds": 0.0, "seconds": 0.0001, "outcome": "no_match",
          "attempts": [{"router": "phrases", "outcome": "no_match", "seconds": 0.0001,
                        "then": "chain_ended"}]}
```

| `then` | The chain |
|---|---|
| `stopped_selected` | Stopped: a skill was chosen |
| `stopped_unsupported` | Stopped: surely nobody can |
| `stopped_by_policy` | Stopped: this step does not pass on this outcome |
| `continued_no_match` | Went on: no opinion |
| `continued_by_policy` | Went on: this step passes on this outcome |
| `chain_ended` | Would have gone on, but there was no other router |

- **No text, no arguments, no choice of skill in an attempt.** The skill is recorded already.
- **No confidence.** Numbers of different models do not mean the same, and the first lesson of the lab is that confidence is not the ability to refuse. Each router turns its own number into a result.
- The fields are additional. Old records stay readable, and `schema_version` stays 1. They also reach the optional export to LangSmith.
- **The details of a request on the Activity page** have a section *Routing*, in the view *Diagnostics*: the outcome, the skill if one was selected, and each router in order with its outcome, its duration and why the chain went on or stopped. Added by Kenneth at the review. The API first dropped the new fields, because it passes on only what it names.
- **Three kinds of not knowing stay apart.** `attempts` is `null` in the API for a record from before this change, and the page says so. It is empty if no attempt was recorded. `outcome` is `null` if routing ended without a decision.
- *Limitation:* if routing exceeds 30 s, is cancelled or has a defect, there is no decision and no attempts, only the time as today.

## 7. The catalogue of capabilities

A decision model needs to know what it may choose from. **The source will be the skills themselves,** and no second list:

| Needed | State |
|---|---|
| Name and description | Exist in the `Skill` protocol |
| Description of the arguments | **Missing.** For date and time: `query`, one of `time`, `date`, `weekday` |
| A fixed order | Exists: `SkillRegistry` keeps the order of registration |

**Recommendation: do not add the arguments now.** Nothing would read them. Their form depends on what the lab is measuring: its experiment uses three kinds, *text from the request*, *one of a list* and *number*, and some decision models cannot return text at all. The rules for later are clear already:

- Declared once by the skill, for routers and for the tools of Milestone 08.
- **A router receives the capabilities that it may choose** when it is built. Being registered does not make a skill available to a model.
- Same order and wording for each request. The lab measured that a stable, longer list was faster and more accurate than a changing, shorter one.
- The skill still checks its arguments itself.

## 8. Will future routers fit?

| Router | Fits, because |
|---|---|
| Phrases with slots (06.5) | It returns a `SkillCall` with arguments. It gets `context.text`, the original text |
| Embeddings | Below its threshold: `uncertain`. Without arguments, it can only choose skills that need none |
| Decision model, intent and arguments in one call | One `RouteDecision` |
| Intent first, then arguments | Two calls inside **one** router. The engine sees one decision |
| Several languages | `context.language` is the hint, `SkillCall.language` the finding, as today |
| **Several intents in one request** | **Does not fit.** A decision has one call. That is the loop of Milestone 08 |

## 9. What is not proposed

| Idea | Why not |
|---|---|
| Base class for routers | A protocol is enough. There is no common behaviour to inherit |
| A new type for the request | `RunContext` has text, history and language |
| A field for the *intent* | `SkillCall.skill` is it. Two names could contradict each other |
| Registry of routers, plugins | One list at startup says the same |
| List of candidates for *uncertain* and *ambiguous* | Nobody can use it before Nexus can ask back |
| The model as the last router | It answers and does not decide. It would mix routing and execution, and stop streaming |

## 10. How it was built

| Step | Content | Proof |
|---|---|---|
| **1** | `RouteDecision`; `PhraseRouter` and the engine use it. **Rules unchanged** | All existing tests, with the same expectations. Only their invented routers return the new type |
| **2** | `CompositeRouter`, and the chain in the runtime | Order; stop at a call; each reason stopped and passed on; end of the chain; empty chain and equal names refused; a defect and a cancellation pass through and ask no further router; runs at the same time do not mix |
| **3** | Records, log, file, export | Attempts in order, unknown names removed, old records readable, no text of a request |

**Changes to the public API:** `GET /api/activity` has `outcome` and `attempts` in `route`. Events, other routes and settings stay the same.

### Results on 2026-12-30

| Check | Result |
|---|---|
| Affected tests before the change | 484 passed |
| Affected tests of the final state: harness, routing, policies, voice pipeline, records, log, export, Activity and conversation API | **540 passed** |
| Chat and Activity in Chromium, final state | **76 passed** |
| Full Python suite, on the routing **before** the section on the Activity page was added | 2235 passed |
| Every text in four test files and in the questions of EXP-019 and EXP-020, 855 in all, routed before and after | Same result for all, 33 of them with a skill |
| Eight defects put in on purpose, such as *unsupported falls through* | All found by the tests |
| Ruff, format, Pyright | No error |

**No existing expectation about behaviour was changed.** Invented routers return the new type, and the test of the stored record expects the new fields.

**Found while reviewing it:** a router that returns something else than a `RouteDecision` first made the record of the run fail as well. It now fails only its own run, and has a test.

**Left for the [closure of Milestone 06](../handoffs/milestone06.md#4-tests-review-and-evaluation),** by Kenneth's decision: the full Python suite on the final state, and all browser tests in Chromium, WebKit and Firefox. Two such runs were stopped before they ended.

**With the Donkey, by Kenneth on 2026-12-30: both passed.** The Activity page showed the outcome, the end of the chain, and the selected skill or the model call correctly.

| Request | Router `phrases` | Answered by |
|---|---|---|
| *What time is it?* | Skill selected, chain stopped | `datetime`, without a model |
| *What is the capital of Portugal?* | No match, chain ended | General conversation, with the model |

**Known and not caused by this change:** Pyright reports one error in `tests/frontend/test_settings.py`, since `b8a352b`. On the Activity page, many voice turns leave no height for the table of requests in a window of 900 pixels.

## 11. Acceptance criteria

| # | Kenneth's criterion | Fulfilled by |
|---|---|---|
| 1 | The engine knows no concrete router | `test_engine_knows_no_kind_of_router` |
| 2 | A new strategy does not change the engine | One more `RouteStep` in the runtime, and `test_only_the_runtime_chooses_routers` |
| 3 | Strategies are tested alone | Each is a `Router` |
| 4 | A new skill does not change the generic router | Rules beside the skill. A phrase or slot skill is one line in the runtime |
| 5 | The composite returns the same contract | It is a `Router` |
| 6 | Routing apart from execution | A router gets no skills to execute and no model access |
| 7 | No unnecessary abstraction | Two small types, one class. See [section 9](#9-what-is-not-proposed) |

## 12. Decisions

Accepted by Kenneth on 2026-12-30:

| # | Question | Decision |
|---|---|---|
| **R-A** | Are these the right reasons, with `failed` as a result and defects as exceptions? | Yes ([3](#3-the-contract)) |
| **R-B** | Does the chain stop by default at `uncertain`, `ambiguous` and `failed`? | Yes. Passing on is written down for each step ([4](#4-the-composite-router)) |
| **R-C** | What happens at the end with `uncertain` and `ambiguous`? | General conversation for now. **Refined by Kenneth:** the reasons stay distinct during the whole run, the fallback must not become another way to an action, and the records keep the original outcome ([5](#5-what-the-engine-does-with-a-result)) |
| **R-D** | Do skills describe their arguments now? | No. With the first router that reads it ([7](#7-the-catalogue-of-capabilities)) |
| **R-E** | Is a chain with one element used at once? | Yes, for the name in the records ([6](#6-composition-and-records)) |
| **Records** | What is recorded? | Added by Kenneth: each strategy that was tried, its outcome, its duration, and why the chain went on or stopped |

This design is independent of the [design for prompts](milestone-06-prompt-design.md). Either can be built first.
