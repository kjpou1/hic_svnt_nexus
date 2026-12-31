# ADR 0012: a model chooses a skill and its arguments

Status: decisions accepted by Kenneth Pouncey, 2026-12-30. Implemented in Milestone 06, and accepted by Kenneth on the same day after a [live test](../specifications/milestone-06-llm-router-design.md#13-live-verification) with the Donkey. **Off by default.** The [first evaluation](../../evals/benchmarks/translation/README.md) of 2026-12-31 covers translations only, and is accepted with exceptions. It does not change the default. It adds a member to the chain of [ADR 0010](0010-composable-routing.md). [ADR 0011](0011-prompts-and-model-access-for-skills.md) has the prompts.

## Context

Phrases are never wrong and miss about half. In the separate `decision-routing-lab`, Qwen3.5-9B found intent and arguments in one constrained request. Kenneth chose this way as the first implementation.

The [design](../specifications/milestone-06-llm-router-design.md) has the exact rules. The code is [llm_router.py](../../src/hic_svnt_nexus/harness/llm_router.py).

## Decisions

### 1. Skills describe themselves, and the router derives everything from it

A skill declares its arguments beside its name and description. Prompt, schema and checks follow from them.

- **Why:** a new skill must not change the engine or the router. The same declaration can serve the tools of Milestone 08.
- **Only skills that declare arguments are offered.** Being registered is not enough.
- *Alternatives:* a list of complete calls works only where all of them can be written down. A library for schemas would describe more than two kinds of arguments, which nobody needs yet.

### 2. One request for intent and arguments

- *Alternative:* two requests. In the lab about equally right, and slower for this model.

### 3. Code decides what an answer is worth

A missing argument, or a text that is not in the request, makes the outcome `uncertain`. An answer without the right form is `failed`. No number for confidence is asked for or invented.

### 4. The language of the request is no argument

It has a field of its own, beside the arguments. What a client knows already is not overruled.

### 5. The inference of routing is recorded with its attempt

It is never added to the inference of the answer.

## Consequences

- Each request that no phrase catches needs one more call to the model.
- **General conversation then depends on the router.** If it fails, so does the run, with `routing_failed`.
- The provider contract has two more optional fields.
- The description of a skill is a part of a prompt. Changing it changes the behaviour of the router.

## Limitations

- The live requests of 2026-12-30 and 2026-12-31 were decided to Kenneth's satisfaction. That says nothing about how often the model is wrong.
- The prompt of the router can push the conversation out of the cache of the model.
- An invented value from a list cannot be recognized. [EXP-021](../learning/experiments/EXP-021-Generic-Labels-and-a-New-Skill.md) met this, so `TranslationSkill` takes its target as a text that is copied from the request.
- For a translation in the written chat, the language of the request is [often wrong](../specifications/milestone-06-llm-router-design.md#known-limitation-the-language-of-a-request-in-the-written-chat).
- The router does not see earlier turns.

## Reconsider when

- the evaluation shows that requests are refused which the conversation answers today;
- a skill needs a number, a list or a nested argument;
- a skill can change or delete something, because then a wrong choice is more than a wrong answer;
- another model or a decision model is chosen for routing.
