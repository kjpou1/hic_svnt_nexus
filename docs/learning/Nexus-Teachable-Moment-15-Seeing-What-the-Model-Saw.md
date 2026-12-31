# Nexus Teachable Moment 15 — Seeing what the model saw

**Date:** 2026-12-31  
**Milestone:** 06 — Prompt Architecture and Model-Assisted Skills  
**Checkpoint:** inference observability, all three checkpoints  
**Status:** Living learning document. **Metadata of each model call is recorded and shown. Its content can be stored, and inspected in Activity, if somebody turns that on.** [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md) is authoritative.

**Kind of evidence:** our code, tests with a scripted model, and the four live requests of [the router's test](../specifications/milestone-06-llm-router-design.md#13-live-verification). Chapters 4, 5 and 6 of the book were searched for these subjects, and the matching passages read again.

[Teachable Moment 07](Nexus-Teachable-Moment-07-Observability.md) asked what happened. This one asks *why the model decided so*.

> **The main lesson: a trace shows the path of a request. It does not show what the model was told. To explain a decision, you need both, and they do not belong in the same place.**

## 1. The problem

The router asks a model, and the outcome is `uncertain`. Why? There are at least three stories:

1. The model said *uncertain*.
2. The model chose the skill but left out a detail.
3. The model gave a text that the user never said, and our code refused it.

The first may be a matter of the prompt. The second may be the user's. The third is a model that invents. **Each needs another repair, and our records showed the same word for all three.**

## 2. Two questions, two tools

| | **Execution tracing** | **Inference inspection** |
|---|---|---|
| Shows | Steps, order, durations, tokens, outcomes | Messages, schema, raw answer, decision |
| Answers | *Where did the time go? What failed?* | *Why did the model answer this?* |
| Contains | Names, numbers, codes | What somebody said |
| So it is | Always on, and may be exported | Off by default, local, and short-lived |

That is also the difference between **observability** and **diagnostics.** The first is a property of the system, there before anybody has a question. The second is a tool that somebody takes in hand, and puts away again.

**Which story it was is a matter of the first kind.** *Missing argument* is a fact about the process and says nothing about the words. So it became a code in the ordinary record: see `RouteReason` in [router.py](../../src/hic_svnt_nexus/harness/router.py). Often, that is enough, and nobody has to store a conversation to learn it.

## 3. Request, run, call

| Name | One for each | Made by |
|---|---|---|
| `turn_id` | Voice turn, also one that never became a request | Voice pipeline |
| `run_id` | Request that the harness accepted | Engine |
| `call_id` | Question to a model | [`ModelCall`](../../src/hic_svnt_nexus/harness/generation.py) |

One turn has at most one run, and one run may have several calls. A voice turn names its run, and a run contains its calls. **So nobody has to compare times to find out what belongs together,** which goes wrong as soon as two requests overlap. The [architecture](../architecture.md#what-the-records-say-about-it) shows how records and stored content are joined.

**Why does the harness make the `call_id`, and not the service?** Because a service that does not answer gives no name, and that is exactly the call that somebody will look for.

## 4. The call that never was

This was a real gap. You say the wake word again while the router waits for the model. The run is cancelled. Its record said: cancelled, no attempts, no model call.

But the model had worked, and perhaps for seconds. **The record did not say *I do not know*. It said *nothing happened*.**

The reason is in the shape of the code:

```text
router ── returns ──► decision (with the record of its call) ──► engine
router ── cancelled ─► an exception, which carries nothing
```

`ModelCall` had made its record even then, in a `finally`. It only had no way out, because **a return value exists only if something returns.** Now the engine hands in a function before, and the call reports its own end:

```python
note_model_call = recording.route_calls.append
```

If routing returns normally, this list is ignored, because the attempts have the same calls. Otherwise, each call would be counted twice.

**The general rule: whatever must be known also after a failure must not travel on the path of success.**

## 5. Where a prompt came from

A prompt is a part of the program, but it does not look like one. If someone changes a word, no type checker complains and the model decides differently. So each call records the **provenance** of its prompt: a name, and a fingerprint of the text.

| | Tells | Does not tell |
|---|---|---|
| **Name** `routing` | Who owns it | Which version |
| **Fingerprint** `fdcecbd6bf0b` | Whether two calls had the same text | What the text was, or whether it was good |

- It covers **fixed texts only.** With the words of the user in it, it would differ for each request. And whoever guesses a short sentence could confirm it by its fingerprint.
- A new skill changes the prompt of the router, and so its fingerprint. Translation did, on 2026-12-31. That is right: every measurement from before was made with another prompt.
- The **schema has a fingerprint of its own,** because it restricts what the model *can* say, while the prompt influences what it *wants* to say.

## 6. A valid form is not a right answer

Our router gives the model a JSON schema, and the service allows only answers that fit. This is **constrained output, and not native tool calling:** the model fills in one form, once. It is offered no tools, and it cannot ask for the result of one. Tool calling comes with Milestone 07.

Code checks in layers, and each has its own codes:

| Layer | Question | Codes |
|---|---|---|
| **The call** | Is there a complete answer? | `model_call_failed`, `timeout`, `empty_answer`, `answer_truncated` |
| **Form** | Is it what the schema asked for? | `invalid_json`, `wrong_fields`, `wrong_type`, `unknown_label`, `unknown_language`, `unknown_value` |
| **Meaning** | Does it fit the request? | `missing_argument`, `not_in_request` |

The first two make the route `failed`, and the last `uncertain`. A schema can prevent the second layer and never the third: *Buongiorno* is a perfect string, also if nobody said it.

**Why check the form if the service enforces it?** Because the service may be another one tomorrow, or have a defect. `wrong_fields` in the records would be the first sign of it.

## 7. What our sources say

**We had designed this before we searched the book for it.** So most likenesses are parallels, found afterwards.

| Source | There | Nexus | Relation |
|---|---|---|---|
| **Chapter 4,** *The buildFetch Wrapper* | The client makes an identifier for each request, because a request that times out gets none from the server. It is sent along, to find it in the logs of the service | `call_id`, for the same reason. **Not sent,** because Ollama has no use for it | **Parallel** |
| **Chapter 5,** *Orphaned Tool Results* | A crash or an abort would leave a tool call without a result. A made-up error result is added, because the protocol needs a pair | A call without a decision is recorded as interrupted. Nothing is made up: the record is for people and not for a protocol | **Parallel.** The same hole, another repair |
| **Chapter 5,** *Terminal States* | Ten named reasons for the end of the loop | Named reasons for a decision | **Adapted** earlier, for the [chain of routers](Nexus-Teachable-Moment-14-From-Utterance-to-Skill.md), and continued here |
| **Chapter 6,** *Validation* | One schema informs the model and checks its answer. A second check asks whether it makes sense | The same two layers, and codes that tell them apart | **Adapted** earlier; the codes are **independent** |
| **Chapter 6,** *telemetry-safe* errors | An error is reduced to the most informative *safe* text, never the raw message | Fixed codes only. We do not clean text, we never take it | **Parallel,** and ours is older: [ADR 0004](../adr/0004-inference-provider-contract.md) |
| **Course,** chapter 9 | Traces with LangSmith, including content, to improve the harness | Metadata may go there, content never | **Departed** |

**The book has no chapter about inspecting what a model was told.** The two levels, the switch and the retention are our own decisions.

## 8. How it helps

| Observation | What to look at |
|---|---|
| Many `missing_argument` | The description of that argument, or how people speak |
| Many `not_in_request` | The model rewrites what it should copy. Prompt or model |
| `uncertain` without a reason | The model doubts. The descriptions of two skills may overlap |
| Another distribution since yesterday | Compare fingerprints first |
| Slow decisions | Loading, reading the prompt and generating are separate, and so is the cache |

**None of it says whether a decision was right.** A wrong skill with perfect arguments is `selected`, without any reason. That needs examples with known answers: an evaluation, and not observation.

## 9. What was really sent

Somebody wants to see the prompt of yesterday's request. The easy way is to build it again: the code is there, and so is the question. **That shows what the program would send now, and not what it sent.** The prompt may have changed since, and so may the history. And the adapter adds settings that the harness never sees.

So the adapter hands over the bytes, at the only place where they exist:

```python
yield InferenceStarted(self._provider, self._model, http_request.content)
```

`http_request` is the object that is sent in the next step. **The test compares with the other side:** a scripted service keeps the bytes that arrived, and they have to be equal to what the API shows. A test against our own request would only prove that we copy well.

The answer is kept the same way: as it arrived, before `json.loads`. If an answer is no valid JSON, that is just the one you want to see.

| Kept | Why |
|---|---|
| Body, as bytes | What the model got |
| Visible answer, also an unfinished one | What the model said |
| Validated decision, with the `call_id` | What our code made of it |

### Secrets: two lines of defence

1. **Do not take what you do not need.** Address and headers are never handed over. That is where keys normally are.
2. **Check what you take.** A person may paste a key into a chat, and then it is in the messages. Known keys and common forms are replaced, and counted.

**The second is weaker, and it has a price:** the text is then no longer exactly what was sent. So the record says how often something was removed. And *hunter2* passes, because it looks like a word. **A filter reduces the damage. It is no permission to store.** What protects is that this is off, local and gone after a day.

A trap in the detail: in JSON, a line break is written as `\n`. So a key at the start of a line follows the *letter* n, and a pattern that waits for the beginning of a word misses it. The tests try each form of key both as text and within JSON.

**What a review found:** the second line read JSON as if it were ordinary text. But `sk\u002d0123…` and `sk-0123…` are the same string for every program that reads JSON, and only the second was recognized. The other way round, the `n` of a line break `\n` could be taken for the first letter of a key, and replacing it broke the JSON. **Look at what a text means, and not at how it is written.** Now each string is decoded first ([review](../specifications/milestone-06-code-review.md#1-credential-redaction)).

### Left out, not cut

A body may be too large for a record. A cut one looks complete to a hurried reader, who then concludes that the model never saw the last message. So it is left out as a whole, and the record has its size. **A gap that is named is better than a truth that is half.**

**Sources:** these are our own decisions, continued from [ADR 0008](../adr/0008-local-diagnostic-content.md). The book does not discuss them.

## 10. Reading one call

*Activity → a request → Model call → Inspect* shows the call in the order in which it happened:

| Part | Question that it answers |
|---|---|
| **System prompt** | What was the model told? |
| **Offered skills and their arguments** | What could it choose from, and what did our code require? |
| **Response schema** | What was it *able* to say? |
| **User message** | What was it asked? |
| **Inference parameters** | How was it asked to answer? |
| **Raw response** | What did it say? |
| **Validated decision** | What did our code make of that? |

**Compare the last two first.** If they agree, the reason is in what the model was told. If they do not, our code refused something, and the decision names why.

One line cannot be found in the prompt: whether an argument is *required*. The skill declares it, and only our code uses it. So the declarations are stored too, as they were at that moment. **A tool that showed only what the model saw could not explain why its answer was refused.**

An export is the moment when content leaves the rules of the store: no retention reaches the clipboard. So the button says what it copies, and the JSON says it about itself, for whoever finds the file next month.

## 11. Knowledge check

1. A record says `uncertain`, without a reason. Who was uncertain?
2. Why does the engine ignore the noted calls if routing returned?
3. Two calls have the same prompt fingerprint and different answers. What do you know?
4. Why may `not_in_request` go to LangSmith, but not the text that was refused?
5. The schema is enforced by the service. Which wrong answers remain?
6. Why is it not enough to build the prompt again from the code?

**Answers**

1. The model. If our code had refused its answer, there would be a code.
2. The attempts have the same records. Otherwise, each call would appear twice.
3. That the fixed texts were the same. The request, the history and the settings may differ.
4. The code tells what our program did. The text is what a person said, or what a model made of it.
5. Everything that has the right form: the wrong skill, an invented text, a missing detail given as `null`.
6. The prompt, the history or the settings may have changed since, and the adapter adds its own. It would show what we would send today.
