# Nexus Teachable Moment 12 — A skill that asks the model

**Date:** 2026-12-30  
**Milestone:** 06 — Prompt Architecture and Model-Assisted Skills  
**Checkpoint:** begun in 06.4. To be extended in 06.5 with the first real skill  
**Status:** Living learning document. **The access exists, and no real skill uses it yet.** [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md) is authoritative.

**Kind of evidence:** our code, tests with a scripted model, and the prompts measured in [EXP-018](experiments/EXP-018-Translation.md).

> **The main lesson: do not hand over the thing. Hand over the one permission that is needed, for as long as it is needed.**

## 1. The problem

Until now, a request had two ends: a skill answered, without a model, or the model answered, without a skill. Translation is both. Code knows *what* is wanted, and only the model can do it.

The easy way would be `TranslationSkill(provider)`. One line, and it works in a demonstration.

## 2. Why it matters in an agent harness

What the skill would then hold is the whole model:

- It could ask ten times, or start a call that nobody waits for.
- It would have to check itself whether an answer was cut off or empty. Each skill would do that again, and one would forget it.
- Nothing would be recorded, because **one skill object serves all runs at once.** Whose call was it?
- If the model is busy, the user would hear *something went wrong*.

A harness exists so that this is solved once.

## 3. What our sources say

| Source | Idea | Here |
|---|---|---|
| **Book,** chapter 8 | An agent for one task gets its own prompt, and sees only what the task needs. Limits are enforced by code | **Adapted,** without an agent: one call and no loop |
| **Course,** lesson 2.4 | Prompts are kept apart from the logic | **Adapted:** as text files in [one package](../../src/hic_svnt_nexus/prompts/README.md) since 2026-12-31, but the owner names each file and puts them together |
| **Both** | A tool gets a context from the harness | **Adapted:** `RunContext` has one more field |

One call for each run, bound to a task, is **independent.** It follows from our leases, and we found nothing like it in the parts we read.

## 4. How Nexus does it

```python
text = await context.model.generate(
    SkillPrompt(identity, system="Translate into Italian.", user="Good morning", options=...)
)
```

This is all that a skill sees. Behind it, `SkillModelAccess` in [generation.py](../../src/hic_svnt_nexus/harness/generation.py) uses the same `ModelCall` as the chat, with the same checks and measurements.

```text
engine ─ creates the access ─► skill ─ generate() ─► ModelCall ─► provider
   ▲                                                     │
   └──── closes the access, takes the record ◄───────────┘
```

**Three things are left out on purpose:**

| Not there | Because |
|---|---|
| *You are Nexus ...* | A translator that believes to be an assistant answers questions instead of translating them |
| The history | It costs time, and might pull the translation into another subject |
| The provider's name | A skill that knows it will sooner or later depend on it |

## 5. Why the task matters

*One call* is easy to count. More interesting is the second rule: **only the task that executes the skill may ask.**

A run holds the lease of its conversation. It is released when the run ends, and the next request may begin. Imagine a skill that starts a task for its question and returns early. The lease is released, but the model still works, for a run that no longer exists. In the record, that call is missing.

We could try to find and stop such tasks. It is simpler not to let them begin: the access remembers its task, and refuses every other. **An error that cannot be written needs no cleanup.**

This is the same thought as in [Teachable Moment 08](Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md): what is borrowed goes back before the next one gets it.

## 6. Errors with a reason

The engine turned every exception of a skill into `skill_failed`. For defects this is right, because nobody outside can do anything about them. But *busy* means *try again in a moment*, and that is useful to a person. So a `RunFailure`, which has a reason already, passes through unchanged.

**An error message is for the one who can act on it.**

## 7. Moving a text without changing it

The prompts of chat and voice moved to [core/prompts.py](../../src/hic_svnt_nexus/core/prompts.py), and the shared sentence about abilities now exists once. Everything that we measured holds only for the exact old texts. So we stored all requests before, in 20 combinations of channel, language and setting, and compared them afterwards. **They were identical. No new evaluation is needed, because the model cannot notice the difference.**

Had we improved a word on the way, we would have had to measure again, and would not have known which of the two changes mattered. **Move first, change later.**

*On 2026-12-31 all texts moved again, into [files](../../src/hic_svnt_nexus/prompts/README.md), and were compared in the same way. The fingerprints made it easy to see: none changed.*

From now on, each call records which prompt it had, as a name and a fingerprint of the text.

## 8. What the code taught us

Three places believed that a run has *either* a skill *or* a model call:

- The Activity page showed *First visible text* for both. But the text of a skill is not visible before the skill has ended.
- LangSmith showed the call beside the skill, as if one came after the other.
- The record named the language that the skill was *asked* to answer in. A translation answers in another.

None of them was a mistake before. **An assumption that was always true is written down nowhere, until the first case that breaks it.**

## 9. What 06.5 answered

- **Which prompt does translation get?** V6 of [EXP-018](experiments/EXP-018-Translation.md): the text between marks, and the task again behind it. A text that contains a mark gets other marks, and is never changed. See [Teachable Moment 09](Nexus-Teachable-Moment-09-Instructions-and-Data.md).
- **How long does it take, if router and skill both ask the model?** In [seven live translations](../specifications/milestone-06-llm-router-design.md#13-live-verification), 0.9 to 3.4 s for the decision, and 0.1 to 0.3 s for the translation. *We had expected 0.7 s and the translation on top.* Deciding costs more than the work itself.
- **Did the engine have to change?** [No](../specifications/milestone-06-llm-router-design.md#11-how-translationskill-was-added).

## 10. Knowledge check

1. Why is the access created for each run, and the skill only once?
2. A skill calls `generate()` with `asyncio.create_task`. What happens, and what does it protect?
3. Why does a translation not get the history?
4. The model is busy. What does the user learn, and what would they have learned before?
5. Why did we not improve the prompt while moving it?

**Answers**

1. The access has a state: used or not, and its record. The skill is shared by all runs and has none.
2. The call is refused, and the run fails with `skill_failed`. It protects the lease: no call can go on after its run.
3. It costs time and is not needed. What is not in the request cannot influence the answer.
4. That the model is busy, and that trying again helps. Before: only that something went wrong.
5. The measurements hold for the old text. With two changes at once, nobody knows which had an effect.
