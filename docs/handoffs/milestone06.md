# Handoff: Milestone 06, prompt architecture and model-assisted skills

Written 2026-12-31 for whoever continues, person or coding agent. Read `AGENTS.md` first, then the [architecture](../architecture.md) and the [handoff of Milestone 05](milestone05.md). The voice path and its operation are still described in the [handoff of Milestone 04](milestone04.md).

| | State on 2026-12-31 |
|---|---|
| **Functionality** | Complete, and **accepted by Kenneth** |
| **Evaluation** | **Accepted as a historical snapshot, with [exceptions](#5-known-limitations).** No unqualified pass, and no approved baseline |
| **Final regression** | **Passed** on 2026-12-31, with the accepted exception T2; see [section 4](#4-tests-review-and-evaluation) |
| **Independent review** | **Complete and accepted,** with `351f8c7`; see [section 4](#4-tests-review-and-evaluation) |
| **Closure** | **Closed on 2026-12-31:** formally accepted by Kenneth, and merged into `main` as `78f312e` |
| **Milestone 03** | Stays open. D2 and D3 are mandatory for it |
| **Next** | [Milestone 07](../roadmap.md#milestone-07), Execution Architecture and Reusable Entry Points. Not begun, and it needs a specification first. Tools follow as Milestone 08 |

## 1. Outcome

Nexus translates between English, Italian and Spanish, in the chat and with the Donkey. It is the first skill that asks a model. The way there is the real result: prompts have an owner and an identity, routers form a chain, and each model call can be inspected.

| Delivered | Where it is specified |
|---|---|
| Composable routing: a chain of routers with named reasons for having no answer | [ADR 0010](../adr/0010-composable-routing.md) |
| Prompts as files in one package, each with a name and a fingerprint; one bounded model call for a skill | [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md) |
| `LLMRouter`: the local model chooses a skill and its arguments. **Off by default** | [ADR 0012](../adr/0012-model-assisted-routing.md) |
| Records and inspection of model calls, on the Activity page and as an export. Stored text is off by default | [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md) |
| `TranslationSkill` | [Specification, section 6](../specifications/milestone-06-prompt-architecture.md#6-translation-the-first-model-assisted-skill) |
| An evaluation with the real local model | [evals/README.md](../../evals/README.md) |

## 2. Architecture

```text
request ─> PhraseRouter ─no match─> LLMRouter ─selected─> check of the arguments ─> skill
               │                    (off by default)                                 │
               │ selected                 │ no match, uncertain, ambiguous           └─ context.model, once
               └──> skill                 └──> conversation with the model
```

**Keep these properties:**

- **Chat and voice share one harness and one `SkillRegistry`.** A skill does not know who asked.
- **The harness has no sentence about Nexus,** and imports nothing but itself and the standard library.
- **What the model chooses is a proposal.** Code checks the skill and its arguments, and compares a copied text with the request.
- **A skill declares itself once.** Prompt, schema and check of the router come from that declaration. A new skill changes neither `LLMRouter` nor the engine.
- **A skill gets one call to the model, only while it runs,** and never the provider, its address or its key.
- **`uncertain` and `ambiguous` may be talked about, and never acted upon.** This matters as soon as a skill or tool can change something.
- **The words of a user are never part of a fingerprint,** and never in the standard records.
- **An explicit target language is never replaced** by a language policy.

| Code | |
|---|---|
| `harness/router.py`, `harness/llm_router.py`, `harness/routing_prompt.py` | The chain, the router with a model, and its prompt |
| `harness/prompts.py`, `prompts/`, `core/prompts.py` | The contract, the texts, and which text belongs where |
| `skills/translation/` | Target languages, prompt and skill |
| `scripts/translation_evaluation.py`, `evals/` | Evaluation |

## 3. Running it

As in [Milestone 05](milestone05.md#3-running-it), with these differences:

- **Translation needs inference and `[routing.llm] enabled = true`.** Without it, no phrase finds the skill, and the conversation answers.
- With `LLMRouter`, each request without a matching phrase costs one more call. In the evaluation, that took 1.05 s (median).
- The local `config/nexus.toml` is personal, and must not be replaced.
- **The evaluation asks the real model.** It is started on purpose, and is no part of the regression suite.

## 4. Tests, review and evaluation

| Check | Result |
|---|---|
| Full Python suite | **2554 passed,** none failed or skipped |
| Browser tests in Chromium, Firefox and WebKit | **585 passed,** none failed or skipped |
| Ruff, format, Pyright | No findings |
| Pyright for the browser tests | One error, the accepted [T2](../roadmap/deferred-work.md#test-maintenance). The test itself passes |

**What was tested:** the code of `be86ff8`, on 2026-12-31. The run began before that commit was amended, and the amendment changed only four files with documents and results in `evals/`. Application, tests, scripts and dependencies are the same. After it, only documents were changed.

**The merge:** pull request #12, `78f312e`, with exactly the content of the approved branch at `81a0ef9`. On it, the Python suite passed again with 2554 tests, and Ruff, format and Pyright without findings. The browser tests were not repeated, because nothing that they test had changed.

**The review:** three findings were corrected and one observation is documented. The [record](../specifications/milestone-06-code-review.md) has all of them. `351f8c7`, a follow-up to the first finding about the redaction of credentials, was reviewed independently as the last one, without a blocking finding. **No review point is open.**

**The evaluation, on 2026-12-31:** 42 requests, three times each, with `qwen3.5:9b` in local Ollama.

| | |
|---|---|
| Automated scoring | 126 of 126 |
| Checked up to the outcome | 114 runs. In the other 12, the conversation answered, and only the decision of the router was scored |
| Medians | Routing 1.05 s, skill 0.25 s, total 1.32 s |
| Configuration, data and exceptions | [The snapshot](../../evals/benchmarks/translation/README.md) |

**Software tests say nothing about the model, and the evaluation says nothing about the Donkey.** It used the text engine of the chat, without a browser: a translation typed into the real page with the real model is not recorded. On the Donkey, three of six directions are shown: English to Italian, English to Spanish, and Italian to English.

## 5. Known limitations

**Accepted by Kenneth for now, from the evaluation:**

- **The conversation may translate where the router had declined.** 7 of 12 such answers have a language that the dataset forbids. **One violated an explicit exclusion.** Six answered an undecided choice, such as *into English or Italian*, with both languages, and whether that is wrong is not decided.
- **The language of a request in the written chat is recorded wrongly** in 15 of 42 requests. A Spanish request was refused in Italian for that reason.
- **Nobody has judged the quality of the translations.**

**Others:**

- Copying many requests with their model calls is slow with a large history ([D26](../roadmap/deferred-work.md#d26-copying-many-requests-at-once)).
- Redaction of credentials is no guarantee. A key that is cut at the limit of 4001 characters may stay in part ([ADR 0013](../adr/0013-inference-observability-and-diagnostics.md)).
- The protection of a text that looks like an instruction is a prompt, and so a soft limit.
- `inference.system_prompt` replaces the sentence about abilities too.

## 6. Deferred work

The [register](../roadmap/deferred-work.md) is the authority.

| Topic | Entry |
|---|---|
| Scoring of conversation answers, expectations for undecided requests, a first approved baseline, issue #11 | [D27](../roadmap/deferred-work.md#d27-exceptions-of-the-translation-evaluation) |
| Judgments on EXP-018 and on the translations, and Teachable Moment 13 | [D28](../roadmap/deferred-work.md#d28-judging-the-quality-of-translations) |
| Execution pipelines and entry points, issue #10, now Milestone 07 | [D29](../roadmap/deferred-work.md#d29-execution-pipelines-and-entry-points) |
| Three directions with the Donkey, and the older physical trials | [D18](../roadmap/deferred-work.md#d18-remaining-physical-validation) |
| Language of a request | [D17](../roadmap/deferred-work.md#d17-recognition-and-choice-of-language) |
| Distorted and slower speech | [D23](../roadmap/deferred-work.md#d23-distorted-and-slower-speech) |
| Repeat skill | [D25](../roadmap/deferred-work.md#d25-repeat-skill) |
| Tools, and the agentic loop, now Milestone 08 | [D22](../roadmap/deferred-work.md#d22-agentic-tool-execution) |
| Type error in a browser test | [T2](../roadmap/deferred-work.md#test-maintenance) |

## 7. Closure

| Condition | State |
|---|---|
| Formal acceptance | Done, 2026-12-31 |
| Evaluation recorded, with its exceptions | Done |
| Learning documents | Done, except for Teachable Moment 13, which is deferred |
| Final regression | Passed, with the accepted exception T2 |
| Independent review, with `351f8c7` | Done, and accepted |
| Merge into `main` | Done, `78f312e` |
