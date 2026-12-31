# Milestone 06: independent code review

**Status:** the review was passed on by Kenneth on 2026-12-31, with three findings and one observation about performance. All three findings were reproduced, and corrected on the same day after Kenneth accepted the proposals. The observation was measured, and is a known limitation.
**The corrections were reviewed independently too, on the same day.** Findings 2 and 3 and the limitation of finding 4 are accepted. For finding 1, objects and arrays were right, but a JSON string that stands alone was not. That is corrected with `351f8c7`, **which was reviewed independently and accepted on the same day.**
**The review is complete and accepted. The milestone is closed.** The [evaluation](../../evals/benchmarks/translation/README.md) has run since and is accepted with exceptions; [regression and closure](../handoffs/milestone06.md#4-tests-review-and-evaluation).

## Accepted: prompt texts as files

**Commit `d0f0355`.** The extraction of all static instructions into [one package](../../src/hic_svnt_nexus/prompts/README.md) passed the independent review of the source, and the check that all prompts are equal to those before. Kenneth accepted the checkpoint on 2026-12-31. [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md#1-all-static-instructions-are-text-files-in-one-package) has the decision.

## Accepted: the routing documentation

**The review of [Routing Design and Evaluation](../learning/routing-design-and-evaluation.md) is complete.** Kenneth accepted it on 2026-12-31, with `001e0a4` (charts) and `a6c0ba4` (findings of the laboratory). The last correction he asked for limits its section on live verification to the Donkey, and keeps automated browser tests apart from it. This is a review of documentation, and evaluates no routing.

## Findings

| # | Finding | Severity | Verdict | Correction |
|---|---|---|---|---|
| [1](#1-credential-redaction) | Credentials that JSON escapes are missed, and replacing can make JSON invalid | P2; invalid JSON P3 | Confirmed | `ffcd20c`, accepted for objects and arrays. `351f8c7` for a string alone, **accepted** |
| [2](#2-translation-target) | A supported language is accepted although it is negated | P2 | Confirmed in the skill. Never seen from the model | `973bc42`, **accepted** |
| [3](#3-source-of-the-language) | The language of an answer is attributed to the request or the router instead of the skill | P3 | Confirmed in records and exports | `8df8cb0`, **accepted** |
| [4](#4-copying-many-requests) | Copying many requests reads the store again for each | Observation | Measured. No defect with the default size | None, by decision. **Accepted as documented** |

The severities of findings 1 to 3 are those of the review. That invalid JSON is only P3 is our assessment.

## 1. Credential redaction

**Evidence, with invented keys:** a key stayed in the file if JSON had it as `sk\u002d…`, behind `\b`, `\f`, `\u001b` or `\u003c`, with `\/` or `\u00E9` in it, or with quotation marks in JSON within JSON. If a configured key was `n0123456789` and a text had a line break before `0123456789`, the replacement took the `n` of `\n`. The body was no valid JSON any more, and **a routing decision with that text was not stored at all.**

**How likely:** the body of a request has few escapes, so it needs an unusual character beside the key. The answer of a model may have any. The invalid JSON needs a coincidence.

**Correction:** JSON is read string by string, by what each string means. Only a string with a credential is written anew, and without one the text stays as it was, character for character.

**Followed up:** the review of `ffcd20c` found that only objects and arrays were read as JSON. For a text that is a single JSON string, such as `"sk\u002d…"`, both defects were still there, and we reproduced them. Since `351f8c7`, such a string is read by its meaning too.

**The review of `351f8c7`,** passed on by Kenneth on 2026-12-31. The reviewer read the published code and tests on GitHub, and reported:

- 60 of 60 published test cases of redaction passed when they were executed directly.
- With the earlier condition for the type of the JSON put back, six cases failed.
- Five additional checks, that a string and an object are treated alike, passed.
- **No blocking finding.** The limitations below stay accepted.

**Found while looking at it: stored voice turns were not checked at all.** They now use the same function, count what was removed, and say so on the page and in the copies.

**Not changed:** what the model is sent, and what the user gets.

**It is still no guarantee.** [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md#how-checkpoint-2-does-it) has the limits, such as JSON that was cut off. **One was added after the review:** a text of a voice turn is cut to 4001 characters when it is captured, and only then searched. With 10 characters of a key before that boundary, `sk-012345` stayed, and nothing was counted. The storage is not redesigned for this now.

**Tests:** `test_secrets.py`, `test_inference_diagnostics.py`, `test_voice_diagnostics.py`; in the browser `test_a_removed_secret_is_never_shown_as_the_original`, which also proves that the model gets the original, and `test_a_removed_secret_is_told_with_the_turn`.

## 2. Translation target

**Evidence:** `Portuguese, not Spanish`, `not Spanish` and `Spanish or Portuguese` became Spanish, and `anything but Italian` became Italian. One known name anywhere in the text was enough.

**How likely:** the model has to copy the whole phrase. In the final run of [EXP-021](../learning/experiments/EXP-021-Generic-Labels-and-a-New-Skill.md), all 54 copied targets were single words, but none of its requests excluded a language.

**Correction, in `TranslationSkill` only:** a target must be a known name, with nothing around it but words such as *into* or *the language*. Regional names such as *Mexican Spanish* are in the list and mean their base language. Everything else gets the fixed sentence. *A list of negations would have missed "or" and "anything but".*

**What this cannot catch:** the model copies only `Spanish` from *into Portuguese, not Spanish*. 24 requests for this question are [part of the evaluation](milestone-06-prompt-architecture.md#8-evaluation). *On 2026-12-31 the model never did this, in nine runs of three requests of this form.*

**The price:** a regional name that is not in the list, such as *Colombian Spanish*, is refused now and was accepted before.

**Tests:** `test_translation_skill.py`, also with every phrase of the new set.

## 3. Source of the language

**Evidence, through the real engine:** `skill` was recorded only if the target differed from the language that was expected.

| Request | Recorded before | Now |
|---|---|---|
| Italian speech, into Italian | `request` | `skill` |
| Written chat in English, into English | `router` | `skill` |
| Written chat, wrongly taken for Italian, into Italian | `router` | `skill` |
| Unsupported target | `request` or `router` | The same, which is right: the sentence follows the request |

Answers and voices were always right.

**Correction:** `SkillResult.chose_language`, which any skill can use. The engine has one more condition and names no skill. The page now explains this case too.

**Not changed:** older records. And a run that fails before its skill answers keeps the language that was expected.

**Tests:** `test_record_says_who_chose_the_language_of_a_translation`; in the browser `test_language_of_an_answer_is_explained`, and for both copies `test_copies_name_a_skill_that_chose_the_language_of_the_request`.

## 4. Copying many requests

**Measured on 2026-12-31** with invented histories on the computer of Kenneth, without the browser and HTTP:

| Stored | One request | 200 requests, one after the other |
|---|---:|---:|
| 1 MB | 3 ms | 0.35 s, for the 144 that it had |
| 10 MB, the default limit | 25 ms | 4.8 s |
| 50 MB, the largest limit | 124 ms | 23 s |

Between two of them, the store can write. While it copies, the page says *Reading…*. **Nothing is changed now,** by decision of Kenneth. [D26](../roadmap/deferred-work.md#d26-copying-many-requests-at-once) has the possible improvement.

## Checks

| Check | Result |
|---|---|
| New tests against the code before the corrections | They fail there, at least one for each finding |
| Affected Python tests with all corrections | 878 passed |
| Activity and voice history in Chromium, Firefox and WebKit | 195 passed |
| Tests of redaction and of both kinds of diagnostics with `351f8c7` | 98 passed. 6 of the 8 new ones fail without it; the other two hold in both |
| Ruff, format, Pyright | No error in the application. One known error in the browser tests, [T2](../roadmap/deferred-work.md#test-maintenance) |

**Not run for this review:** the full regression suite, the evaluation, and anything with a real model. Both followed for the [closure](../handoffs/milestone06.md#4-tests-review-and-evaluation).
