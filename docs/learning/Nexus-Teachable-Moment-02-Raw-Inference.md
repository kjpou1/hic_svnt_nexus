# Nexus Engineering Study Track
## Teachable Moment 02 — Raw Model Inference

**Date:** 27 December 2026  
**Project:** Hic Svnt Nexus  
**Checkpoint:** Milestone 03, 03.1B — Raw model inference  
**Repository baseline:** `feature/inference` at `7af257da741c53ded19759d7da07a6658aa1c1f1` (03.1A closure)  
**Status:** Study and experiment record; no provider adapter or harness changes. Corrected on 27 December 2026 after a documentation review; the measurements are unchanged. Checkpoint 03.1B was accepted on the same day; the [specification](../specifications/milestone-03-inference.md) has its closure record.

> The model generates. The harness constructs context, coordinates execution, interprets results, and decides when a run is complete.

### Why this lesson matters

In [Teachable Moment 01](Nexus-Teachable-Moment-01-Async-Harness.md), we studied how Nexus executes independent runs with asynchronous generators, explicit conversation ownership and a defined completion boundary.

In Milestone 03, checkpoint 03.1A, we established typed provider profiles and secret management. [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md) records those decisions. Inference is still disabled in the application, and runtime activation is refused until an adapter exists.

Here we investigate the actual inference service before designing the provider contract. This complements the course sections on the bare conversation loop and the system prompt as a harness primitive. The objective is to understand why we need an adapter and what information it must preserve, not to recreate a framework or choose a final model prematurely.

### Terms used in this note

These follow the [Milestone 03 specification](../specifications/milestone-03-inference.md).

| Term | Meaning |
| --- | --- |
| Inference service | The running server that executes a model; here, the local Ollama server |
| Provider | Who offers an inference service, such as Ollama or OpenAI; an identity, not code |
| Provider contract | The vendor-neutral interface that the harness will define and depend on; not designed yet |
| Adapter | Code outside the harness that implements the provider contract for one wire protocol |
| Fake provider | A test implementation of the provider contract, without an inference service |

## 1. Environment and experimental method

All measured requests were run by Kenneth on his MacBook against the existing local Ollama server at `http://localhost:11434`. The terminal was in the Milestone 03 worktree. No credentials, paid cloud calls, Nexus runtime startup, physical-device tests, or application source modifications were involved.

Relevant installed models:

| Model tag | Reported disk size | Model ID (as listed) |
| --- | ---: | --- |
| llama3.2:1b | 1.3 GB | baf6a787fdff |
| llama3.2:latest | 2.0 GB | a80c4f17acd5 |
| qwen3:latest | 5.2 GB | 500a1f067a9f |
| qwen3:32b | 20 GB | 030ee887880f |
| gpt-oss:20b | 13 GB | 17052f91a42e |

Only two models were evaluated: `llama3.2:latest` and `qwen3:latest`. The others were installed but not used. Disk size is not a measurement of runtime memory consumption.

Inspect the local installation:

```bash
ollama list
curl -sS --noproxy '*' http://localhost:11434/api/tags | python3 -m json.tool
```

The list was supplied during our study. The tags endpoint is provided here as a reproducible inspection command, not a separately validated result in this record.

For future controlled benchmarks, also record the Ollama version, hardware details, model digest, quantization, context size, cache state, model residency, other workloads, and requested generation options. Those were not all captured for today's exploratory experiments. The MacBook results are not predictions for Raspberry Pi inference or cloud inference.

### Provenance and limits of the measurements

- **Source:** Kenneth ran the commands and supplied the output during the study session. The figures here are transcribed from it. The full raw output is not stored in the repository, so a reader can check the arithmetic but not the measurements.
- **Sample size:** four controlled Llama requests, two Qwen requests in Italian, and one run of everything else. That is enough to observe behaviour, not to estimate typical performance.
- **Derived figures**, such as rates and ratios, were recalculated from the tables during the review.
- **One later measurement** was not part of the session: the HTTPX client construction times in section 6. They are labelled there.

## 2. The raw inference contract

Ollama exposes a native `/api/generate` endpoint for prompt-based generation and a native `/api/chat` endpoint for message-based conversation. These experiments use the latter.

```text
curl / Python client
        |
        | HTTP POST /api/chat (JSON)
        v
Ollama server --> selected model --> generates tokens
        |
        | JSON response (stream=false)
        v
client interprets text, completion and measurements
```

Nexus will eventually use an asynchronous HTTP adapter behind a vendor-neutral provider contract. This experiment is a direct local request, not that adapter.

### Reproduce the experiments

The following shell helper is a convenience for replaying the recorded requests; it is equivalent to the repeated curl commands used in the original session.

```bash
raw_chat() {
  curl -sS --noproxy '*' http://localhost:11434/api/chat \
    -H 'Content-Type: application/json' \
    -d @- | python3 -m json.tool --no-ensure-ascii
}
```

`--no-ensure-ascii` only affects display. Without it, `json.tool` prints non-ASCII characters as escapes, so `più` appears as `pi\u00f9`. Both forms are the same JSON string. Responses in this note are shown with readable characters.

`--noproxy '*'` bypasses environment-configured proxies for this local experiment. Curl does not follow redirects unless requested. This is relevant to ADR 0003, but these commands are not a complete production security policy.

**To reproduce a cold start, the model must not be loaded.** Ollama keeps a model in memory for a while after use, so a replay is normally warm. Check and unload first:

```bash
ollama ps                      # lists loaded models
ollama stop llama3.2:latest    # unloads one
```

Use `qwen3:latest` for the cold Qwen request. Cached-token counts also depend on what the server processed before, so repeat the requests in the order shown. The original session did not record how each cold state came about; the load durations show that it was cold.

Start with a single user message and the model's default generation options:

```bash
raw_chat <<'JSON'
{
  "model": "llama3.2:latest",
  "messages": [
    {"role": "user", "content": "Explain why the sky is blue in one sentence."}
  ],
  "stream": false
}
JSON
```

- `model`: selects a model at the configured inference service.
- `messages`: the context for this request, in chronological order.
- `stream: false`: waits for a complete JSON response rather than delivering incremental fragments.
- `options`: optional generation controls; omitted here.

The first response, with the fields that were recorded in the session. Whether the service returned others was not noted:

```json
{
  "model": "llama3.2:latest",
  "created_at": "2026-12-27T07:06:04.194287Z",
  "message": {
    "role": "assistant",
    "content": "The sky appears blue because of a phenomenon called Rayleigh scattering, in which shorter wavelengths of light, such as blue and violet, are scattered more intensely by the tiny molecules of gases in the Earth's atmosphere than longer wavelengths like red and orange."
  },
  "done": true,
  "done_reason": "stop",
  "total_duration": 7588009875,
  "load_duration": 7115728000,
  "prompt_eval_count": 36,
  "prompt_eval_cached_count": 0,
  "prompt_eval_duration": 66253000,
  "eval_count": 50,
  "eval_duration": 398386000
}
```

The native response exposes model identity, an assistant message, generation termination information and measurements. Ollama's field names and units belong in its adapter and must not leak into the provider contract.

## 3. Experiment 1 — Reproducibility and model residency

Repeat the question with controlled sampling options:

```bash
raw_chat <<'JSON'
{
  "model": "llama3.2:latest",
  "messages": [
    {"role": "user", "content": "Explain why the sky is blue in one sentence."}
  ],
  "stream": false,
  "options": {
    "temperature": 0,
    "seed": 42,
    "num_predict": 128
  }
}
JSON
```

At zero temperature the model generally uses greedy decoding; a fixed seed further controls sampling when randomness is involved. The token limit bounds generated output. These settings are controls for reproducibility, not a guarantee of identical results across backends, hardware, software versions or concurrency conditions. Nor does deterministic output imply correctness.

All four controlled requests returned this exact text:

> The sky appears blue because of a phenomenon called Rayleigh scattering, in which shorter wavelengths of light, such as blue and violet, are scattered more than longer wavelengths by the tiny molecules of gases in the Earth's atmosphere.

### Actual measurements

Durations reported by Ollama are in nanoseconds. The table converts them to milliseconds (rounded to three decimals).

| Request | Total ms | Load ms | Prompt ms | Generation ms | Input | Cached input | Output | Reason |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Default, cold | 7588.010 | 7115.728 | 66.253 | 398.386 | 36 | 0 | 50 | stop |
| Controlled 1 | 440.274 | 6.890 | 44.292 | 383.116 | 36 | 35 | 45 | stop |
| Controlled 2 | 438.558 | 5.372 | 47.056 | 381.222 | 36 | 35 | 45 | stop |
| Controlled 3 | 417.878 | 3.367 | 34.997 | 377.800 | 36 | 35 | 45 | stop |
| Controlled 4 | 422.629 | 4.034 | 36.573 | 380.031 | 36 | 35 | 45 | stop |

- Controlled responses: 4/4 identical in text, token count and completion reason.
- Mean controlled total: 429.835 ms; range 417.878–440.274 ms.
- Aggregate controlled output generation rate: approximately 118.3 tokens/s (180 output tokens across 1.522169 seconds of generation).
- First request: about 94% of its total duration was model loading.
- First controlled request: approximately 17.2 times shorter total reported duration than the cold request.
- Controlled requests: 35/36 reported input tokens cached (97.2%).

This is observational evidence of reproducibility on the current system, not a rigorous isolated sampling or performance benchmark. The first request differed in its settings, output length, residency and cache state. Do not attribute the speedup to temperature or seed.

### Where the cold-start time went

The reported durations let us separate three costs. Each row is the difference between a cold request and the first warm one that followed for the same model:

| Difference, cold minus warm | Llama: default vs controlled 1 | Qwen in Italian (section 4) |
| --- | ---: | ---: |
| Total | 7147.736 ms | 3629.043 ms |
| Model loading | 7108.838 ms (99.5%) | 3473.029 ms (95.7%) |
| Prompt processing | 21.961 ms (0.3%) | 90.480 ms (2.5%) |
| Generation | 15.270 ms (0.2%) | 66.303 ms (1.8%) |
| Not itemized by Ollama | 1.667 ms | -0.769 ms |

- **Model loading** explains almost the whole difference.
- **Prompt caching** can only reduce prompt processing, so it saved at most about 22 ms for Llama and 90 ms for Qwen. Even that is an upper limit, because a freshly loaded model may also be slower for other reasons.
- **Generation** differed slightly. Llama also produced fewer tokens, 45 instead of 50. The Qwen pair is the cleaner comparison: same request, same options and same 61-token output.

Caching matters more when prompts are long. These prompts had at most 49 tokens.

### Distinguish three kinds of determinism

| Mechanism | Nexus relevance |
| --- | --- |
| Deterministic Python routing | Exact phrase rules and direct skills; no model required |
| Controlled model sampling | Repeatable experiments and model-based evaluations, with limitations |
| Fake provider | Deterministic software tests of code that uses the provider contract; explicitly constructed outputs, errors, delays and cancellation behaviour |

The third remains essential for routine tests; a real model should not be required for a passing unit test.

### Model residency versus context

A cold model must be loaded; a warm model is already resident. Prompt caching is a separate optimization: the inference service may reuse computation for a cached prefix. The two save different costs, as the table above shows.

Ollama's cached prefix is **not** our application's conversation history. The harness still decides which messages belong to the current conversation and must supply them. Cache hit rate may be recorded when available; not every inference service reports it.

## 4. Experiment 2 — System prompts and model quality

The system role supplies instructions that influence model behaviour. It is not a permission boundary and cannot enforce security by itself.

Add a system message to the previous request, leaving the model and controlled options unchanged:

```bash
raw_chat <<'JSON'
{
  "model": "llama3.2:latest",
  "messages": [
    {"role": "system", "content": "Respond in Italian. Use a single sentence."},
    {"role": "user", "content": "Explain why the sky is blue in one sentence."}
  ],
  "stream": false,
  "options": {"temperature": 0, "seed": 42, "num_predict": 128}
}
JSON
```

Observed Llama response:

> Il cielo appare blu a causa della diffusione della luce solare nel nostro atmosfera, che è composta principalmente di azoto e ossigeno, che assorbono le lunghezze d'onda più lunghe e lasciano passare la luce blu.

It answered in Italian, but the grammar is wrong (`nel nostro atmosfera` should be `nella nostra atmosfera`), and so is the physics. The sky is not blue because the atmosphere absorbs longer wavelengths; Rayleigh scattering preferentially scatters shorter ones. The earlier English response was correct on this point.

**Only the change of language can be credited to the system message.** The user message already asks for one sentence, and the English runs gave one without a system message. Testing the single-sentence instruction would need a user message that does not mention length.

Now compare Qwen, with thinking disabled for this conversational test:

```bash
raw_chat <<'JSON'
{
  "model": "qwen3:latest",
  "messages": [
    {"role": "system", "content": "Respond in Italian. Use a single sentence."},
    {"role": "user", "content": "Explain why the sky is blue in one sentence."}
  ],
  "stream": false,
  "think": false,
  "options": {"temperature": 0, "seed": 42, "num_predict": 128}
}
JSON
```

Observed Qwen response (identical on both runs):

> Il cielo appare blu perché la luce del Sole, composta da diverse lunghezze d'onda, viene diffusa in modo più efficace dalle particelle dell'atmosfera per le lunghezze d'onda più corte, come il blu.

Qwen gives the correct physical principle and grammatical Italian, though its phrasing is slightly cumbersome. Both models followed the system message's language instruction on this example. As above, the single sentence is not evidence of its effect.

| Request | Total ms | Load ms | Prompt ms | Generation ms | Input | Cached input | Output |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Llama Italian, warm | 635.687 | 4.182 | 101.861 | 527.290 | 45 | 15 | 64 |
| Qwen Italian, cold | 4719.311 | 3477.333 | 133.143 | 1104.987 | 41 | 0 | 61 |
| Qwen Italian, warm | 1090.268 | 4.304 | 42.663 | 1038.684 | 41 | 40 | 61 |

All three finished with `done: true`, `done_reason: stop`.

Warm Qwen took about 455 ms longer than warm Llama on this question. Generation rates were approximately 58.7 and 121.4 tokens/s respectively. Qwen's answer was better despite its lower throughput. These measurements do not establish the best model overall: different tokenizers, model templates, output lengths and cache states affect comparisons. The additional `think: false` option also makes this an illustrative model comparison, not a strictly identical-options benchmark.

We selected Qwen temporarily for subsequent learning experiments, not as the production default. Multilingual evaluation matters to Nexus because the intended assistant will also support Italian language study.

## 5. Experiment 3 — Conversation history and termination

First, ask the model a question whose answer it cannot know without context:

```bash
raw_chat <<'JSON'
{
  "model": "qwen3:latest",
  "messages": [
    {"role": "user", "content": "What is my experimental voice terminal called?"}
  ],
  "stream": false,
  "think": false,
  "options": {"temperature": 0, "seed": 42, "num_predict": 128}
}
JSON
```

The model acknowledged that it lacked information, but gave a verbose response ending mid-sentence:

> It seems like you're referring to a device or system that you've created or are using for voice-related experiments — perhaps something like a voice synthesizer, voice recorder, voice recognition system, or a custom voice interface. However, without more context, it's hard to determine the exact name of your "experimental voice terminal."
>
> If you're referring to a specific project, tool, or device you've built or are working with, could you provide more details? For example:
>
> - Is it a hardware device or a software application?
> - What is its primary function (e.g., voice synthesis, voice recognition, voice modulation)?
> - Did you

Now include a synthetic prior turn in the request. This is a deliberately supplied fixture, not history automatically retained by Ollama.

```bash
raw_chat <<'JSON'
{
  "model": "qwen3:latest",
  "messages": [
    {"role": "user", "content": "My experimental voice terminal is called donkey-01."},
    {"role": "assistant", "content": "Understood."},
    {"role": "user", "content": "What is my experimental voice terminal called?"}
  ],
  "stream": false,
  "think": false,
  "options": {"temperature": 0, "seed": 42, "num_predict": 128}
}
JSON
```

Observed response:

> Your experimental voice terminal is called **donkey-01**.

| Request | Total ms | Load ms | Prompt ms | Generation ms | Input | Cached input | Output | Reason |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Without history | 2310.631 | 4.228 | 110.003 | 2194.213 | 24 | 1 | 128 | length |
| With history | 397.982 | 5.568 | 140.790 | 243.185 | 49 | 3 | 15 | stop |

Both responses reported `done: true`. The relevant history added 25 input tokens, and the model could then answer directly and stop by itself.

**Do not read the difference in duration or length as the effect of context.** The first run was cut off at 128 tokens by `num_predict`, so 113 fewer tokens and about 83% less total duration describe this limit as much as the history. A different limit would give different figures. What the experiment shows is that relevant context made the question answerable, and that the answer was short.

### How this maps to Nexus

```text
ConversationStore / lease.history
                 |
                 v
RunContext (current request + history snapshot)
                 |
                 v
Future context construction: system message, selected committed turns,
                             current user message
                 |
                 v
Provider contract (neutral request) --> adapter --> inference service --> model
```

The existing engine already constructs a `RunContext` and supplies `history=lease.history`. A `Turn` represents a completed user/assistant exchange, including deterministic skill answers. A context builder must transform the relevant committed turns into ordered messages; the engine does not yet do this. Exact context selection and budgets belong to 03.3.

**Open decision for 03.3: unsupported turns.** The engine also commits a turn when it cannot handle a request, with the reply "Sorry, I can't help with that yet." `Turn` holds only the user and assistant text, so a context builder cannot tell such a turn from a real answer. Sent to a model, it could suggest that the assistant is unable to help.

With today's design this has little chance to occur: requests become unsupported only while inference is disabled, that setting is fixed at startup, and conversations are lost when the process ends. Persistent conversations would change that. 03.3 should decide whether these turns are sent, omitted or marked. This note does not propose a change to the conversation model.

### Termination is not success

The experiment revealed two distinct completion reasons:

- `done: true, done_reason: stop` — normal end of generation.
- `done: true, done_reason: length` — generation reached its requested token limit; the sample was visibly truncated.

**A truncated response must not be committed as a completed conversational turn.** The [Milestone 03 specification](../specifications/milestone-03-inference.md) already settles this in section 7: "Truncation, malformed streams, provider failure and cancellation must not commit an incomplete turn." Under that rule, the 128-token answer above would not become a `Turn`, although the HTTP request succeeded and Ollama reported `done: true`.

The adapter must therefore keep the two reasons distinguishable. Still to be designed are how the provider contract represents them, and what the user sees when an answer is cut off.

Compare with the existing engine's synchronous completion boundary:

```python
lease.commit(Turn(context.text, response.text))
terminal = RunCompleted(run_id, response)
```

The specification requires provider cleanup to finish before this boundary. Checking the completion reason has to come first too, because the commit depends on it. The experiment does not alter it or approve an inference implementation.

## 6. Experiment 4 — Asynchronous Python inference

Nexus already depends on `httpx`. We used the following standalone Python experiment in the worktree without creating application files:

```bash
uv run python - <<'PY'
import asyncio
import time

import httpx


async def main():
    started = time.monotonic()

    async with httpx.AsyncClient(
        timeout=30.0,
        trust_env=False,
        follow_redirects=False,
    ) as client:
        response = await client.post(
            "http://localhost:11434/api/chat",
            json={
                "model": "qwen3:latest",
                "messages": [
                    {
                        "role": "user",
                        "content": "Explain what a Python coroutine is in one sentence."
                    }
                ],
                "stream": False,
                "think": False,
                "options": {
                    "temperature": 0,
                    "seed": 42,
                    "num_predict": 128,
                },
            },
        )

        response.raise_for_status()
        result = response.json()

        print(result["message"]["content"])
        print("Done:", result["done"])
        print("Reason:", result["done_reason"])
        print(f"Client elapsed: {time.monotonic() - started:.3f}s")
        print(f"Ollama elapsed: {result['total_duration'] / 1e9:.3f}s")


asyncio.run(main())
PY
```

Actual output:

```text
A Python coroutine is a function that can suspend its execution and resume later, allowing for asynchronous programming and cooperative multitasking.
Done: True
Reason: stop
Client elapsed: 0.622s
Ollama elapsed: 0.550s
```

A precision note: calling an `async def` coroutine function creates a coroutine object; it is execution of that coroutine that may suspend and resume.

The `AsyncClient` owns the HTTP client resource and closes it on context exit. `trust_env=False` disables the environment-derived proxy and certificate settings used by HTTPX; `follow_redirects=False` prevents automatic redirects. HTTPX already leaves redirects off by default; stating it makes the policy visible. ADR 0003 requires each adapter to define and test its redirect and proxy behaviour. The 30-second HTTPX timeout applies to each network operation, such as connecting or waiting for data, so it is not a 30-second deadline for the whole run.

At the core of this experiment:

```python
response = await client.post(url, json=request)
```

The coroutine awaits asynchronous I/O. It does not need to hold a Python execution thread exclusively for the duration of Ollama's inference. The difference between the two reported timings (~72 ms) includes client construction, connection setup, network and parsing overhead, and differing measurement boundaries. It is not a measurement of network latency alone, and the session did not break it down.

### Creating the client is synchronous work

`httpx.AsyncClient(...)` is an ordinary call, not an awaited one. While it runs, nothing else on the event loop can.

*Measured separately during the documentation review, not in the original session:* with HTTPX 0.29.0 and the same client options, constructing the first client took about 22 ms in each of five fresh Python processes. Further clients in the same process took about 10 ms. No request was sent.

That suggests construction is one part of the 72 ms. The rest is unexplained, and because the measurements were made separately, one cannot simply be subtracted from the other.

This supports a rule the specification already has: the runtime constructs and owns the inference client. A long-lived client, created at startup and closed at shutdown:

- pays the construction cost once, instead of pausing every other task on each request;
- can reuse open connections;
- keeps timeout, proxy and redirect policy in one place;
- has a clear owner that closes it.

The script above creates a client per run because it is a one-shot demonstration. An adapter should not copy that.

This demonstration is deliberately minimal. It has no production response validation, cancellation policy, streaming, typed provider contract, retry policy or neutral errors.

## 7. Experiment 5 — Demonstrating cooperative concurrency

To demonstrate the effect of async I/O, we ran a simulated heartbeat concurrently with a non-streaming model request. The simulated heartbeat is not a device session. No real device was contacted.

```bash
uv run python - <<'PY'
import asyncio
import time

import httpx

started = time.monotonic()


def log(message):
    elapsed = time.monotonic() - started
    print(f"{elapsed:6.3f}s | {message}", flush=True)


async def heartbeat():
    for i in range(10):
        log(f"Heartbeat {i + 1}")
        await asyncio.sleep(0.2)


async def inference():
    async with httpx.AsyncClient(
        timeout=30.0,
        trust_env=False,
        follow_redirects=False,
    ) as client:
        log("Ollama request started")

        response = await client.post(
            "http://localhost:11434/api/chat",
            json={
                "model": "qwen3:latest",
                "messages": [
                    {
                        "role": "user",
                        "content": "Explain cooperative multitasking in three short sentences."
                    }
                ],
                "stream": False,
                "think": False,
                "options": {
                    "temperature": 0,
                    "seed": 42,
                    "num_predict": 128,
                },
            },
        )

        response.raise_for_status()
        result = response.json()

        log("Ollama request finished")
        log(result["message"]["content"])


async def main():
    await asyncio.gather(
        heartbeat(),
        inference(),
    )


asyncio.run(main())
PY
```

Actual timestamped trace:

```text
0.000s | Heartbeat 1
0.023s | Ollama request started
0.202s | Heartbeat 2
0.403s | Heartbeat 3
0.606s | Heartbeat 4
0.808s | Heartbeat 5
1.010s | Heartbeat 6
1.056s | Ollama request finished
1.057s | Cooperative multitasking is a method where each program voluntarily yields control of the CPU to the operating system. It relies on applications to take turns using the processor without forcing them to. This approach can lead to potential freezes if a program fails to release control.
1.211s | Heartbeat 7
1.412s | Heartbeat 8
1.612s | Heartbeat 9
1.813s | Heartbeat 10
```

This was one run. Five heartbeat ticks occurred during the 1.033-second interval between request-start and request-finished logs. Measured heartbeat intervals ranged from 200 to 203 ms (against a target of 200 ms).

The 23 ms before the request started contain the client construction described in section 6. No heartbeat was due then, so the trace does not show a delay, but one that was due would have waited.

```text
Elapsed     0.0     0.2     0.4     0.6     0.8     1.0     1.2     1.4    ...
Heartbeat    H       H       H       H       H       H       H       H
Inference     [---------------- awaiting HTTP --------] response received
```

The script did not print `done_reason`, so this run shows when the response arrived, not that generation ended normally.

Both coroutines were scheduled on the same asyncio event loop. They did not require a separate Python thread for each coroutine. Ollama executed the inference in another process on the same MacBook; Python could schedule the heartbeat while the request was waiting.

The model's explanation is quoted as observed output, not as a precise description of asyncio scheduling. In this experiment, coroutines yield control to the event loop at suspension points, not directly to the operating system scheduler.

### Relationship to the real harness

| Demonstration | Existing/future Nexus component |
| --- | --- |
| Simulated heartbeat coroutine | Independently supervised Wyoming device-session tasks |
| Non-streaming HTTP request | Future asynchronous adapter |
| asyncio.gather in this standalone script | Experiment-only concurrent scheduling |
| Ollama in a separate process on the same computer | An inference service that may run on another host; that arrangement was not tested |

The transport-independent engine creates no tasks today. A run executes in the task consuming its events. Do not add a `gather()` to AgentEngine because this experiment uses one. [ADR 0002](../adr/0002-harness-execution-architecture.md) documents task ownership for the engine and the HTTP route that consumes its events. Device sessions are separate: `core/supervisor.py` owns their tasks, and `devices/manager.py` starts them.

This experiment did not test multiple simultaneous model generations, physical-device connectivity, capture, cancellation during inference, slow clients, inference on a separate host or actual Raspberry Pi deployment. Those require separate validation.

### Three different mechanisms

| Mechanism | Question it answers |
| --- | --- |
| Async I/O | Can other runnable tasks progress while inference waits? |
| Model response streaming | Can visible response fragments arrive before full generation ends? |
| Harness event streaming | Can the client observe lifecycle progress and receive a terminal run result? |

All experiments used `stream: false`. Async concurrency worked without model response streaming. The next checkpoint studies the wire protocols for streaming and the meaning of terminal signals. It is not a rewrite of the current lifecycle architecture.

## 8. Observability lessons

Measurements that an inference service may report or the harness may take:

| Measurement | Source or calculation |
| --- | --- |
| Model and provider identity | configured profile, and the model named in the response |
| End-to-end run duration | harness monotonic clock |
| Client-observed inference elapsed | monotonic clock around adapter call |
| Service-reported total duration | Ollama total_duration (ns) |
| Model loading duration | load_duration (ns) |
| Input tokens | prompt_eval_count |
| Cached input tokens | prompt_eval_cached_count, when supplied |
| Prompt processing duration | prompt_eval_duration (ns) |
| Generated output tokens | eval_count |
| Generation duration | eval_duration (ns) |
| Generation throughput | output tokens / generation seconds |
| Completion reason | done_reason |
| Time to first visible text | measure locally across a streamed request; not measured here |
| API cost, where applicable | billing data reported by the provider or separately documented estimation |

For example, Qwen's warm Italian response produced 61 tokens in 1.038684 seconds, approximately 58.7 output tokens/s. The reported durations may not sum exactly to total duration and are not interchangeable with client elapsed or whole-run duration.

Not every inference service reports all fields. Missing metrics must remain unknown, not be interpreted as zero. Across models, tokenizers differ. Local inference avoids per-request API payments, but consumes hardware resources and electricity. No energy or monetary cost was measured.

Keep prompts, credentials, headers and private error bodies from the service out of routine logs. Structured measurements should be separable from diagnostic content. The exact event and metric contracts remain future design work.

## 9. Implications for the provider contract and adapter

This section separates what is already decided from what these experiments merely suggest. Neither part authorizes a contract or an implementation.

### Already required

The specification or an accepted ADR settles these. The experiments illustrate some of them, but are not their source.

| Requirement | Where |
| --- | --- |
| Deterministic routing comes first; a recognized request makes no inference call, and a router or skill failure does not fall back to a model | Specification, section 3 |
| The provider contract is vendor-neutral and lives in the harness; adapters live outside it | Specification, section 3 |
| The runtime constructs and owns adapters (the specification says "provider instances") and their client lifecycle | Specification, section 3 |
| One active run per conversation; commit, release and terminal event stay synchronous | Specification, section 4; ADR 0002 |
| Generation options are bounded, and completion is signalled explicitly | Specification, section 7 |
| Truncated, malformed, failed or cancelled generations do not commit a turn | Specification, section 7 |
| Initially at most one concurrent generation | Specification, section 7 |
| Missing usage is unknown, not zero; prompts and secrets are not logged by default | Specification, section 7 |
| Ordinary tests use a fake provider; model evaluations are separate | Specification, section 7 |
| Each adapter defines and tests its redirect and proxy behaviour, and never logs request headers | ADR 0003 |
| No automatic cloud fallback, model-based routing or agentic loop in this milestone | Specification, sections 3 and 9 |

### Suggested by these experiments

These are proposals for later design, each resting on a few observations:

- Let the explicit completion signal carry a reason that separates a normal end from a length limit.
- Keep `think`, cache metadata and native timing fields inside the Ollama adapter until 03.1C has shown which have equivalents elsewhere.
- Create the HTTP client during startup, not during a request.
- Record model loading and cached tokens with latency where the service reports them. Without them, a cold start looks like a slow model.
- Evaluate instruction following, factual quality, language and latency separately. Llama followed the language instruction while getting the physics wrong.

### Still open

- How the provider contract represents truncation, and what the user sees (03.2A and 03.4).
- Whether unsupported turns are sent to a model (03.3).
- Which options and metrics are portable between protocols (informed by 03.1C).

## 10. Knowledge check

1. Why did the first Llama request take about 7.6 seconds while subsequent ones took about 0.43 seconds?
2. Does `temperature: 0` guarantee that a model gives a correct answer?
3. Is Ollama's prompt cache the same as the Nexus conversation store?
4. Why did the question about donkey-01 become answerable with history?
5. Why was the first Qwen response to that question not a normal successful completion even though `done: true`?
6. Why could a heartbeat execute before Ollama finished a non-streaming request?
7. Do the asyncio experiment and the timing results prove that actual device connectivity is unaffected or that Ollama runs two generations concurrently?
8. Why should the provider contract not use Ollama's raw response schema?
9. Can we infer time to first visible text or end-to-end voice latency from these measurements?

### Answer key

1. Model loading: it accounts for 99.5% of the difference from the first controlled request. Cached input saved at most about 22 ms, and the shorter output about 15 ms.
2. No. Greedy generation may be reproducible and wrong. Quality requires evaluations.
3. No. The cache accelerates inference computation; the conversation store holds the application's committed turns.
4. The relevant prior user and assistant messages were included in the model's supplied context.
5. The token limit was reached (`done_reason: length`), and the output was cut off. A completed transport response does not imply a complete answer, and the specification does not allow a truncated one to be committed.
6. The HTTP await suspended the inference coroutine, allowing the event loop to run the heartbeat coroutine. Model response streaming was not needed for this.
7. No. Only simulated heartbeat concurrency with one inference was measured.
8. The engine is intentionally independent of any provider. The adapter translates the service's native requests and responses into the provider contract.
9. No. Non-streaming timing does not measure first visible text; STT, TTS, device/network delays and integrated runtime latency were not tested.

## 11. Checkpoint recap and next step

| Study item | Outcome |
| --- | --- |
| HTTP inference request/response | Observed |
| Sampling controls | 4/4 controlled Llama responses identical |
| Cold/warm latency | Observed for Llama and Qwen |
| System instructions and language | Language instruction followed by both models; Italian quality differed; sentence instruction not isolated |
| Context injection | Observed |
| Output limit and completion reason | Observed; not recorded in Experiment 5 |
| Async Python HTTP request | Observed |
| Concurrent simulated heartbeat | Observed, no physical-device claim |
| Provider contract and adapter | Not designed or implemented |
| Streaming protocols | Next checkpoint, 03.1C |
| Evaluation suite / production model selection | Not performed |

This study note records the results reported during the session; the author did not independently rerun the commands, and neither did the documentation review. The worktree/application source was not modified by the experiments, and no new test-suite, hardware or production validation is claimed. Acceptance of 03.1B covers this study, not a provider contract, an adapter or a choice of model.

Next is 03.1C, a study of streaming protocols. Its scope in the specification is to inspect native and OpenAI-compatible wire formats, terminal signals, usage and errors. The provider contract follows in 03.2A, the asynchronous Ollama adapter in 03.2B, and cancellation within the harness in 03.4. Do not assume a wire format or design the entire engine around an unexamined protocol.

### References

[docs/references.md](../references.md) records which parts of each external source were used, and when.

- [Ollama native chat API](https://docs.ollama.com/api/chat)
- [Ollama native generate API](https://docs.ollama.com/api/generate) (excerpts)
- [Ollama Modelfile reference (sampling parameters)](https://docs.ollama.com/modelfile)
- [Ollama streaming](https://docs.ollama.com/capabilities/streaming) (supplementary; background for 03.1C)
- [Ollama CLI reference](https://docs.ollama.com/cli) (`ollama ps` and `ollama stop`; checked during the final review)
- Agent Harness Engineering course, section 3, lessons 15, 17 and 18: identified from the curriculum that Kenneth supplied, without independent inspection of the full lectures
- [Teachable Moment 01](Nexus-Teachable-Moment-01-Async-Harness.md)
- [Milestone 03 specification](../specifications/milestone-03-inference.md)
- [ADR 0002 — Harness execution architecture](../adr/0002-harness-execution-architecture.md)
- [ADR 0003 — Inference configuration and secret management](../adr/0003-inference-configuration-and-secret-management.md)
