# ADR 0011: prompts have an owner, and skills a bounded access to the model

Status: written and implemented on 2026-12-30, on Kenneth Pouncey's instruction to proceed with what translation needs. Decisions 1 and 2 were approved before. **Decision 3 follows the recommendation of the [design](../specifications/milestone-06-prompt-design.md).** Kenneth accepted the checkpoint as proposed on 2026-12-31.

## Context

Two prompts stood in two packages, one of them in the harness, which is meant to be reusable. Both said the same about abilities, and no record told which prompt was used. A skill could not ask the model at all: it had no place for a prompt, and every failure would have become `skill_failed`.

Translation needs a model with a narrow prompt of its own. It must not need a change of the engine.

## Decisions

### 1. Prompts are Python modules with nothing but texts, one for each owner

[core/prompts.py](../../src/hic_svnt_nexus/core/prompts.py) has those of chat, voice and routing. A skill keeps its own beside it. **The harness has no sentence about Nexus,** and an engine with a provider has to be given a policy.

- *Alternative:* text files. They need loading and packaging, for a few short sentences.

### 2. A prompt is identified by a name and a fingerprint

The fingerprint is made of the fixed texts, and stored with each model call. Nobody can forget to raise it.

- *Alternative:* a version number by hand.

### 3. A skill asks the model through `context.model`

`SkillModel.generate(prompt)` returns a complete answer. The contract is in [harness/prompts.py](../../src/hic_svnt_nexus/harness/prompts.py).

| Rule | Reason |
|---|---|
| The skill gives instructions, data and options, and **nothing is added** | No history, clock or identity of the assistant in a translation |
| **One call for each run** | One record. A loop belongs to Milestone 07 |
| **Only in the task of the skill, and until it returns** | A later call could outlive the lease of the conversation |
| The reason of a failure is kept | *Busy* and *not available* are something else than a defect |
| Provider, address and key stay hidden | A skill must not choose them |

- *Alternatives:* the provider in the constructor of the skill would repeat all checks and lose the record. A skill that returns a request would be a second path through the engine.

### 4. The language of the result counts

If a skill names the language of its result, the record of the run and the voice use it. A translation is spoken in its target language, whatever language the question had.

### 5. What stays as it is

The order of a request, `inference.system_prompt`, and no present moment for the chat.

## Consequences

- A run can have a skill *and* a model call. The call lies within the skill, so their times must not be added.
- With `LLMRouter`, a translation needs two calls, one after the other, each recorded for itself.
- A skill shows its text at once and not word by word.

## Limitations

- **Nothing here protects against a text that gives orders.** A skill gets two separate fields for instructions and data. How it marks the data is its own task.
- If the time limit of a step ends a call, the run fails with `timeout`, and the call is recorded as `cancelled`.
- `inference.system_prompt` can still remove the sentence about abilities.

## Reconsider when

- a skill needs more than one call, or a tool;
- an answer is so long that it should appear word by word;
- somebody who does not write Python maintains the prompts.
