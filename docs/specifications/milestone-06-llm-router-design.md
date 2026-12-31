# Milestone 06 — LLMRouter

**Date:** 2026-12-30  
**Checkpoint:** 06.3c  
**Status:** **Implemented after a revision by Kenneth, tested live by Kenneth and accepted, all on 2026-12-30.** `TranslationSkill` was added on 2026-12-31. **Off by default,** because [a few live requests](#13-live-verification) and 54 invented ones are no evaluation. Checked against the code at `893c2a7`. The reasons are in [ADR 0012](../adr/0012-model-assisted-routing.md).

**Goal:** a second router behind the phrases. With one request, the local model chooses a skill *and* fills in its arguments. It uses the [chain that exists](milestone-06-routing-design.md).

**The architectural criterion:** adding a `TranslationSkill` changes neither `AgentEngine` nor `LLMRouter`.

## 1. In short

```text
request ─► phrases ── no_match ─► LLMRouter ─► {intent, language, arguments} ─► checked by code
                                                │
              skill with its arguments ─────────┼─► SkillCall ─► skill
              general_question ─────────────────┼─► no_match ──► conversation, as today
              unsupported_action ───────────────┼─► unsupported ► fixed sentence, no second call
              ambiguous, uncertain,             │
              missing or invented argument ─────┼─► ambiguous, uncertain ─► conversation, never a skill
              unusable answer, timeout, error ──┴─► failed ────► the run fails: routing_failed
```

## 2. What a skill declares

```python
class DateTimeSkill:
    name = "datetime"
    description = "Tells the current local time, today's date or ... Not for other places, ..."
    arguments = (
        Argument("query", "What is asked for?", {"time": "...", "date": "...", "weekday": "..."}),
    )
```

`name` and `description` existed. **New is only `arguments`,** in [skill.py](../../src/hic_svnt_nexus/harness/skill.py):

| `Argument` | Meaning |
|---|---|
| `name`, `description` | For the model |
| `choices` | The possible values with a description. **Without them, the argument is a text copied from the request** |
| `required` | Without it, the skill cannot be executed |

- **Two kinds are enough,** one of a list and a text. They cover `query` of date and time, and `text` and `target_language` of translation. Numbers were a third kind in the lab. No planned skill of this milestone needs one.
- **No second registry.** The runtime goes through `SkillRegistry` and takes the skills that declare arguments (`DescribedSkill`). A skill that declares none is never offered to a model, although it is registered.
- **The skill still checks its arguments itself.** Phrases reach it without this router.
- Names, labels and choices are checked at the start. An error stops Nexus and not a request.

*Rejected by Kenneth:* a catalogue of complete, prewritten calls, my first proposal. It would have solved date and time, and needed another architecture for translation.

## 3. The request

*Extended on 2026-12-31, when building the prompt moved from `LLMRouter` to [routing_prompt.py](../../src/hic_svnt_nexus/harness/routing_prompt.py). Prompt, schema and fingerprint stayed the same then, character for character. Later that day, the examples left two labels, and `translation` was added.*

**It follows the [three stages](milestone-06-prompt-design.md#15-definition-rendered-prompt-provider-request) that all prompts have:** definition, rendered prompt, provider request.

### Who does what

The [diagrams of the architecture](../architecture.md#inside-llmrouter) show the parts, what is built at the start and what happens for each request.

| Module | Does | Does not |
|---|---|---|
| `routing_prompt.py` | Builds text and schema | Ask, wait, check or decide |
| `llm_router.py` | Asks, limits the time, checks the answer, decides | Know a word of the prompt |

**There is no second list of skills.** The `SkillRegistry` has them, and `RoutingPrompt.skills` keeps only what they declared when the prompt was built, so that an answer is checked against exactly what the model was offered.

### The system prompt, annotated

Complete, as the model gets it with the skill `datetime` alone. `test_routing_prompt.py` compares it word for word. **With `translation`, three lines follow after 5:**

```text
- translation: Says given words or sentences in another language. Not for questions about a language itself.
  - text: Which exact words should be translated? Without quotation marks.
  - target_language: Into which language? Its name, as the user wrote it. Null if the user names none.
```

**The rest, line by line:**

| | Text | Source | Job |
|---|---|---|---|
| **1** | `You route requests sent to a personal assistant. Choose the one label that fits the user's request and fill in its arguments. Copy text arguments exactly as the user wrote them. Use null for an argument the user did not give. Do not answer the request.` | `ROUTING.instruction` | Identity, constraints |
| **2** | `language: In which language is the request itself written? Not a language that it only mentions. One of: en (English), it (Italian), es (Spanish).` | `ROUTING.language_question`, `.languages` | Output |
| **3** | `Labels:` | `routing_prompt.py` | |
| **4** | `- datetime: Tells the current local time, today's date or today's day of the week. Not for other places, other days, opening hours or calculations with dates.` | `DateTimeSkill.description` | Capabilities |
| **5** | `  - query: What is asked for? One of: time (The current time of day), date (Today's date), weekday (Today's day of the week).` | `DateTimeSkill.arguments` | Capabilities, output |
| **6** | `- general_question: Anything else that a conversation can answer in words` | `ROUTING.no_skill` | Capabilities |
| **7** | `- unsupported_action: Something that must happen outside this conversation and that no other label can do` | `ROUTING.no_skill` | Constraints |
| **8** | `- ambiguous: Several labels, or several values of an argument, fit equally well, and the request does not say which one is meant` | `ROUTING.no_skill` | Constraints |
| **9** | `- uncertain: Another label may be meant, but the request is too unclear or incomplete to tell` | `ROUTING.no_skill` | Constraints |

The jobs are those of lesson 2.4 of the course. An empty line follows 1 and 2.

### One declaration, three uses

`Argument("query", "What is asked for?", {"time": …, "date": …, "weekday": …})` becomes

| Use | With choices | Without choices, such as a text to translate |
|---|---|---|
| Line in the prompt | `One of: time (…), …` | Only its description |
| Field of the schema | `{"enum": ["time", "date", "weekday", null]}` | `{"type": ["string", "null"]}` |
| Check of the answer | Is one of them | Stands in the request, word for word |

The schema is an `anyOf` with one branch for each label. This is the one for `datetime`:

```json
{"type": "object",
 "properties": {
   "intent": {"type": "string", "enum": ["datetime"]},
   "language": {"enum": ["en", "it", "es", null]},
   "arguments": {"type": "object",
                 "properties": {"query": {"enum": ["time", "date", "weekday", null]}},
                 "required": ["query"], "additionalProperties": false}},
 "required": ["intent", "language", "arguments"], "additionalProperties": false}
```

The branch for `translation` has `text` and `target_language`, both `{"type": ["string", "null"]}`. The branches of the four labels without a skill have an empty `arguments`. Each argument is `required` here, also an optional one: the model must name it, and may say `null`. **Neither prompt nor schema tells the model which arguments are optional.** No skill of today has one.

### The provider request

The body of `POST /api/chat`, built by the Ollama adapter. The values from the profile are examples.

```json
{"model": "qwen3.5:9b",
 "messages": [{"role": "system", "content": "the text above"},
              {"role": "user", "content": "Hey, what time is it?"}],
 "stream": true,
 "options": {"num_predict": 200, "temperature": 0, "seed": 0, "presence_penalty": 0, "num_ctx": 4096},
 "think": false,
 "format": {"anyOf": ["one branch for each label"]}}
```

| Part | From | Fixed |
|---|---|---|
| `messages[0]`, `format` | `RoutingPrompt` | At the start, the same for every request |
| `messages[1]` | `RunContext.text`, without spaces at its ends | **For each request** |
| `num_predict` | 200, and the length of the request on top if any skill copies text | **For each request** |
| `temperature`, `seed`, `presence_penalty` | `LLMRouter` | In the code |
| `model`, `num_ctx`, `think` | The profile in the configuration | At the start |
| `stream` | The adapter | In the code |

- **The words of the user are the user message, unchanged.** No history, no text of a channel, no clock.
- **Everything fixed comes first,** so that Ollama can reuse it.
- The limit of 10 s is kept by Nexus, and is no part of the request.
- **What the model reads is still another text:** the service puts the messages into the form that the model was trained with. Nexus does not see that one.
- The reference is Experiment 005 of `decision-routing-lab`: same model, form of prompt and schema, temperature, penalty and limit.

### The fingerprint

`routing`, and the first 12 characters of SHA-256 over the system prompt, a zero byte and the schema as JSON. With `datetime` and `translation`, it is `eb26efe1d83f`, and with `datetime` alone `8d4bf69903a5`. Until 2026-12-31 it was `fdcecbd6bf0b`, with [examples in two labels](#no-examples-in-the-generic-labels).

| Changes it | Does not change it |
|---|---|
| Any word of the instruction or of a label | What the user says |
| A skill, its description, an argument, a choice | The name of the prompt |
| The order of skills, arguments or choices | Temperature, seed, limits, `num_ctx`, `think` |
| A language | The model |

**So the same fingerprint means the same instructions, and not the same request.** The record has the model beside it. The other settings are in the detailed diagnostics of [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md). `answer_schema` in the records is a second fingerprint, of the schema alone.

### Constrained classification, and not tool calling

| | **Here** | **Native tool calling** (Milestone 08) |
|---|---|---|
| Question to the model | *Which of these labels is it?* | *Here are tools. Use one if you need it* |
| Where skills are described | In our own text | In a field `tools`, which the service puts into the prompt |
| Answer | Text in a given form, `message.content` | A separate field, `message.tool_calls` |
| Must it choose? | Yes, always exactly one label, also *none of them* | No. It may simply answer |
| Afterwards | The run acts once. The model never learns the result | The result goes back to the model, which goes on |
| Who limits it | The schema, and then our code | The service, the form of the model, and then our code |

Both can use the same declarations of the skills. Today the adapter refuses an answer with `tool_calls`, because nobody asked for one.

## 4. Two languages

| | Is | Used for |
|---|---|---|
| `language` | In which language **the request** is written | `SkillCall.language`: in which language Nexus answers |
| `target_language` | An argument of the translation skill | Only that skill |

*Translate Good morning into Italian* should have `language = en` and `target_language = Italian`. They stand in different places of the answer, and the code never takes one for the other. **The model does:** for such requests in English, it mostly gave the target as the language of the request ([EXP-021](../learning/experiments/EXP-021-Generic-Labels-and-a-New-Skill.md#5-the-language-of-the-request)). The translation is not affected, because only the argument decides it.

**A client that knows the language is not overruled.** With voice, speech recognition decides, as before. The model decides only in the written chat, where nobody knew it. For another language than the three, the answer is `null`, and the skill falls back to English.

This closes the gap that Kenneth accepted with L-F: *Che ora sono?* in the chat gets an Italian answer, if the model names the language rightly.

## 5. What code checks

**The schema guides the model and proves nothing.** An answer can end too early.

| The answer | Outcome |
|---|---|
| Not complete, not JSON, other fields, unknown label, value or language | `failed` |
| **A required argument is `null`** | **`uncertain`** |
| **A text that does not stand in the request,** letter for letter | **`uncertain`** |
| A label for doubt | `ambiguous` or `uncertain` |
| Everything right | `SkillCall`. Missing optional arguments are left out |

- **Doubt has a meaning and no number.** Qwen exposes no confidence, and we do not ask for an invented one. What we can see is a missing argument, an invented text, or the model's own label for it.
- **The check of texts answers a finding of the lab:** all five models invented missing details, and some changed what they copied. For texts, code can see this with certainty. **For one of a list, it cannot:** an invented choice looks like a real one. EXP-021 confirmed it: *into Portuguese* became `es`. So `TranslationSkill` declares its target as a text, the name of the language in the user's words. **Rule for later skills:** declare as a text what the user must have said, if a wrong value does harm.
- No second attempt. The log names the kind of fault, and never the answer.

## 6. Failures and time

- **A failed router fails the run,** with the new reason `routing_failed`. *Nexus could not decide how to handle your request.* It is spoken in three languages. The conversation is not asked.
- **10 s for a decision,** with the time to load the model. It must be shorter than `step_timeout`, which is checked at the start.
- **Cancelling** passes through, and the model is released first. A defect stays an exception.
- **Same provider as the conversation,** and so one common limit. If it is full, the router says `failed` and does not wait.
- `LLMRouter` keeps nothing about a request. Chat and voice share one.

## 7. The provider contract

Two optional fields, `InferenceRequest.answer_schema` and `GenerationOptions.presence_penalty`. The Ollama adapter sends them as `format` and as an option. **Without them, a request is the same as before.**

`ModelCall` now gets a finished request instead of building one. Its checks and measurements are used for both kinds of calls, and exist once.

## 8. Records

**Two inferences of a run are never added up.**

| | Where |
|---|---|
| Of the router | `route.attempts[].model_call`, new. Its offset counts from the start of the attempt |
| Of the answer, by the conversation or by a skill | `model_call` of the run, as before |

- Same form for both, now with the name and the fingerprint of the prompt.
- **Activity:** an attempt says which model was asked, and its tokens. The totals of the page are about answers, as before.
- **LangSmith:** the call is a part of the step `route`. There, the total of a run contains both.
- Not stored: request, prompt, answer, arguments. Old records stay readable, and `schema_version` stays 1.
- **If a run is cancelled during routing,** its call is in `interrupted_route_calls`, since [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md#3-a-cancelled-call-stays-visible). [How the records belong together](../architecture.md#what-the-records-say-about-it).

## 9. The setting

```toml
[routing.llm]
enabled = false
timeout = 10.0
```

**Off:** the chain has the phrases alone, as before. **On without inference:** Nexus refuses to start. The time limit must be shorter than `step_timeout`.

Both values can be changed in the file, or on the Settings page under **Inference**. They need a restart. The page refuses what Nexus would not start with.

## 10. What is not known

**The code is tested, and the decisions of the model are hardly evaluated.** The live test showed that it works, not how often. The lab measured something similar and not the same:

| | Lab | Nexus |
|---|---|---|
| Skills | Six | Two |
| Its `datetime` | Also other places and calculated dates; the weakest one in the first experiment, 5 of 9 | Only here and now |
| Language of the request | Not asked | A field of its own |
| Labels for doubt | None | Two |
| Result | Intent and all arguments right in 109 of 123. *Exploratory* by its own words, without review by native speakers | All 54 invented requests of [EXP-021](../learning/experiments/EXP-021-Generic-Labels-and-a-New-Skill.md) right, not independent of the design, and [live requests](#13-live-verification), judged by Kenneth |

**To watch first:**

1. **Requests that work today and might be refused.** *Translate this* is answered by the conversation, and could be taken for an action that nobody can do. EXP-021 found no refused one among 54 requests.
2. ***What time is it in Tokyo?*** must not get the local time.
3. **Labels for doubt could attract clear requests.**
4. **Slower conversations.** One more call, about 0.4 s for one label in the lab and 0.8 s with arguments. And the prompt of the router stands between two turns, so Ollama may forget the conversation. [EXP-020](../learning/experiments/EXP-020-Date-and-Time-in-the-Prompt.md#4-what-a-changing-minute-costs) showed what that can cost: 2.5 s instead of 0.1 s.

It stays off by default. *The [first evaluation](../../evals/benchmarks/translation/README.md) of 2026-12-31 covers translations in the written chat, and no other requests.*

## 11. How TranslationSkill was added

**One class, its prompt, and one entry in the runtime** (commit `893c2a7`). The criterion from the beginning of this document is met:

| Part | Changed for it? |
|---|---|
| `skills/translation/skill.py`, `prompt.py` | **New.** Name, description, arguments, the names of languages, the prompt, the sentence for an unsupported language |
| `core/runtime.py` | `SkillRegistry([DateTimeSkill(…), TranslationSkill()])`. And `check_skills()` refuses a language policy that a skill cannot have |
| `harness/skill.py` | A small contract, `LanguageDecidingSkill`: *the arguments of this skill decide the language of its answer.* Only the settings read it |
| `LLMRouter`, `RoutingPrompt`, `CompositeRouter` | **No line** |
| `AgentEngine`, `ModelCall`, the records | **No line** |
| `ROUTING` in `core/prompts.py` | [The examples left two labels](#no-examples-in-the-generic-labels). No text about translation came in |

**Why nothing else was needed,** step by step:

1. `_create_llm_router()` takes every registered skill that declares arguments. It does not ask which.
2. `RoutingPrompt.build()` writes its lines and its branch of the schema from the declaration.
3. `_read()` checks the answer against the same declaration. Both arguments are texts, so both must stand in the request.
4. `AgentEngine` finds the skill by the name in the `SkillCall`, and gives it `context.model`, which every skill gets.
5. The skill turns *spagnolo* into `es`, or says that it cannot. It knows a list of names, also regional ones such as *Mexican Spanish*, which means `es` and nothing more. **Any other word beside the name makes it refuse,** so *Portuguese, not Spanish* is not Spanish. **The router never knows what a language is worth to a skill.**
6. `SkillResult.language` names the language of the answer. Record and voice already used it. *Since the independent code review, `SkillResult.chose_language` also says that the skill decided on it. Any skill can use it.*

`test_routing_prompt.py` has the fingerprint of the prompt with both registered skills. `test_new_skill_needs_no_change_of_engine_or_router` proves the same with a skill that exists only in the test.

### No examples in the generic labels

**Decided by Kenneth on 2026-12-31, after [EXP-021](../learning/experiments/EXP-021-Generic-Labels-and-a-New-Skill.md).** The labels named examples: *translating* in `general_question`, and *buying, booking, playing music, sending messages or switching something on* in `unsupported_action`.

- **Why they are gone:** what skills can do belongs to the skills. An example in a generic text is a claim about what Nexus has no skill for, and each new skill could make it wrong. **Now a new skill needs no change of `ROUTING`.**
- **Skills still come first:** *Anything else*, and *that no other label can do*.
- **Measured:** the examples changed no verdict, neither for better nor for worse.
- **The prompt is another one,** `eb26efe1d83f` with both skills. The four live requests of section 13 were made with the earlier one.

### Known limitation: a target that the user has excluded

If the model copies only `Spanish` from *into Portuguese, not Spanish*, nothing notices it: the word stands in the request. Until the independent code review of 2026-12-31, the skill even took it from the complete phrase. **How often the model does this is not known.** [24 requests](milestone-06-prompt-architecture.md#8-evaluation) are prepared for the evaluation in 06.6.

**Evaluated on 2026-12-31:** in nine runs of three such requests, the model copied the wanted language each time, and never the excluded one. That is little evidence. The violated exclusion that was found has another way: [the router was not sure, and the conversation translated](../../evals/benchmarks/translation/README.md).

### Known limitation: the language of a request in the written chat

**For a translation, the model often names the target as the language of the request,** mostly for requests in English. In EXP-021, 9 of 54 requests were affected with the prompt that is used now, all of them translations into a supported language.

- **Not affected:** the translation and its language, which the named target alone decides. Voice, where speech recognition decides the language. All other requests in EXP-021.
- **Affected:** the record of a request in the written chat, where the routed language is wrong. The source of the answer's language is right since the independent code review of 2026-12-31: `skill`, also if the wrong language equals the target. Older records say `router` then. The sentence about an unsupported language could come in another language, which did not happen there.
- **Not corrected in this milestone,** by decision of Kenneth. [D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language) has it.

## 12. Results on 2026-12-30

| Check | Result |
|---|---|
| Affected Python tests: router, chain, engine, contract, adapter, activation, settings, voice pipeline, records, Activity, API | **1342 passed** |
| Activity, chat, settings and voice history in Chromium | **110 passed** |
| After the settings were made editable: administration, configuration, activation, settings and policies; the Settings page in Chromium | 157 and 19 passed |
| Eleven defects put in on purpose, such as *invented text accepted* | All found |
| Ruff, format, Pyright | No error |

**Not run at that time:** the full regression suite, WebKit and Firefox. They ran for the [closure of Milestone 06](../handoffs/milestone06.md#4-tests-review-and-evaluation).

## 13. Live verification

**By Kenneth on 2026-12-30, with the Donkey and `qwen3.5:9b`: successful, and the checkpoint is accepted.** The table comes from the stored records of Nexus. They hold no words, so it does not say what was asked. That the decisions were right is Kenneth's judgment.

| Time (UTC) | Router | Then | Time to decide | Input, of it reused | Output |
|---|---|---|---|---|---|
| 16:41 | `selected` | Skill `datetime` | 5.77 s, of it 4.5 s to load the model | 300, 0 | 36 |
| 16:42 | `unsupported` | Fixed sentence, no second call | 1.14 s | 297, 0 | 31 |
| 16:43 | `selected` | Skill `datetime` | 0.71 s | 298, 280 | 36 |
| 16:44 | `no_match` | Conversation, answered | 0.57 s | 297, 280 | 28 |

- **Three of the outcomes occurred, and no failure.** All with the prompt `fdcecbd6bf0b`.
- **A warm decision takes about 0.6 to 0.7 s,** as the lab let us expect. Loading fits into the 10 s.
- **The conversation lost its cache, as feared in section 10.** Its answer reused 0 of 200 tokens, although three earlier turns were sent. That took 0.39 s here and grows with the history. *One case, and the cause is not proven.*

**With `TranslationSkill`, by Kenneth on 2026-12-31, with the Donkey: successful and accepted.** From the stored records again, eight requests, all with the prompt `eb26efe1d83f`:

| | Requests | Time to decide | Time of the skill |
|---|---:|---:|---:|
| English to Italian | 5 | 0.93 to 3.44 s | 0.13 to 0.31 s |
| English to Spanish | 1 | 1.43 s | 0.32 s |
| Italian to English | 1 | 0.86 s | 0.26 s |
| Unsupported language, no second call | 1 | 0.77 s | Under 1 ms |

In all seven translations, the language of the answer came from the skill, and differed from that of the request. **The decision takes longer than the translation.** Why one took 3.44 s was not examined.

**Not shown by the records of 2026-12-30:** a request from the written chat, and with it the language named by the model; `ambiguous`, `uncertain` and `failed`; several requests at once.

## 14. Decisions

By Kenneth, 2026-12-30:

| # | Decision |
|---|---|
| **L-A** | **Revised.** Skills declare typed arguments, and the router derives its schema from them. No catalogue of prewritten calls, no second registry |
| **L-B** | Two optional fields in the provider contract |
| **L-C** | **Revised.** No invented numbers. `uncertain` and `ambiguous` are kept as outcomes with a meaning, and a missing argument is one of them |
| **L-D** | A failed router fails the run, with `routing_failed` |
| **L-E** | Same provider and limit, 10 s |
| **L-F** | The language of the request is kept apart from a target language |
| **Prompts A, D** | Texts in Python modules, [since 2026-12-31 in files](../adr/0011-prompts-and-model-access-for-skills.md#1-all-static-instructions-are-text-files-in-one-package); name and fingerprint |
