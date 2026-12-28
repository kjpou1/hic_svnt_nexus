# Nexus Teachable Moment 07 — Observability: measuring what actually happened

**Date:** 2026-12-28  
**Milestone:** 03 — Inference & General Conversation  
**Checkpoints:** 03.2B.5A — Request records; [section 9](#9-a-second-session-five-traces-in-langsmith) and [section 10](#10-privacy-is-a-decision-not-a-side-effect) also cover 03.2B.5B and 03.2B.5C  
**Status:** Lessons from Kenneth's live sessions. Checkpoint A was accepted on 2026-12-28 after independent review and one correction, which came after this session. The [specification](../specifications/milestone-03-inference.md#66-checkpoint-032b5a--request-records) is authoritative.

**Kind of evidence:** live application verification and educational evidence. **This is not a controlled benchmark.** Sections 1 to 8 describe one session of ten requests, with different prompts and no repetitions. Section 9 describes a second one of five requests. Both ran on one computer, and the figures describe nothing else.

[Teachable Moment 06](Nexus-Teachable-Moment-06-From-Model-to-Browser.md) ended with a wish: telemetry first, so that failures can be told apart. This note reads the first log written by checkpoint 03.2B.5A with a real model.

> **The main lesson: an agent harness must distinguish between successful execution, acceptable model behaviour, successful task completion and actual resource consumption. Observability makes those distinctions visible.**

## 1. The session

Kenneth used the Nexus frontend with `qwen3.5:9b` on local Ollama. Ten requests reached the model, and nine runs completed. The table is taken from the [original log](#8-original-terminal-evidence); the rate and the start are derived.

| # | Run | Start | First text (s) | Run (s) | Load (s) | Input tokens | Cached | Output tokens | Tokens/s | Result |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | `0bf9a18b` | 04:08:57.653 | 4.337 | 5.516 | **3.834** | 72 | 0 | 61 | 47.7 | completed |
| 2 | `9361dea8` | 04:09:38.672 | 0.321 | 1.791 | 0.004 | 148 | 67 | 75 | 49.1 | completed |
| 3 | `a2a82a9a` | 04:10:29.078 | 0.380 | 1.016 | 0.003 | 244 | 143 | 34 | 49.4 | completed |
| 4 | `0dfff473` | 04:10:36.633 | 0.321 | 2.774 | 0.001 | 311 | 239 | 131 | 52.6 | completed |
| 5 | `49a46621` | 04:10:43.153 | 0.476 | 1.211 | 0.001 | 468 | 306 | 39 | 49.9 | completed |
| 6 | `8ac018bd` | 04:10:50.321 | 0.389 | 1.818 | 0.002 | 528 | 463 | 76 | 52.1 | completed |
| 7 | `b2fcde17` | 04:10:57.886 | 0.367 | 20.004 | 0.002 | 646 | 523 | **1024** | 52.0 | **failed: `answer_truncated`** |
| 8 | `48856f27` | 04:12:56.572 | 0.345 | 0.389 | 0.002 | 87 | 0 | 3 | 29.1 | completed |
| 9 | `cecc4e76` | 04:13:21.561 | 0.279 | 13.762 | 0.003 | 101 | 59 | 462 | 34.1 | completed |
| 10 | `48b7df34` | 04:13:26.298 | 0.242 | 17.952 | 0.009 | 132 | 82 | 601 | 33.8 | completed |

**Who measured what**

- **Nexus:** first text and run duration.
- **Ollama:** token counts, cached tokens and load time. All ten reports are verified in the sense of the specification: their streams ended as the protocol requires. Nobody checked whether Ollama counted correctly.
- **Derived:** *start* is the time of the run's last log line minus its duration, so it is accurate to a few milliseconds. *Tokens/s* is output tokens divided by the generation time that Ollama reported. The value of request 8 rests on three tokens and means little.

## 2. Lesson 1: a successful inference is not necessarily a successful agent run

Request 7 asked for an Italian story. The log has three relevant lines, shortened here:

```text
ERROR  Run b2fc… failed: answer_truncated
INFO   Model call of run b2fc…: result=length output_tokens=1024 service_generation_s=19.676
INFO   Run b2fc…: run_failed after 20.004s
```

| Layer | Outcome | Evidence |
|---|---|---|
| HTTP | Accepted with status 200. This arrives at the beginning and says nothing about the end | Log |
| Inference protocol | Completed: a valid last record, with usage | Log: `result=length` |
| Model output | Degenerated into repetition | Seen by Kenneth in the browser. **The log holds no text, so it cannot show this** |
| Agent run | Failed. The turn is not part of the conversation | Log: `answer_truncated` |
| Resource consumption | 1,024 output tokens and 19.7 s of generation | Log, reported by Ollama |

Nothing broke, and still the user got no usable answer. **A technically successful operation can produce an unsuccessful outcome.** A dashboard that counts HTTP errors or protocol errors would show ten successes.

The reverse deserves care too: `run_completed` means that an answer was accepted and saved. It does not mean that the answer was good. Had the repetition ended after 1,000 tokens with `stop`, this run would have completed.

## 3. Lesson 2: failed requests consume resources

| | Output tokens | Generation time |
|---|---:|---:|
| Nine completed runs | 1,482 | 39.6 s |
| **The failed run** | **1,024** | **19.7 s** |
| Share of the failed run | **41%** | **33%** |

Whoever records only successful conversations would have missed two fifths of the output. A paid provider would normally charge for it: it delivered what the protocol promised. This session had no charge for each request, but it occupied the computer.

That is why the record separates two questions. *Did the run succeed?* is answered by its `outcome`. *What did it consume?* is answered by `verified_usage`, which includes truncated answers.

The limit `max_output_tokens` did its work here. Without it, the only bound on a repetition would be the time limit.

## 4. Lesson 3: total latency alone is misleading

The first request took 5.516 s. Its parts, as Ollama reported them:

| Part | Seconds | Share of the run |
|---|---:|---:|
| **Loading the model** | **3.834** | **70%** |
| Processing the prompt | 0.364 | 7% |
| Generation | 1.280 | 23% |

Once the model was loaded, text began after 0.24 to 0.48 s in all nine later requests. From the total alone, one might conclude that the 9B model is too slow for conversation. The parts show that *starting* it is slow, which calls for another remedy, such as keeping it loaded.

The longest runs also need the parts. Requests 7, 9 and 10 took 14 to 20 s, but text began within 0.4 s. They were long answers, not slow starts.

*First text* is measured in Nexus. When the browser displayed it was not measured.

## 5. Lesson 4: correlation is worth more than isolated messages

Each run has an identifier. It connects the error, the model call and the end of request 7 across two loggers. Near the end of the session it becomes indispensable, because two runs overlap:

```text
04:13:21.561  run 9 begins
04:13:21.840  run 9: first text
04:13:26.298  │        run 10 begins             ┐
04:13:26.540  │        run 10: first text        │ both runs active
              │        │                         │ for 9.0 s
04:13:35.323  run 9 completed                    ┘
              │        │
04:13:44.250           run 10 completed
```

The beginnings and first texts are derived. The log contains only the ends, and two `httpx` lines at 04:13:21.839 and 04:13:26.541.

**Those two lines show what is missing.** They carry no run identifier. They can be assigned only because their times match the derived first texts. With more simultaneous requests that would be guesswork. Ollama does not receive the identifier either.

As Nexus grows, one identifier could connect a whole interaction:

```text
speech recognition → agent execution → inference → speech synthesis → audio delivery
```

This is the idea behind distributed tracing. **It is a goal, not a feature:** the voice pipeline does not exist, and the identifier does not leave Nexus today.

## 6. Lesson 5: observability provides evidence, not necessarily explanations

| Observed | A possible explanation | What would be needed to know |
|---|---|---|
| Kenneth saw repetitive output in request 7, and it reached the limit of 1,024 tokens | Sampling settings, the prompt, the history, or a weakness of this model in long texts | The same prompt repeated, changing one setting at a time |
| Input grew from 72 to 646 tokens over requests 1 to 7 | Earlier turns were sent along, as designed | The history counts. The record has them, but the log does not show them |
| Input fell to 87 tokens in request 8, with nothing cached | A new conversation. Turns left out of the history would look similar | The conversation and the history counts, which the log does not show either |
| Ollama reported 1,882 of 2,737 input tokens as cached, or 69% | The beginning of the prompt was reused | Whether this *saved time* needs a comparison with and without the cache |
| Request 10 got its first text after 0.242 s while request 9 was still running, and request 9 ran for another 8.8 s | Ollama worked on both at once | Ollama's log or GPU activity. Nexus did not record the times of the individual pieces |
| Requests 9 and 10 generated 34 tokens/s, and the longer answers before them about 50 | They shared the GPU. The overlap covers only part of each run, and the prompts differed | The same prompts, alone and together, several times |

The left column would survive a dispute. The middle column is where the next experiment comes from. **A log helps to ask better questions; experiments and evaluations answer them.**

[Issue #5](https://github.com/kjpou1/hic_svnt_nexus/issues/5) shows why this matters. In EXP-006, admitted requests were once generated one after another. This session shows no such waiting. That is one more observation, not an explanation, and the issue stays open.

## 7. What this session does not show

- **How fast the model is in general,** or how it compares with another model.
- **The quality of the answers.** Apart from the repetition, nothing about their content was recorded.
- **Other endings of a request.** No cancelled, refused, timed-out or unverified call occurred. Those rest on automated tests with scripted services.
- **The exact revision and settings.** The log does not name them. The session began two minutes after commit `dfe81d8` and used its log format. The local configuration, read afterwards, names `qwen3.5:9b` with `think = false`, `num_ctx = 4096` and four concurrent generations.
- **What the user experienced.** Delivery to the browser was not measured.

The session also shows a gap in the log itself: the history counts were recorded and then not written anywhere. Storing whole records is the purpose of the next checkpoint, 03.2B.5B.

## 8. Original terminal evidence

Supplied by Kenneth, complete and unchanged. It contains no text of the conversations.

```text
2026-12-28 04:08:42,843 INFO    hic_svnt_nexus.core.runtime: DeviceStateChanged(device_id='donkey-01', state=<DeviceState.CONNECTED: 'connected'>, error=None)
2026-12-28 04:09:01,988 INFO    httpx: HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-28 04:09:03,169 INFO    hic_svnt_nexus.observability.log: Model call of run 0bf9a18bc7554078bcbdb42fe836bedb: provider=ollama model=qwen3.5:9b result=stop first_text_s=4.337 elapsed_s=5.515 delivery_s=0.009 text_deltas=61 input_tokens=72 cached_input_tokens=0 output_tokens=61 service_total_s=5.479 service_load_s=3.834 service_prompt_s=0.364 service_generation_s=1.280
2026-12-28 04:09:03,169 INFO    hic_svnt_nexus.observability.log: Run 0bf9a18bc7554078bcbdb42fe836bedb: run_completed after 5.516s
2026-12-28 04:09:38,992 INFO    httpx: HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-28 04:09:40,463 INFO    hic_svnt_nexus.observability.log: Model call of run 9361dea83bd844d78a42cb83daa9406e: provider=ollama model=qwen3.5:9b result=stop first_text_s=0.321 elapsed_s=1.790 delivery_s=0.011 text_deltas=75 input_tokens=148 cached_input_tokens=67 output_tokens=75 service_total_s=1.785 service_load_s=0.004 service_prompt_s=0.251 service_generation_s=1.528
2026-12-28 04:09:40,463 INFO    hic_svnt_nexus.observability.log: Run 9361dea83bd844d78a42cb83daa9406e: run_completed after 1.791s
2026-12-28 04:10:29,458 INFO    httpx: HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-28 04:10:30,094 INFO    hic_svnt_nexus.observability.log: Model call of run a2a82a9a56144549ba7b175ba851be4b: provider=ollama model=qwen3.5:9b result=stop first_text_s=0.380 elapsed_s=1.014 delivery_s=0.007 text_deltas=34 input_tokens=244 cached_input_tokens=143 output_tokens=34 service_total_s=1.004 service_load_s=0.003 service_prompt_s=0.309 service_generation_s=0.688
2026-12-28 04:10:30,094 INFO    hic_svnt_nexus.observability.log: Run a2a82a9a56144549ba7b175ba851be4b: run_completed after 1.016s
2026-12-28 04:10:36,954 INFO    httpx: HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-28 04:10:39,407 INFO    hic_svnt_nexus.observability.log: Model call of run 0dfff473d4a247fca3c00587b72ee320: provider=ollama model=qwen3.5:9b result=stop first_text_s=0.321 elapsed_s=2.773 delivery_s=0.012 text_deltas=122 input_tokens=311 cached_input_tokens=239 output_tokens=131 service_total_s=2.767 service_load_s=0.001 service_prompt_s=0.273 service_generation_s=2.490
2026-12-28 04:10:39,407 INFO    hic_svnt_nexus.observability.log: Run 0dfff473d4a247fca3c00587b72ee320: run_completed after 2.774s
2026-12-28 04:10:43,629 INFO    httpx: HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-28 04:10:44,364 INFO    hic_svnt_nexus.observability.log: Model call of run 49a46621be0f4e1085cc2eb8bcc64807: provider=ollama model=qwen3.5:9b result=stop first_text_s=0.476 elapsed_s=1.210 delivery_s=0.005 text_deltas=39 input_tokens=468 cached_input_tokens=306 output_tokens=39 service_total_s=1.204 service_load_s=0.001 service_prompt_s=0.416 service_generation_s=0.782
2026-12-28 04:10:44,364 INFO    hic_svnt_nexus.observability.log: Run 49a46621be0f4e1085cc2eb8bcc64807: run_completed after 1.211s
2026-12-28 04:10:50,710 INFO    httpx: HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-28 04:10:52,139 INFO    hic_svnt_nexus.observability.log: Model call of run 8ac018bd3553412aa7b4081de26c6795: provider=ollama model=qwen3.5:9b result=stop first_text_s=0.389 elapsed_s=1.817 delivery_s=0.009 text_deltas=76 input_tokens=528 cached_input_tokens=463 output_tokens=76 service_total_s=1.810 service_load_s=0.002 service_prompt_s=0.345 service_generation_s=1.459
2026-12-28 04:10:52,139 INFO    hic_svnt_nexus.observability.log: Run 8ac018bd3553412aa7b4081de26c6795: run_completed after 1.818s
2026-12-28 04:10:58,253 INFO    httpx: HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-28 04:11:17,889 ERROR   hic_svnt_nexus.harness.engine: Run b2fcde1725c84fca94916ff11b4cb669 failed: answer_truncated
2026-12-28 04:11:17,890 INFO    hic_svnt_nexus.observability.log: Model call of run b2fcde1725c84fca94916ff11b4cb669: provider=ollama model=qwen3.5:9b result=length first_text_s=0.367 elapsed_s=20.002 delivery_s=0.099 text_deltas=1021 input_tokens=646 cached_input_tokens=523 output_tokens=1024 service_total_s=19.996 service_load_s=0.002 service_prompt_s=0.312 service_generation_s=19.676
2026-12-28 04:11:17,890 INFO    hic_svnt_nexus.observability.log: Run b2fcde1725c84fca94916ff11b4cb669: run_failed after 20.004s
2026-12-28 04:12:56,917 INFO    httpx: HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-28 04:12:56,961 INFO    hic_svnt_nexus.observability.log: Model call of run 48856f271dd840c28298ecc17eb51e66: provider=ollama model=qwen3.5:9b result=stop first_text_s=0.345 elapsed_s=0.387 delivery_s=0.000 text_deltas=3 input_tokens=87 cached_input_tokens=0 output_tokens=3 service_total_s=0.378 service_load_s=0.002 service_prompt_s=0.271 service_generation_s=0.103
2026-12-28 04:12:56,961 INFO    hic_svnt_nexus.observability.log: Run 48856f271dd840c28298ecc17eb51e66: run_completed after 0.389s
2026-12-28 04:13:21,839 INFO    httpx: HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-28 04:13:26,541 INFO    httpx: HTTP Request: POST http://localhost:11434/api/chat "HTTP/1.1 200 OK"
2026-12-28 04:13:35,322 INFO    hic_svnt_nexus.observability.log: Model call of run cecc4e76f0a84ac5bcf79a7b23fccbe0: provider=ollama model=qwen3.5:9b result=stop first_text_s=0.279 elapsed_s=13.760 delivery_s=0.054 text_deltas=458 input_tokens=101 cached_input_tokens=59 output_tokens=462 service_total_s=13.750 service_load_s=0.003 service_prompt_s=0.204 service_generation_s=13.540
2026-12-28 04:13:35,323 INFO    hic_svnt_nexus.observability.log: Run cecc4e76f0a84ac5bcf79a7b23fccbe0: run_completed after 13.762s
2026-12-28 04:13:44,250 INFO    hic_svnt_nexus.observability.log: Model call of run 48b7df346ebe4cac89196b0fe1e77963: provider=ollama model=qwen3.5:9b result=stop first_text_s=0.242 elapsed_s=17.951 delivery_s=0.087 text_deltas=597 input_tokens=132 cached_input_tokens=82 output_tokens=601 service_total_s=17.946 service_load_s=0.009 service_prompt_s=0.154 service_generation_s=17.764
2026-12-28 04:13:44,250 INFO    hic_svnt_nexus.observability.log: Run 48b7df346ebe4cac89196b0fe1e77963: run_completed after 17.952s
```

## 9. A second session: five traces in LangSmith

Later on the same day, Kenneth carried out the [demonstration of checkpoint 03.2B.5C](../specifications/milestone-03-inference.md#acceptance-demonstration): one request, and then four at once, with `qwen3.5:9b` on local Ollama. **It shows that the parts work together. It is not a controlled performance benchmark.**

| Request | Run | Run began | First text | Run (s) | Input tokens | Cached | Output tokens | Outcome |
|---|---|---|---|---:|---:|---:|---:|---|
| Single | `0c84be28` | 03:59:13.739 | 03:59:15.458 | 3.789 | 84 | 0 | 112 | completed |
| Parallel 1 | `6b6d9809` | 03:59:17.545 | 03:59:17.986 | 4.045 | 84 | 79 | 109 | completed |
| Parallel 2 | `a6511e25` | 03:59:17.552 | 03:59:17.735 | 4.166 | 84 | 79 | 113 | completed |
| Parallel 3 | `fe113bf9` | 03:59:17.553 | 03:59:17.819 | 3.918 | 84 | 79 | 103 | completed |
| Parallel 4 | `2dbcc1d8` | 03:59:17.555 | 03:59:17.664 | 4.137 | 84 | 79 | 113 | completed |
| **All** | | | | | **420** | **316** | **550** | |

Times are in UTC and cut to milliseconds. All five usage reports are verified.

### Who saw what

| Source | What it shows |
|---|---|
| **Local JSONL records**, read for this note | All figures in the table and all calculations below |
| **LangSmith**, in Kenneth's screenshots below | Five successful traces and no failures; five calls of `qwen3.5:9b`; for one request, routing and the model call as children, latency, tokens with cached input, and no inputs and no outputs |
| **Kenneth, in the terminal** | The five run identifiers printed by the demonstration match those in the records |
| **Automated tests with a fake service** | Empty inputs and outputs in *every* part of a trace, failures, refused requests, skills, unverified usage, and a service that does not answer. **None of these was seen live** |

The original terminal output is not kept in the repository.

![Overview in LangSmith: 5 traces succeeded, 0 failed, and 5 calls of qwen3.5:9b](images/TM07-langsmith-overview.webp)

*Five traces, none failed. The cost of $0.00 is LangSmith's display: Nexus sends no costs.*

![List of five successful traces named "request", with nothing under Input](images/TM07-langsmith-traces.webp)

*The five requests. The column for input is empty. On the left are names of metadata, among them `conversation_id`: this is what can link requests.*

![One trace: request, with route and qwen3.5:9b below it, 197 tokens, "No inputs" and "No outputs"](images/TM07-langsmith-trace-detail.webp)

*One request with its two children. Latency (4.137 s) and tokens (84 input, 79 of them cached, and 113 output) equal those of Parallel 4 in the local records.*

### Overlap, calculated from the records

Each record has one time of day, and measured offsets from it.

| Question | Result |
|---|---:|
| How long after the end of the single run did the first of the four begin? | 0.018 s |
| How close together did the four runs begin? | 9.419 ms |
| How long did the four take as a batch, from the first beginning to the last end? | 4.173 s |
| For how long were all four runs active? | **3.916 s** |
| For how long had all four begun to answer, and none had ended? | 3.484 s |

### Overlapping execution is not simultaneous computation

The table shows that **the harness** had four runs open at once: none waited for another inside Nexus, and each kept its own state. It also shows that Ollama did not finish one answer before it began the next.

It does **not** show that the GPU computed four answers at the same moment. A service can take turns between answers, or compute them as one batch, and both look the same from outside. Deciding that needs Ollama's log or measurements of the GPU. [Issue #5](https://github.com/kjpou1/hic_svnt_nexus/issues/5) stays open.

The four runs together lasted 16.27 s and were over within 4.17 s. This is no speed-up by a factor of four: nobody measured how long the same four take one after the other.

## 10. Privacy is a decision, not a side effect

LangSmith is a cloud service, and Nexus is meant to be private. Both are possible because of a decision that was made before the first trace was sent:

> **Nexus observes how a request was processed, never what was said.** Text is not recorded and then removed. It never enters a record.

That order matters. A filter that removes text must recognize it every time. A record without a place for text has nothing to forget. The notes "No inputs" and "No outputs" in the screenshot are therefore the intended result, and not a missing feature. [ADR 0006](../adr/0006-optional-export-to-langsmith.md) records the decision.

| | Conversation content | Operational metadata |
|---|---|---|
| Examples | Messages, answers, reasoning, the system prompt | Times, durations, token counts, outcomes, names of model and skill, identifiers |
| Answers the question | What was said? | When, how long, how much, and did it work? |
| In a record | **Never** | Yes |
| Sent to LangSmith | **Never** | Only if somebody enables the export |

**Metadata is not harmless.** Without a single word of text, the five traces tell when somebody used Nexus and roughly how long the answers were. Over weeks, such records show habits.

### Conversation identifiers can be linked

Each record names its conversation with a random identifier. It says nothing about a person or a topic, but it is the same in every request of that conversation. The records are therefore **pseudonymous, not anonymous**:

- **Within LangSmith:** all requests of a conversation can be put together. This is deliberate, because it makes a conversation understandable as a sequence. It also reveals how long the conversation went on, and how often somebody came back to it.
- **With local data:** the same identifier is in the local file and in the addresses of the API. Whoever has both sides can connect a trace to a conversation on this computer. The run's identifier does the same for the log.
- **Between conversations:** no identifier connects them. Times and habits still may, above all in a household with few users.

Here, five conversations had one request each, so their identifiers connect nothing. In everyday use they would.

Omitting or replacing the identifier would remove the first two links, but also the ability to follow a conversation. Nexus keeps it, leaves the export off by default, and says so openly.

## 11. What the second session teaches

1. **Observability is more than logging.** A log says that something happened. Here, evidence with a defined structure answers a question about the harness that nobody had in mind when it was recorded: did the four runs really overlap?
2. **One instrumentation can serve several destinations.** The log, the local file and LangSmith all get the same record. A second instrumentation could disagree with the first, and would have to be kept private separately. The reverse also holds: LangSmith repeats what Nexus measured, so it is no second witness.
3. **An identifier connects the views.** The same `run_id` is in the log, in the file and, as the trace's identifier, in LangSmith. In section 5, two runs had to be untangled by comparing times. Here, nothing had to be guessed. It still ends at Nexus: Ollama does not receive it.
4. **Two clocks answer two questions.** For the single request, Nexus measured 3.788 s for the model call, and Ollama reported 3.777 s. Nexus measures what its user waits for, including the connection. Ollama reports what it did, such as 1.429 s for loading the model, which Nexus cannot see. The record keeps them under `measured_by_nexus` and `reported_by_service`, because their difference is information, and their mixture would be an error.
5. **Verified tokens are not a verified answer.** "Verified" means that the stream carrying the report ended as the protocol requires. All five reports here are verified, and so was the one of request 7 in section 2, whose 1,024 tokens produced no usable answer. Nobody evaluated the five answers of this session.
6. **Useful insight does not need the conversation.** Overlap, waiting time, loading, caching and consumption all became visible without one word of text. What stays invisible is whether an answer was good. That needs an [evaluation](../roadmap/deferred-work.md#d3-evaluation-harness) with prompts made for it, not a recording of private conversations.
7. **Token counts can become cost projections.** Input, cached input and output are counted separately, as paid services usually charge them. The same records could one day estimate what this use would cost in the cloud. Other models count tokens differently, so it would be an estimate. **Nothing calculates costs today;** see the [register](../roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs).

## 12. Looking at our own records

Checkpoint 03.2B.5D adds a page to Nexus that shows these records, without LangSmith and without the internet. It needed no new measurement:

```text
AgentEngine: one record for each request
  ├── log             operational: what is happening now?
  └── checked JSON line
        ├── local file        storage: what happened?
        │     └── Activity    local view: how did it go, and what overlapped?
        └── LangSmith         external traces, only if enabled
```

| | Log | File | Activity page | LangSmith |
|---|---|---|---|---|
| Good for | Watching a running system | Keeping evidence | Finding a slow or failed request | Advanced analysis |
| Leaves this computer | No | No | No | Yes, without text |

**One instrumentation, several uses.** The page cannot disagree with the file, because it only reads it. It can also show nothing that the file does not hold, so the privacy decided in section 10 needed no second decision. When voice adds stages to a record, all four can profit from it.

![Activity page in dark colors: summary, a timeline with four overlapping requests, a table, and the details of one request](images/TM07-activity-large-dark-detail.webp)

*Invented records, made to show every outcome; this is not a measurement. More: [desktop, light](images/TM07-activity-desktop-light.webp), [desktop with details](images/TM07-activity-desktop-dark-detail.webp), [tablet](images/TM07-activity-tablet-light.webp), [phone](images/TM07-activity-phone-dark.webp), [details on a phone](images/TM07-activity-phone-light-detail.webp).*

What building it taught:

1. **A view must say what it is based on.** "Last 7 days" is what somebody asked for. How far the records reach, and whether a limit was hit, is what they got. A total without that is easily believed too much.
2. **The scale decides what can be seen.** Four requests within 4 s are one invisible dot in a day. The timeline therefore shows one group of activity at a time.
3. **Inactivity begins when the last request ends,** not when the last one started. Otherwise a single long answer would look like a pause.
4. **A time limit does not stop a thread.** If the disk hangs, giving up after 2 s is not enough: a page that asks every 5 s would collect blocked threads. So there is never more than one.
