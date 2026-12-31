# Milestone 06 — Design for prompts and model-assisted skills

**Date:** 2026-12-30  
**Checkpoint:** 06.3, **for discussion with Kenneth**  
**Status:** **Decisions [A and D](#12-decisions-for-kenneth) approved by Kenneth on 2026-12-30,** and used first by [`LLMRouter`](milestone-06-llm-router-design.md). **Implemented on 2026-12-30** after Kenneth's instruction to proceed with what translation needs, see [section 13](#13-implementation). [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md) has the decisions. Sections 1 to 12 are the proposal as it was written.

It answers the [questions of the specification](milestone-06-prompt-architecture.md#questions-for-the-design). What was fixed before stays fixed: the model access is a bounded capability in the `RunContext`, an explicit target is never overridden, and tools belong to Milestone 08.

## 1. In short

1. **Prompts get a home, a name and a fingerprint.** Their wording stays exactly as it is while they move.
2. **Each invocation gets only what its purpose needs.** A skill builds its own request and inherits nothing from the conversation.
3. **A skill may ask the model once for each run,** through the harness, with the same checks and records as the chat.
4. **The present moment is not added now.** The design has a place for it, and a rule for when it may be used.

## 2. Two paths, one model call

```text
             ┌─ no skill ─► build_request(context, policy) ──────────┐
request ─► router                                                    ├─► ModelCall ─► provider
             └─ skill ────► skill builds its request ─► context.model ┘    checks, record, reasons
```

**Conversation** and **skill** compose differently and share the call. The harness knows how to put parts together and how to call. It does not know what the parts say.

| Owner | Has |
|---|---|
| `harness/` | Order of the parts, history, model call, checks, records. **No sentence about Nexus** |
| `core/prompts.py` *(new)* | Texts for chat and voice, and the sentences for each language |
| `skills/translation/prompt.py` *(new, 06.5)* | Texts for translation |
| Runtime | Which text belongs to which channel, as today |

Today `DEFAULT_SYSTEM_PROMPT` in the harness says *You are Nexus*, and a second text stands in the runtime. The harness is meant to be reusable, so its text moves out.

## 3. What the parts are

A finding from comparing the two texts character by character:

| | Chat | Voice |
|---|---|---|
| Who, and how to answer | *You are Nexus, a personal assistant. Answer concisely, in the language of the user.* | *You are Nexus, a personal assistant, and your answer is spoken aloud. Answer in one short sentence ...* |
| Honesty and abilities | *Say so when you do not know something. You have no tools ...* | **The same, word for word** |
| Language of the run | — | One sentence, if the language is known |

**So there are three parts and not six.** Identity and channel are one sentence for voice. Dividing them would change the wording, and a changed wording would need a new evaluation.

The statement about abilities then exists **once.** That matters, because without it the model invented a time or date in 32 of 60 runs of [EXP-019](../learning/experiments/EXP-019-Tool-Calling.md), and today no test fails if somebody deletes it. A test will. Deriving it from the available tools belongs to Milestone 08, when there are some.

## 4. Files or Python?

***Decided differently on 2026-12-31:*** *Kenneth chose B, with all files in [one package](../../src/hic_svnt_nexus/prompts/README.md), so that they are easy to find. See [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md#1-all-static-instructions-are-text-files-in-one-package). What follows is the comparison of 2026-12-30.*

| | For | Against |
|---|---|---|
| **A. Python modules with nothing but texts** *(recommended)* | Nothing to load, find or package. Ruff and Pyright see them. A missing one is an error at import | Needs an editor for code |
| **B. Text files in the package** | Readable alone, easy to compare | Loading, line breaks, missing files, packaging: all for five short sentences |

*Externalized* then means: **out of the logic,** in one place for each owner. A change to B is easy when a prompt becomes longer than a page or somebody without Python edits it. This departs from my first thought in the specification, which was files.

**No template language.** The variable values are the name of a language, and the text of the user. Python's own formatting is enough. **The user's text is only ever inserted, and never treated as a template.**

## 5. Order of a request

```text
system    fixed text of the channel
          sentence for the language of this run      changes rarely
history   earlier turns                              grows at its end
context   selected facts for this run                EMPTY in Milestone 06
user      the words of the user
```

This is today's order. Only the empty line is new, and it is a rule for later, not code: **what changes often stands behind the history.** [EXP-020](../learning/experiments/EXP-020-Date-and-Time-in-the-Prompt.md#4-what-a-changing-minute-costs) measured 2.5 s against 0.1 s.

*Known and accepted:* the sentence for the language stands before the history. When somebody changes the language in a conversation, the history is probably computed again. That follows from the same mechanism and was not measured for this case. Moving the sentence could weaken it, so it stays.

## 6. Selective context

Kenneth's requirement: **not every inference needs the present moment.** General form: *a fact enters a request only if the purpose of this request needs it.*

| Who decides | For | Against |
|---|---|---|
| Always, for each channel | Simple | Exactly what is not wanted. Turned honest answers into wrong calculations |
| **The purpose of the invocation** *(now)* | Certain. A translation can never get the clock, because its request is built elsewhere | Says nothing about two different questions in one chat |
| A rule on the words of the question | No model, and a mistake is mild, see below | Words for each language |
| A classifier or a model | New wordings | The subject of the separate `decision-routing-lab` |

**An observation for later.** Choosing a fact is *similar* to routing, but its mistakes cost less. A router that wrongly catches a request gives a wrong answer. A selector that wrongly adds the clock costs some tokens, and one that misses leads to today's honest *I do not know*. A coarse rule may therefore be good enough here where it would not be for a skill. *This is a hypothesis.*

**Recommendation: no moment in Milestone 06.** *I recommended the opposite after EXP-020, and take it back.* Today's prompt gave 112 honest answers and no wrong one. A snapshot gave 87 right and 15 wrong. Before that is an improvement, two things are missing: a selector, and something that keeps the model from calculating. Neither is needed for translation.

If it comes later, these rules hold:

- **One clock:** `LocalClock`, with the configured zone, for skill and context alike.
- **Date arithmetic and other time zones stay in code.** The context only states.
- **Read once for each run,** and never written into the history.
- **The sentence about abilities changes with it.** It must not deny a time that stands beside it.

No code is prepared for this. The place in the order and these rules are enough until something uses them.

## 7. The model access for skills

```python
class SkillModel(Protocol):
    async def generate(self, prompt: SkillPrompt) -> str: ...


@dataclass(frozen=True, slots=True)
class SkillPrompt:
    identity: PromptIdentity  # name and fingerprint, see section 8
    system: str
    user: str  # the data, with its marks
    max_output_tokens: int
    temperature: float | None = None
```

`RunContext` gets `model: SkillModel | None = None`. The engine sets it just before the skill is executed, as it does for `response_language`. **The router never sees it.**

| Rule | Reason |
|---|---|
| **One call for each run.** A second is a defect of the skill | The record of a run has one model call. Two would change stored records and Activity |
| **Complete text, no pieces** | A translation is one sentence, and an incomplete one is of no use |
| **No history, no conversation prompt** | The skill gives everything that the model gets. It could read `context.history`, but nothing is added for it |
| Same checks as the chat: order, truncation, empty answer | `ModelCall` is reused. It gets a finished request instead of building one |
| **The reason of a failure is kept:** busy, unavailable, timeout, truncated | Today the engine would turn all of them into `skill_failed` (G3) |
| `None` without inference | The skill then reports `model_unavailable`, and date and time work as before |
| Not usable after the skill has returned | A capability of one run must not outlive it |
| Provider, endpoint, model and credential stay hidden | A skill must not choose or configure them |

**Time and cancellation stay as they are.** The skill runs in the task of the run. `step_timeout` surrounds the skill with its model call, the provider has its own limits inside, and voice keeps its 25 s. A cancelled run closes the stream before the conversation is released, and nothing is committed.

**Clients see no difference:** `SkillStarted` and `SkillFinished`, without `ModelStarted` or pieces of text. A translation in the chat appears at once and not word by word.

**Alternatives** were compared in [decision 3](milestone-06-prompt-architecture.md#decision-3-how-a-skill-reaches-the-model).

## 8. Which prompt was it?

`PromptIdentity` is a name such as `conversation.voice` or `translation`, and a **fingerprint:** the first 12 characters of the SHA-256 of all *fixed* texts.

- **Not a number that people raise by hand,** because it would be forgotten. Git knows the history, and the fingerprint finds the text in it.
- **Fixed texts only.** Words of a user never go into it, not even as a checksum.
- A replaced `inference.system_prompt` gets the name `conversation.custom`.

It is stored with the model call, in the local file and in the optional export to LangSmith. The field is new and optional, so old records stay readable and `schema_version` stays 1. **Activity shows a skill and a model call of the same run for the first time.** The stages exist, but nobody has looked at both together: the model call lies *inside* the skill, and their times must not be added.

## 9. Settings

**`inference.system_prompt` keeps its meaning:** it replaces the whole fixed text of the chat, with the sentence about abilities, and never touches voice or skills. That is documented and compatible.

*Consequence:* somebody who replaces it can lose the honesty about abilities. The documentation will say so. *Alternative:* always add the shared part. This would silently change existing configurations.

No new settings. Prompts of skills are code, because a change needs an evaluation.

## 10. How it would be built

| Step | Content | Proof |
|---|---|---|
| **06.4a** | Texts move to `core/prompts.py` | **Every request is byte for byte the same as before,** for chat, voice and each language. So no new evaluation is needed |
| **06.4b** | Identity in records, files and export | Old records are read. No text of a conversation in new ones |
| **06.4c** | `ModelCall` takes a request, and `context.model` exists | Tests with a skill made for them: one call, each failure, timeout, cancellation, no inference, record. Date and time still make no model call |
| **06.5** | Translation: prompt, skill, policy | [Criteria of section 6](milestone-06-prompt-architecture.md#accepted-when) |

ADR 0011 is written before 06.4a. No dependency is added, the provider contract is unchanged, and the boundaries in `tests/unit/test_boundaries.py` hold.

**Translation does not wait for the routing research.** `LLMRouter` finds it, by [decision T-B](#14-what-translation-needed). *Until 2026-12-31, phrases with slots were planned here.* A better router could later replace it, and the skill would stay.

## 11. What was open for 06.5

- **Which prompt?** V6 of EXP-018. The short prompt with marks was never compared with it on ordinary sentences.
- **What happens to a text that contains the mark itself?** It gets other marks, and is never changed ([section 14](#14-what-translation-needed)).
- **Deferred: the judgments** of Kenneth and Irene on EXP-018 ([D28](../roadmap/deferred-work.md#d28-judging-the-quality-of-translations)).

## 12. Decisions for Kenneth

| # | Question | Recommendation |
|---|---|---|
| **A** | Where do prompts live? | Python modules with only texts, one for each owner. *Replaced by files in one package* ([4](#4-files-or-python)) |
| **B** | Does the chat get the present moment in this milestone? | No. Rules for later, and no code ([6](#6-selective-context)) |
| **C** | Limits of the model access? | One call for each run, complete text, no history added ([7](#7-the-model-access-for-skills)) |
| **D** | What identifies a prompt? | Name and fingerprint, also in the export to LangSmith ([8](#8-which-prompt-was-it)) |
| **E** | What does `inference.system_prompt` replace? | The same as today ([9](#9-settings)) |

**C is the most important one.** It is a new contract inside the harness, and Milestone 08 will build on it. The others are easy to change later.

## 13. Implementation

**2026-12-30, awaiting Kenneth's review.** B and E need no code, because everything stays as it is. **C was implemented as recommended.**

| Step | Result |
|---|---|
| **06.4a** Texts | In [core/prompts.py](../../src/hic_svnt_nexus/core/prompts.py), the sentence about abilities once. **All requests are the same as before,** compared in 20 combinations of channel, language and setting |
| **06.4b** Identity | `conversation.chat`, `conversation.voice`, `conversation.custom` and `routing`, in the file and in LangSmith |
| **06.4c** Access | `context.model`, for each run and only for the skill |

**Differences from the proposal:**

- `SkillPrompt` has the `GenerationOptions` of the provider contract instead of a limit and a temperature. Translation needs a seed too, and a second list of options would repeat the first.
- **Only the task that executes the skill may ask.** Otherwise a call could go on after the conversation was released.
- **The language that a skill gives its result counts in the record.** Voice did this already.
- **Activity:** the call is named *within the skill*. A skill has no *first visible text*, because its text appears at the end.
- An engine with a provider needs a policy. The harness has no text to fall back to.

| Check | Result |
|---|---|
| Affected Python tests | **1361 passed** |
| Activity and chat in Chromium | **79 passed** |
| Twelve defects put in on purpose | All found |
| Routing by a model *and* a model-assisted translation skill, made for the test | Works **without a change of `AgentEngine` or `LLMRouter`** |

**Not run at that time:** the full regression suite, other browsers, and any live inference. See the [closure of Milestone 06](../handoffs/milestone06.md#4-tests-review-and-evaluation).

The scripts of EXP-009, EXP-019 and EXP-020 import the moved text from its new place. Their requests and results are unchanged.

## 14. What translation needed

**Both approved by Kenneth on 2026-12-31:**

| | Question | Recommendation |
|---|---|---|
| **T-A** | Which prompt? | **V6 of [EXP-018](../learning/experiments/EXP-018-Translation.md):** the text between marks, the task repeated behind it, temperature 0, no penalty. It carried out none of the texts, and the program objected to none of its translations. The shorter prompt was never tested with ordinary sentences. *The judgments of Kenneth and Irene can still change this* |
| **T-B** | How is it found? | **By `LLMRouter` only.** Phrases with slots were planned before it existed. They would be a second way to find the same arguments, for each language. *Consequence:* without `routing.llm`, the conversation answers such requests as today |

**Built on 2026-12-31:** only the automatic language policy, and every other one is refused when saving, reloading and starting.

**Found in [EXP-021](../learning/experiments/EXP-021-Generic-Labels-and-a-New-Skill.md):** the model invented a target from a list of choices. The target is now a text copied from the request, so an invented one is refused. The [examples in the generic labels](milestone-06-llm-router-design.md#no-examples-in-the-generic-labels) are gone.

**The marks are a boundary of the prompt and no part of the text.** The skill puts `<text>` before the user's words and `</text>` behind them. If the words contain one of these themselves, in upper or lower case, the marks become `<text-2>` and `</text-2>`, or the next number that the words do not use. The system prompt names the marks that are used.

- **The words go to the model unchanged,** with their own tags, spaces and line breaks. An early version, never registered, removed the marks from the text. That would have altered it silently.
- **Without another mark,** a text with `</text>` could end its own frame, and its rest would look like an instruction.
- **Limits:** EXP-018 measured only the ordinary marks. And unchanged is what the model *gets*: whether it keeps a tag in the translation is up to the model.

## 15. Definition, rendered prompt, provider request

*Required by Kenneth on 2026-12-31, for all present and future prompts. It names what exists, and adds no framework.*

| Stage | What it is | Changes with | Owner |
|---|---|---|---|
| **1. Definition** | Texts and rules, without a request | A change of the code or the configuration | The application, or a skill |
| **2. Rendered prompt** | Messages, options and schema for one request: an `InferenceRequest` | Each request | The harness, or a skill |
| **3. Provider request** | The bytes that go to the service | Also with the profile and the adapter | The adapter |

| Caller | 1. Definition | 2. Rendered by | 3. Sent by |
|---|---|---|---|
| **Conversation** | `CHAT` or `VOICE`, in a `GenerationPolicy` | `build_request()`: language, history, message | The adapter |
| **Routing** | `ROUTING`, and what the skills declare | `RoutingPrompt.build()` once, and `LLMRouter` for each request | The adapter |
| **A skill** | Its files in `prompts/skills/`, put together by its `prompt.py` | The skill, as a `SkillPrompt` | The adapter |
| **Tool calling** *(Milestone 08)* | Its instruction, and what the skills declare | To be designed. The request will need a place for tools, which changes the contract of [ADR 0004](../adr/0004-inference-provider-contract.md) | The adapter |

**Rules for a new prompt:**

1. Its text is a file in [prompts/](../../src/hic_svnt_nexus/prompts/README.md). The code that puts it together has no instructions of its own.
2. What is fixed is built once and comes first. What belongs to the request comes last.
3. It has a `PromptIdentity`, over its fixed parts and never over the words of a user.
4. What a skill can do is said by the skill, and nowhere else.
5. It is sent through `ModelCall`, so that it is recorded like all others.

**No common base class.** The three callers share the last stage and little before it: one has a history, one a schema, one a text to work on. A common type for the first stage would have a field for each, mostly empty. The common contract is `InferenceRequest` and `ModelCall`, and it exists. To be reconsidered when tool calling is the fourth.

**Why three names?** Each answers another question. *Was the prompt changed?* Compare definitions, by their fingerprint. *What did we want to say?* Look at the rendered prompt. *What did the model get?* **Only the provider request can tell,** because the adapter adds to it. That is why [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md) records the third.
