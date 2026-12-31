# Nexus Teachable Moment 11 — A prompt is built, not written

**Date:** 2026-12-30  
**Milestone:** 06 — Prompt Architecture and Model-Assisted Skills  
**Checkpoint:** begun before 06.3, with the evidence of 06.2 and EXP-020  
**Status:** Living learning document. **Order and caching, and since 06.4 ownership and identity.** The [specification](../specifications/milestone-06-prompt-architecture.md) is authoritative.

**Kind of evidence:** cache and time measurements in [EXP-019](experiments/EXP-019-Tool-Calling.md#6-what-the-definitions-add) and [EXP-020](experiments/EXP-020-Date-and-Time-in-the-Prompt.md#4-what-a-changing-minute-costs), the source code of Ollama 0.40.21, and our own code. Hypotheses are marked.

One added line, *Current local date and time: 15:42*, made each answer wait two and a half seconds longer. The same line, elsewhere in the request, cost a tenth of a second.

> **The main lesson: the order of a prompt is a decision about time as well as about meaning. What changes often belongs behind what stays the same.**

## 1. The problem

To us, a request is a structure: a system prompt, tools, a history, a question. **To the model it is one long text, read from the beginning.** The service keeps the result of that reading, and next time reuses it **up to the first token that differs.** Everything behind that point is read again, even if it is the same.

```text
request at 15:42   [identity ... 15:42][history ................][question]
request at 15:43   [identity ... 15:43][history ................][question]
                    reused ─────────┘└─ computed again, although unchanged
```

## 2. Why it matters in an agent harness

An agent sends almost the same text again and again: the same rules, the same tools, a growing history. A chat does so once for each question, and a loop with tools several times.

- In the cloud, reuse is mainly a question of **money.**
- On our own computer, it is a question of **waiting.** Reading 1000 new tokens took about 2.5 s here. For voice, that is longer than the rest of a short answer.

And it is invisible. The answers stay the same, no test fails, and Nexus only becomes slower with each turn.

## 3. The real order

We write `system`, `messages` and `tools` as separate fields in JSON. Their order there means nothing. **The service decides the order in the text.**

EXP-019 gave the first sign. With tools in the request, we changed the first characters of the system prompt each time. We expected almost nothing from the cache, and got 361 tokens. Something must stand **before** the system prompt.

The [renderer of Ollama](https://github.com/ollama/ollama/blob/v0.40.21/model/renderers/qwen35.go) for this model confirms it:

```text
<|im_start|>system
# Tools                          ← written first
You have access to the following functions:
<tools> ... </tools>
(how to write a call)

You are Nexus, ...               ← our system prompt comes after it
<|im_end|>
(history)
(question)
```

| Part | Changes | If it changes, computed again |
|---|---|---|
| **1. Definitions of tools** | When a tool is added, removed or reworded | **Everything** |
| **2. System prompt** | With settings, language, anything dynamic in it | It and the history |
| **3. History** | Grows with each turn. Shifts when old turns are left out | From the change on |
| **4. Question** | Always | Only itself |

**Consequences for a later harness with tools:**

- Offering different tools for each request looks economical, because definitions cost tokens: 354 for our two small ones. But each different set makes everything behind it new. *A small fixed set may be faster than a carefully chosen one. Not measured.*
- The order of the tools has to be the same each time. A set in Python has no fixed order, a tuple has.
- Our present selection of history drops the oldest turns when the limit is reached. From then on, **the beginning of the history changes with each turn.** *We expect that this costs the cache as well. Not measured.*

This order belongs to one model and one service. Another one may differ, and nothing in the JSON would show it.

## 4. What our sources say

| Source | Idea | Bearing on this |
|---|---|---|
| **Course,** `agent.py` | One static text, read from a file, always first | Has the right property without mentioning it |
| **Book,** chapter 4 | Static sections, a **boundary**, then dynamic ones. A section that breaks the cache needs a loud name and a reason | The order that our measurement supports. The name makes a hidden cost visible to the next author |
| **Book,** chapter 4 | Conditions before the boundary multiply the variants: 2 to the power of N | Our languages and channels are such conditions |
| **Book,** chapter 8 | A list that changed often was moved out of the definitions of the tools into a message | **The same step as ours** with the time |
| **Book,** chapter 9 | Hand on the rendered text instead of rendering again | Solves differences between copies. Nexus has none |

**We were wrong about this at first.** After EXP-018, our specification said that caching is of little importance for Nexus. This was true for its prompts of 56 to 143 tokens. It is not true with a history. *A measurement holds for the situation in which it was made.*

## 5. How Nexus handles it today

`build_request()` in [generation.py](../../src/hic_svnt_nexus/harness/generation.py) puts the prompt together:

```python
instruction = policy.language_instructions.get(context.language or "")
prompt = f"{policy.system_prompt} {instruction}" if instruction else policy.system_prompt
messages = [Message("system", prompt)]
```

- **Good:** the changing part comes last within the system prompt.
- **But it still stands before the history.** If somebody changes from Italian to English in one conversation, the sentence changes, and the history is read again. *Expected from the measurement above, and not measured itself.*
- Chat and voice begin with different words, so they share nothing.
- The answer of the service tells how many tokens came from the cache. Nexus records it already (`cached_input_tokens`), so a real conversation could show all this.

## 6. What we measured

Eleven requests in a row, each a minute later, with a history of about 1000 tokens:

| Place of the moment | From the cache | Processing the prompt |
|---|---:|---:|
| Nowhere | 1070 of 1071 | 0.00 s |
| End of the system prompt | 80 of 1111 | **2.49 s** |
| Directly before the question | 1084 of 1116 | **0.10 s** |

**Static before dynamic was not enough.** The moment *was* at the end of the system prompt, exactly as the rule asks. The boundary that matters is not within the system prompt but in the whole request.

**The faster place has a price.** The answers differed too: directly before the question, the model was more certain and less careful, and wrong for other time zones in 12 of 16 answers instead of 3. Order influences meaning as well.

## 7. Alternatives

| Where to put what changes | For | Against |
|---|---|---|
| **A. End of the system prompt** | Clear roles. More careful answers here | Each change costs the whole history |
| **B. Before the last question** | Hardly any cost | Our text stands in the message of the user, where [instructions and data](Nexus-Teachable-Moment-09-Instructions-and-Data.md) are hard to keep apart |
| **C. Coarser:** the date, not the minute | Changes once a day, so A is cheap | Does not answer *What time is it?* The router does that for common phrases |
| **D. Only when the question needs it** | No cost otherwise | Somebody has to recognize that. The prompt then varies, which A punishes too |
| **E. Leave it out** | Simplest | Nexus stays honest and helpless |

## 8. The accepted design

Implemented in 06.4, see [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md). The questions that this section asked before, and their answers:

| Question | Answer |
|---|---|
| Which parts exist, and who owns them? | **Fewer than we thought.** Identity and style are one sentence for voice, so only the sentence about abilities is shared. Texts are files in [prompts/](../../src/hic_svnt_nexus/prompts/README.md), put together by `core/prompts.py` or by a skill. The harness orders them and knows no text |
| Where does stand what depends on the run? | The sentence for the language stays before the history. A place behind it is agreed for facts that change often, and **empty** |
| How does a costly change become visible? | By the tokens from the cache in each record. *The live test of `LLMRouter` showed one: [the conversation reused nothing](../specifications/milestone-06-llm-router-design.md#13-live-verification) after a call of the router* |
| How is a version recorded? | As a name and a **fingerprint:** 12 characters computed from the fixed texts |

**Why a fingerprint and no number?** A number is a promise: whoever changes the text will raise it. A fingerprint needs no promise. The price is that it does not say which of two is newer. Git knows that.

**And only of the fixed texts.** A checksum of what a user wrote would look harmless. But whoever has a guess can compute it too, and compare. So the words of a user never go into it.

### A second prompt, built from other parts

*Diagram: [what is built at the start, and what for each request](../architecture.md#inside-llmrouter).*

The prompt of the [router](../specifications/milestone-06-llm-router-design.md#3-the-request) shows the idea more clearly than that of a conversation, because **most of it is written by nobody.** [routing_prompt.py](../../src/hic_svnt_nexus/harness/routing_prompt.py) puts it together:

```text
You route requests sent to a personal assistant. …      the application says what to do
language: In which language is …                        the application asks one question
Labels:
- datetime: Tells the current local time, …             THE SKILL describes itself
  - query: What is asked for? One of: time (…), …       THE SKILL names its arguments
- general_question: …                                   the application names what is left
```

Register a skill, and the prompt has two more lines. Nobody edits it. The same declaration also makes the schema and the check of the answer, so the three cannot contradict each other.

**At first, `LLMRouter` built the text itself.** It worked. But one class then answered two questions: *what is the model told?* and *what do we do with its answer?* To read the prompt, one had to read the code for time limits. Now there are two modules, and the prompt can be printed without a model. Moving it changed nothing: before and after, all bytes of a request were the same, and the test has the complete text.

**Three things are easily confused:**

| | Example | Question that it answers |
|---|---|---|
| **Definition** | `ROUTING` and the declarations of the skills | What do we want to tell every time? |
| **Rendered prompt** | The text above, with *Hey, what time is it?* | What do we want to tell now? |
| **Provider request** | The JSON for Ollama, with `num_ctx` and `think` from the configuration | What was really sent? |

Whoever debugs the first while the error is in the third searches for a long time. The [design](../specifications/milestone-06-prompt-design.md#15-definition-rendered-prompt-provider-request) has the table for all callers.

**What this did not solve.** The label `general_question` gives *translating* as an example. That was true, and helped the model. With a translation skill it becomes a contradiction *within one prompt*. **An example in a generic text is a hidden list of what the system cannot do,** and it ages without anybody noticing. We found it by reading the finished prompt as a whole, and not by reading the code. **Solved on 2026-12-31:** [the examples are gone](../specifications/milestone-06-llm-router-design.md#no-examples-in-the-generic-labels). [EXP-021](experiments/EXP-021-Generic-Labels-and-a-New-Skill.md) found that they had changed no decision.

## 9. Rules that follow

**Ask first whether the part is needed at all.** The best place for a fact that this request does not need is nowhere. In EXP-020, both places had a price: before the history 2.5 s, behind it 25 instead of 15 wrong answers of 112. Kenneth therefore made *selective* context a requirement to investigate. See the [design proposal](../specifications/milestone-06-prompt-design.md#5-order-of-a-request).

**Then ask: how often does it change, and what stands behind it?**

**Look at the text that the model really receives,** and not at the JSON.

**Record the tokens from the cache.** Otherwise a lost cache is only a feeling that Nexus has become slow.

## 10. Where these ideas come from

| Part | Relation |
|---|---|
| Static before dynamic | **The book** has it, and we knew it before this experiment. Whether Nexus follows it is not decided |
| Looking at the order of tools | **Independent.** It came from a number that we had not expected |
| Descriptions of the skills make prompt, schema and check | **Adapted** from chapter 6 of the book, where one schema has both jobs, and one function is the only source of all tools |
| The order: fixed parts first, skills in a stable order | **Parallel** to chapters 4 and 6. The book sorts by name and puts built-in tools first, for the cache of its service. Ours is the order of registration |
| Asking which job each sentence has | **The course,** lesson 2.4. Used to annotate the prompt, after it was written |
| Three names for the stages of a prompt | **Independent.** Required by Kenneth. Chapter 9 of the book has a similar distinction: it hands on the *rendered* prompt, because rendering again could give another text |
| Moving the moment behind the history | **Independent as an idea,** from our measurement. The book describes the same step for a list of agents |

## 11. Knowledge check

1. Why is an unchanged history computed again when only the minute in the system prompt changes?
2. A tool is added. Which parts are still reused?
3. Why did EXP-018 not show the problem?
4. The time changes each minute, and the date each day. Why is that difference important here?
5. What speaks against putting everything that changes into the last message?

<details>
<summary>Answers</summary>

1. The reading of each token depends on all tokens before it. Only a common beginning can be reused.
2. With this model none, because the definitions stand first.
3. Its prompts were short and had no history. There was nothing expensive behind the change.
4. The date leaves the beginning unchanged for a day, so the history behind it can be reused.
5. It stands where the user speaks, the model weighs it differently, and in our test it answered less carefully.

</details>
