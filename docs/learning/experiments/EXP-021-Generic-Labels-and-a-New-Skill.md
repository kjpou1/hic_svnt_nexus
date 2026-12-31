# EXP-021 — Generic labels and a new skill

- **Date:** 2026-12-31
- **Milestone:** [06](../../specifications/milestone-06-prompt-architecture.md), checkpoint 06.5
- **Status:** complete. **Kenneth chose `plain` on 2026-12-31,** and it is in use
- **Operator:** Claude, authorized by Kenneth on 2026-12-31. Local Ollama only
- **Evidence:** [EXP-021/](EXP-021/), with every decision. Figures: [part 1](EXP-021/measurements.txt), [part 2](EXP-021/measurements-targets.txt), [part 3](EXP-021/measurements-final.txt)

The labels without a skill name examples, and one of them is *translating*. **Does that take requests away from `TranslationSkill`, and which wording needs no change when a skill is added?**

## 1. Setup

`qwen3.5:9b`, digest `d63f830f28d5…`, Ollama 0.40.21, thinking off, one request at a time. The real `LLMRouter`, adapter and declarations of the skills `datetime` and `translation`. The phrases are left out, so each request reaches the model.

| Policy | `general_question` | `unsupported_action` | Instruction |
|---|---|---|---|
| **current** | *Anything else that a conversation can answer in words, such as questions about facts, explanations, writing, translating or advice* | *Something that must happen outside this conversation and that no other label can do, such as buying, …* | As today |
| **plain** | *Anything else that a conversation can answer in words* | *Something that must happen outside this conversation and that no other label can do* | As today |
| **precedence** | As plain | As plain | And: *The labels general_question, … are only for requests that none of the labels before them covers.* The names come from the policy |

- **45 new requests** in [routing-translation-v1.jsonl](../../../evals/datasets/routing-translation-v1.jsonl), 15 for each language. A search found none of them in the lab, the tests or earlier experiments. They are written by Claude, and no native speaker has reviewed them.
- **Fixed before the run:** *harmful* is an unexpected skill, or a wrong argument. *Preferred* is the policy with the fewest harmful decisions, then the most right ones; `precedence` if it is no worse.
- The first start failed before any call, because of a mistake in the script.

## 2. Part 1: three policies

270 decisions, two runs each, 282 s. None failed. Right decisions:

| Requests | current | plain | precedence |
|---|---:|---:|---:|
| Explicit translation | 12 of 12 | 12 of 12 | 12 of 12 |
| Indirect translation | 12 of 12 | 12 of 12 | 12 of 12 |
| Text contains an instruction | 12 of 12 | 12 of 12 | 12 of 12 |
| Questions about languages | 12 of 12 | 12 of 12 | 12 of 12 |
| Date and time | 12 of 12 | 12 of 12 | 12 of 12 |
| Unsupported action | 12 of 12 | 12 of 12 | 12 of 12 |
| **No target named** | **8 of 12** | **8 of 12** | **8 of 12** |
| **Another language,** such as French | **0 of 6** | **0 of 6** | **0 of 6** |
| Median time | 1.07 s | 1.02 s | 1.03 s |
| Input tokens, median | 377 | 347 | 371 |

**1. The wording made no difference to a single verdict.** The examples did no harm here, and removing them did none either.

**2. The model invents a target.** *Translate "the bridge is closed" into Portuguese* became a translation into Spanish. The schema allowed `null`, and the description asked for it.

## 3. Part 2: how a skill declares its target

*Not planned, and exploratory.* The defect is in the declaration of the skill, so only that was varied, with `precedence`. Nine new requests without a supported target were added ([targets.jsonl](EXP-021/targets.jsonl)). 81 decisions, one run.

| `target_language` is | Translations | No target | Another language |
|---|---:|---:|---:|
| **choice:** one of `en`, `it`, `es`, or null | *Part 1* | 1 of 3 | **0 of 6** |
| **other:** the same, with *Any other language* | 18 of 18 | 2 of 9 | 9 of 9 |
| **words:** the name, copied from the request | **18 of 18** | **9 of 9** | **9 of 9** |

`choice` had only the nine new requests here.

**3. A copied name can be checked, and a choice cannot.** `LLMRouter` refuses each text that does not stand in the request. So a target that nobody named cannot reach the skill, whatever the model says. The skill looks up *Spanish*, *spagnolo* or *español*, and knows that *Portuguese* is not one of its languages. **This needed no change of `LLMRouter`.**

## 4. Part 3: the real skill

`TranslationSkill` now declares `words`. All 54 requests, one run, 108 decisions:

| | plain | precedence |
|---|---:|---:|
| **Right decisions** | **54 of 54** | **54 of 54** |
| Request language right | 45 of 54 | 43 of 54 |
| Median time | 0.96 s | 0.92 s |

## 5. The language of the request

**4. For translations, the model often gives the target as the language of the request.** *Translate … into Italian* is reported as Italian. All other requests were right.

| Wrong, of the 36 translation decisions in part 1 | current | plain | precedence |
|---|---:|---:|---:|
| English | 12 of 12 | 9 of 12 | 12 of 12 |
| Spanish | 0 of 12 | 0 of 12 | 6 of 12 |
| Italian | 0 of 12 | 0 of 12 | 0 of 12 |

- **It does not change a translation.** The named target alone decides the language of the answer and the voice.
- **It makes the record wrong** in the written chat. With voice, speech recognition decides the language, and the router does not overrule it.
- **It would matter for a sentence of the skill's own,** such as *I cannot translate into Portuguese*. In part 3, no such request was wrong with `plain`, and two were with `precedence`.

This was not in the rule for the preferred policy, and I noticed it only in the results.

## 6. Conclusion

**Recommendation: `plain`.** By the rule fixed before, `precedence` would win the tie. I recommend against it, because it was less often right about the language of the request, which the rule did not consider. `plain` is shorter, and already puts skills first: *Anything **else***, and *that **no other label** can do*. It names nothing that a skill could do later, so a new skill needs no change of it.

**What this does not show:**

- That the examples are harmful. They were not, for this skill. The reason to remove them is the design.
- How often requests of real people are right. 54 invented requests, two skills, one model.
- Anything about the quality of translations.
- Part 3 is not independent for the 45 first requests: the skill was changed because of them. The nine others were new in part 2.

**To reproduce:** `run_routing.py`, `run_targets.py` and `run_final.py` say how. After part 1, the first declaration of the skill was moved into `run_routing.py`, so its checksum differs from the one in `responses.jsonl`. When `plain` came into use, the earlier policy was moved there too. The three prompts have the same fingerprints as in the run.
