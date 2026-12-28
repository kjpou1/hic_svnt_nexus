# Nexus Teachable Moment 06 — From the model to the browser

**Date:** 2026-12-27  
**Milestone:** 03 — Inference & General Conversation  
**Checkpoint:** 03.4A — Minimal text integration  
**Status:** Demonstrated live by Kenneth, and accepted on 2026-12-28 after independent source-code review. The [specification](../specifications/milestone-03-inference.md#65-checkpoint-034a--minimal-text-integration) is authoritative, and [ADR 0005](../adr/0005-delivery-deadlines-and-connection-isolation.md) records the decisions.

[Teachable Moment 05](Nexus-Teachable-Moment-05-Ollama-Adapter.md) ended with a provider that nothing used. This note connects it to a conversation, and explains what became visible only then.

> **The main lesson: every wait needs a limit, and the limit belongs to the code that waits.**

## 1. The life of a run

```text
claim the conversation
  route ── a skill matches ──> execute it ───────────────┐
    └───── nothing matches ──> ask the model             │
                                 build the input         │
                                 stream text as a draft  │
                                 check the whole stream  │
                                 provider cleans up      │
                                          └──────────────┤
                             commit, release, last event ┘
```

One task does all of this. It is the task of the HTTP request, and it pulls every piece of text through the whole chain by asking for the next one.

| Moment | What is held |
|---|---|
| Routing, or a skill | The conversation |
| Model answers | The conversation, a place at the provider, a connection to Ollama |
| Provider has finished | The conversation |
| Commit and release | Nothing. The last event is delivered afterwards |

**The model is a fallback, not a safety net.** It is asked only if no skill matches. If a skill fails, the run fails: a model that guesses the time would hide the defect.

## 2. Backpressure: why a browser can stop Ollama

If the browser does not read, buffers fill. Then Uvicorn's `send()` waits, so the route does not ask the engine for more, so the engine does not ask the provider, so the provider does not read from Ollama. Nobody decided this. It follows from one task doing one thing at a time.

That is useful, because memory stays bounded. It is also dangerous, because **whoever waits keeps what they hold**. In [EXP-008](experiments/EXP-008-HTTP-Backpressure-and-Stalled-Consumers.md), one client that did not read kept the only place at the model from everyone.

Buffers made this hard to see. An answer of ordinary size fits into them completely, even if nobody reads it. A test must send far more than an ordinary answer, or it proves nothing.

## 3. Two deadlines for two directions

| | Inference deadline | Delivery deadline |
|---|---|---|
| Question | Is the *service* too slow? | Is the *client* too slow? |
| Setting | `read_timeout`, `overall_timeout` | `send_timeout` |
| Held by | The provider | The HTTP response |
| At the end | The client can be told | The client is not listening |

`overall_timeout` sounds as if it limited everything. **It does not.** The provider is suspended while the client holds an event, and code that does not run cannot look at a clock. Measured with the real engine: a deadline of 3 s, a client that did not read, and a run that ended after 10.2 s, when the *delivery* deadline expired.

The two work together. A client that read 200 KB/s kept the delivery deadline satisfied, and the inference deadline ended the endless answer after 3.0 s.

**10 s is a policy.** We tried 1 s, which cut off a client that was merely slow, and 10 s, which did not. That shows that 1 s is too short. It does not show that 10 s is best. A number in a configuration file should say which of the two it is.

## 4. Before and after the commit

A lost connection means different things at different moments:

| Delivery fails | What happened | What the conversation shows |
|---|---|---|
| Before the commit | The answer never became complete | Nothing |
| After the commit | The answer was complete and saved. Only the news was lost | The turn |

It is tempting to undo the commit in the second case. But a server can never know whether the last message arrived: it may have been read just before the connection broke. If delivery decided about truth, the truth would be unknowable. So the commit decides, and the client is told what it can know. The browser says "Result unknown" and does not send the message again.

The order matters too: first the provider cleans up, then the commit, the release and the last event follow without a pause. Between them there is no point at which a cancellation could take effect.

## 5. Isolation instead of repair

Teachable Moment 05 left a problem: if closing a connection is interrupted, HTTPX's pool counts it as busy forever. The specification asked us to notice this and replace the client.

That would have been a small machine of its own. When is a pool exhausted rather than busy? Who still uses the old client? When may it be closed?

The measurement suggested another question: why do the exchanges share a pool at all? A local connection takes a fraction of a millisecond, and an answer takes hundreds. With a pool for each exchange, a lost entry disappears together with its pool. **The simplest way to repair shared state is often not to share it.**

The client is still shared, and one owner closes it. What is not shared is the part that breaks.

One detail decided whether this is cheap. A new TLS context for each transport would have cost 10 ms instead of 0.4 ms, even for connections without TLS. We found it by measuring, not by reading.

## 6. Cancellation

A run ends early in several ways, and all lead through the same door:

| Cause | How it reaches the run |
|---|---|
| The user presses Stop, or closes the page | The server cancels the request's task |
| The client stops reading | The response is abandoned, and the request closes the generator |
| Nexus shuts down | Uvicorn cancels the remaining tasks, then the runtime closes the client |

Each level closes the generator below it, down to the connection. Nothing needs a list of things to clean up.

- **Who was cancelled?** If the engine's own task was asked to stop, the run is cancelled. If not, something inside the provider was cancelled, and that is a failure to report. The code asks the task, because the exception looks the same.
- **Order of shutdown.** The client is closed after the requests have ended. Closing it first would turn every running answer into an error.
- **What cancellation cannot do.** It takes effect only where code waits. It cannot stop code that blocks the event loop, and it says nothing about whether Ollama goes on computing.

## 7. Tokens are not deltas

A **token** is the model's unit of work. Ollama counts them, and `max_output_tokens` limits them. A **text delta** is a piece of visible text that arrived in one record. In our captures they often coincide, which makes it easy to treat them as the same thing. They are not:

- Thinking uses tokens that never appear as text. [EXP-005](experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md) recorded 198 output tokens and 2 records with text.
- A service that does not stream sends one delta for the whole answer.
- A character may need several tokens.

The log therefore has `text_deltas`, which we count, and `output_tokens`, which the service reports. A rate in tokens per second must never be calculated from deltas. If the service reports nothing, the log says `unknown`, not zero.

The history is limited in **characters**, a third unit, because the harness cannot count tokens. That is an approximation, and we say so.

## 8. What a measurement includes

`elapsed_s` is the whole model call as the engine sees it. If the client is slow, it grows although the model is fast. `delivery_s` is the part during which the consumer held an event. In the stalled run above, 10.06 of 10.23 seconds were delivery. Without the second number, the log would blame the model.

## 9. Demonstrated, and not demonstrated

| Demonstrated with the real engine, over local sockets | Evidence |
|---|---|
| Without a delivery deadline, the integrated application stalls as the prototype did | EXP-008, section 11 |
| With it, everything is released, and the next answer succeeds | Tests, EXP-008 |
| A turn survives a lost last event, and an unfinished one is never saved | Tests, EXP-008 |
| Skills and a device connection do not depend on a busy model | Tests, with a simulated device |
| 50 interrupted cleanups harm no other request | Tests, EXP-008 |

**Not** demonstrated:

- Failures, stalled clients or cancellation with a real model. Every service in this table was scripted. [Section 10](#10-the-first-live-conversations) has what was seen live.
- Other networks, proxies or a Raspberry Pi. Buffers differ between systems.
- That 10 s, 1024 tokens or 4000 characters are good values.
- That the prompt always fits into the context window. Ollama may shorten it without saying so.

## 10. The first live conversations

Kenneth talked to the local model through the Nexus frontend, and reported the results on 2026-12-28.

| Observed live | What it shows | What it does not show |
|---|---|---|
| Answers from Ollama appear in the frontend | The whole path works with a real service | Speed or reliability |
| Interactions in English, Italian and Spanish succeed | The model and the prompt allow it | Quality in each language |
| Kenneth's name and location, and the name and colour of an imaginary donkey, are retained | Committed turns reach the model, and it uses them | How far back this works |
| A correction of the donkey's name, from Giuseppe to Leonardo, is applied and the colour kept | The model relates a message to earlier turns | That it always does |
| In a long Italian story, the donkey is called Bruno | Retention is not reliable | Whether the name was missing from the request, or the model ignored it |
| Asked for a longer version, Nexus says it lacks information about Kenneth and the donkey | Facts can be lost completely | The cause; case 1 below is plausible |

The exact prompts, answers and log lines were not kept, so this is an acceptance, not a measurement. Automated tests cannot replace it: a scripted service proves that the right messages are *sent*, and only a real model shows whether they are *understood*. The reverse is also true. A pleasant conversation says nothing about a client that stops reading.

### "It forgot" has several meanings

When a model seems to forget, first ask whether it was ever told:

1. **Not sent.** The history holds whole turns, newest first, up to 4000 characters, and stops at the first that does not fit. One very long answer is enough to remove everything before it, and itself.
2. **Never saved.** A truncated, failed or stopped answer is not part of the conversation. The user's message goes with it, although the browser still shows both.
3. **Sent, but shortened.** Ollama may cut a prompt that exceeds `num_ctx`. Characters do not say how many tokens a language needs.
4. **Sent, but not used.** Small models miss things.

The two failures of the story may have different causes. A long story can push everything out of the *next* request, which fits the second failure. The wrong name appeared *in* the story, so it needs another explanation unless turns were already missing.

We confirmed the first two with the engine and a scripted provider. With "My name is Ana", an answer of 3990 characters and "What is my name?", the last request contained only the last question. With a short answer in between, it contained everything.

The rule "no gaps" causes the first case. It protects the model from a conversation with a missing middle, at the price of losing its beginning. Both choices lose something, and only real conversations show which loss is worse. **A limit that nobody can see looks like a defect of the model.**

We change no numbers yet. Telemetry comes first, so that enhanced context management can tell these cases apart; see [D2](../roadmap/deferred-work.md#d2-advanced-context-management).
