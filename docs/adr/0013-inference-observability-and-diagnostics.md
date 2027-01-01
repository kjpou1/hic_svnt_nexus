# ADR 0013: what is recorded about a model call, and what can be inspected

Status: design accepted by Kenneth Pouncey, 2026-12-31, in three checkpoints. **Checkpoints 1 and 2 are implemented and accepted on the same day. Checkpoint 3, the page and the export, is implemented and accepted on the same day.** It extends the records of [Milestone 03](../specifications/milestone-03-inference.md#66-checkpoint-032b5a--request-records) and the diagnostics of [ADR 0008](0008-local-diagnostic-content.md).

## Context

A request may now ask models twice: once to choose a skill, and once to answer or to carry out the skill. Activity showed that a router had asked a model, and little more. Five things were missing:

| Missing | Why |
|---|---|
| Which prompt it was | Stored since [ADR 0011](0011-prompts-and-model-access-for-skills.md), but not passed on by the Activity API |
| Why an answer was not accepted | In the log for `failed`, and **nowhere for `uncertain`** |
| Which skills were offered, and which schema applied | Not recorded |
| What exactly was sent and answered | Discarded when the call ended |
| A call during routing that was cancelled | **Looked as if it had never happened.** The record of a call left the router only with a decision, and a cancelled router returns none |

## Two levels

| | **Observability** | **Diagnostics** |
|---|---|---|
| Question | What happened, how long, at what price? | What did the model see, and what did it say? |
| Text of a conversation | Never | Yes |
| On | Always, if records are stored | Only if somebody turns it on |
| Where | Request records, log, LangSmith if enabled | The local store of ADR 0008, and nowhere else |
| Checkpoint | 1 | 2 and 3 |

## Decisions for observability (checkpoint 1)

### 1. `ModelCall` is the one place that records

Routing, conversation and skills all call a model through it, so nothing is recorded twice and nothing is forgotten. Each call gets a random `call_id`, a purpose (`routing`, `conversation` or `skill`), and the fingerprint of the schema that its answer had to follow. The harness makes the identifier itself, so that a call has one even if the service never answered.

### 2. A router says what it offered, and why it did not accept an answer

Each offered skill is listed with the names of its arguments, both from its declaration. The reason is one of twelve fixed codes, such as `missing_argument`. **A code holds nothing of the answer,** so it may go wherever records go. If the model itself said *uncertain*, there is no reason: that was its answer.

### 3. A cancelled call stays visible

The engine gives routers a function, `RunContext.note_model_call`, and `ModelCall` calls it at its end. If routing returns, the attempts have their calls and nothing else is kept. If it does not, the run has them as `interrupted_route_calls`.

- **It is no new form of the run record.** One field was added.
- **Limits, for Milestone 08:** the attempts of an interrupted chain are not known, so neither is which router asked. A router has to pass the function on to `ModelCall`, and one that does not would lose its cancelled calls. If Nexus itself ends abruptly, nothing is recorded, as for every run. An agentic loop will need a list of calls for each run instead of one place for each kind.
- **A skill does not get the function.** Its only call is recorded by its own access to the model.

### 4. How the language was decided

**Added on 2026-12-31,** after an English request to the Donkey got an Italian answer as configured, and Activity did not say why. Each run now records, at the moment of the decision:

| Field of `language` | Values |
|---|---|
| `request`, `request_source` | The language of the message, and who knew it: `speech_recognition`, `client` or `router` |
| `policy`, `policy_source` | `automatic`, `fixed` or `random`, and whether it was a `settings` or the `default` |
| `response`, `response_source` | The language of the answer, and what decided it: `policy`, `router`, `request` or `skill` |

- **`skill` means that the skill chose the language itself,** also if it is the one of the request. It says so with `SkillResult.chose_language`, because comparing two languages cannot tell. *Until the independent code review of 2026-12-31, a translation into the language of the request was recorded as `request` or `router`. Older records keep that.*
- **The page explains it from the record,** and never from today's settings, which may be others.
- **Nothing decides differently.** The client only says how it knows the language.
- **Without a skill** there is no policy, and the language of the answer is not known: the model chooses it.
- **Not sent to LangSmith.** Nobody has decided that.
- The run in a stored voice turn is a link to its request. If a filter hides the request, the filters are cleared.

### 5. Old records stay readable

All fields are new, so `schema_version` stays 1. The page distinguishes *not recorded then* from *none*.

**LangSmith gets the new fields too,** if its export is on: names of skills and prompts, codes, fingerprints and identifiers. It got names and fingerprints before.

## Decisions for diagnostics (checkpoints 2 and 3)

1. **A switch of its own,** `observability.inference_diagnostics`, off by default, in the example, the local configuration and on the Settings page. Turning on voice diagnostics must not start to store chats. **The reverse has to be said clearly:** this switch stores what is said to the Donkey even if voice diagnostics are off, because the model receives it.
2. **The existing `DiagnosticStore`,** with its folder, retention and size limit. *Clear* deletes both kinds, and says so.
3. **What was really sent.** Only the adapter knows it, because it adds settings of its own. So it hands over the body as submitted, and nothing is put together afterwards.
4. **What the model really answered:** the visible text, unmodified, before anything reads it. Neither the records of the stream nor hidden thinking.
5. **Secrets.** URL and headers are not handed over. **That alone proves nothing about the body,** so the texts are checked too, see below. A user may still type a password into a chat, which no check can recognize reliably.
6. **Never to LangSmith.** Content has types of its own, which no exporter gets.

## How checkpoint 2 does it

```text
adapter ── InferenceStarted(submitted = bytes of the body) ──► ModelCall ─┐
                                                                          ├─► RunInspector ─► DiagnosticStore
LLMRouter ── validated decision, with the call_id ────────────────────────┘
```

- **The bytes, not a copy.** `InferenceStarted.submitted` is the content of the HTTP request that the adapter is about to send. It is optional, so the [contract of ADR 0004](0004-inference-provider-contract.md) only grows. A provider that has none leaves it out, and then nothing is shown in its place.
- **`ModelCall` hands over each call when it ends,** also one that failed or was cancelled, with the text that had arrived. So routing, conversation and skills are alike, and the engine has no branch for any of them.
- **The engine asks once for each run** whether somebody wants to see it. A skill does not learn that. An inspector that fails is logged and changes no result.
- **One line for each call and each decision,** in the files of the voice turns. `GET /api/inference/runs/{run_id}` returns the calls, the decisions, and the voice turn with its device events if voice turns are stored too. It has the same access rules as the voice history: this computer, this page, `no-store`. The answer says `contains_conversation_text`.
- **Two switches, one store.** Each has its own end: turning one off withdraws what still waits for the disk of that kind only. *Clear history* ends both and deletes everything.
- **Too large is left out, never cut.** A record has at most 64 KiB. Beyond that, the body is left out as a whole, then the answer, and `omitted` has their sizes. A part could be taken for what was really sent.

**Known credentials are removed from the stored copy when the line is written:** every key that the configuration names, and common forms of others (`sk-…`, `Bearer …`, tokens of GitHub, AWS, Slack and LangSmith, JSON Web Tokens, private keys). Each is replaced by `[secret removed]`, and `secrets_removed` counts them. **If it is not 0, the text is not exactly what was sent,** the page says so, and that is the only change ever made to it. If it is 0, the text is stored character for character.

- **Only the copy is changed:** never what the model is sent, and never the answer that the user gets.
- **JSON is read string by string, by its meaning,** since 2026-12-31, also if it is a single string. A key can be written with escapes in many ways, and replacing across an escape could make the JSON invalid. Only a string that had a credential is written anew. *Found by the [independent code review](../specifications/milestone-06-code-review.md#1-credential-redaction).*
- **Voice turns use the same function,** also since 2026-12-31. Older ones say `null`: nobody looked.

**This is a second line of defence, and no guarantee.**

**Limits:**

- Passwords and other secrets that look like words are not recognized, nor forms of keys that are not in the list.
- **JSON that was cut off,** such as a truncated answer, and JSON within other text can only be read as text. A key with unusual escapes stays in it.
- A key directly behind a letter, a digit or a terminal colour code is taken for a part of a word, unless the configuration names it.
- **A text of a voice turn is cut to 4001 characters when it is captured, before anybody looks for keys.** If a key crosses that boundary, its beginning may stay, and `secrets_removed` does not count it. `shortened` says that the text was cut. *Accepted by Kenneth on 2026-12-31. The storage is not redesigned for it.*
- A key of digits only that stands in JSON as a number, and not as a string, is not recognized.
- A key that a person dictates or that is divided over several messages is not recognized.
- Model calls and voice turns share one size limit, so many calls push out older voice turns earlier.
- A call that ran into the time limit of the router is `cancelled` in its stored measurements, because that is all the call noticed. The decision beside it, and the request record, say `timeout`.
- The validated decision has no language if the client had already given one, because then the answer of the model is not used for it.
- What an adapter does not submit as one body cannot be shown.

## How checkpoint 3 does it

- ***Inspect* in the Request details, in the view *Diagnostics*,** for each call apart: of a router, of the answer, and of an interrupted routing. The page asks for the content only then.
- **What is shown comes from the stored body:** system prompt, messages in their order, schema, parameters under the names of the service, and the body exactly as submitted. A body with other names would still be shown as a whole. Then the raw response and the validated decision.
- **The declarations of the offered skills are stored with the decision,** as they were at that moment: description, arguments, choices, and which are required. **The model is not told the last,** so neither the prompt nor the schema could show it. An interrupted routing has no decision, and so only prompt and schema.
- **It says what it is:** constrained output, and not native tool calling.
- **Forgotten** when it is hidden, when the details close or show another request, and when another page of Nexus is opened. Not when the browser shows another tab, so that somebody can compare.
- **The export is a copy to the clipboard,** as JSON, of the request record with all its calls, decisions and the voice turn if it is stored. It begins with `contains_conversation_text: true`, and the button says so.

## Copying the listed requests

*Added on 2026-12-31, at Kenneth's request, like the copies of the listed voice turns.* Above the table of requests, for exactly those that the filters list:

| Button | Has | What was said |
|---|---|---|
| **JSONL** | The record of each request, complete as the API gives it: routing attempts, offered skills, model calls, skill, times, language | Never |
| **CSV** | The same as columns, one row for each request. Only verified token counts. Interrupted routing calls only by their `call_id`. Of several model calls for the answer only the last, with [counts and sums of all](../specifications/milestone-09-calls-in-activity.md#copies): JSONL has each, and the tools | Never |
| **JSONL with stored model calls** | Also `inspected`, in the form of the copy in the details: submitted bodies, raw answers, validated decisions, and the voice turn if it is stored | If it is stored |

- **Each line says `contains_conversation_text` for itself.** `inspected: null` means that nothing is stored about the content of that request, or not any more. Without the third button, there is no such field.
- **Nothing new is stored, and there is no new way to read it.** The records are those on the page. The content comes from `GET /api/inference/runs/{run_id}`, with its rules: this computer, this page, the retention, and nothing after *Clear history*.
- **If the history cannot be read, nothing is copied,** and the page says why. A copy with gaps would look like requests without content.
- **Limits:** the page lists at most the newest 200 requests, and the button says *the newest 200 of …* if there are more. With content, the requests are read one after the other: 200 took 4.8 s with 10 MB stored and 23 s with 50 MB, [measured with invented data](../specifications/milestone-06-code-review.md#4-copying-many-requests). [D26](../roadmap/deferred-work.md#d26-copying-many-requests-at-once) has a possible improvement. A copy does not expire, and Nexus cannot delete it.

## Alternatives

- **Text in the request records,** removed again for LangSmith: rejected in ADR 0008 already. One forgotten filter would be enough.
- **Recording in the adapter:** each adapter would do it again, and none knows the purpose or the run.
- **Recording in the router:** each router would do it again, and conversation and skills need it too.
- **A context variable for the current run:** a run may begin in one task and be closed by another. The engine passes on explicitly, as it did before.
- **A framework for tracing** such as OpenTelemetry: a new dependency for one process, whose records exist already.
