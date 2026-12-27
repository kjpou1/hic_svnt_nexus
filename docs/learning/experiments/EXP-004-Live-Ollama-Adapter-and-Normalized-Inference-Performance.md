# EXP-004 — Live Ollama Adapter and Normalized Inference Performance

- **Date:** 2026-12-27
- **Checkpoint:** Milestone 03, stage 03.2B.2 — native Ollama provider
- **Status:** Experiment performed; checkpoint acceptance is a separate decision
- **Operator:** Kenneth Pouncey
- **Review baseline:** `feature/inference`, commit `a55f55288cc494752fd1b0c8bd9e3a7b0a6e9188` (the reported 03.2B.2 review checkpoint). No separate Git revision or working-tree status was captured with the experiment, so the exact executed revision is not independently established.
- **Evidence:** Terminal output supplied by Kenneth, including the three inference runs and model residency checks. The experiment was not independently rerun when this record was drafted.

## 1. Research question

Can the real native Ollama adapter deliver incremental text and normalized inference information, with performance comparable to our earlier direct Ollama requests?

The question is not whether a synthetic response can be parsed. The automated test suite already covers that. This experiment crosses the actual service boundary, with a real model, HTTP connection and streamed response.

It establishes an initial performance reference for later integration and observability work. It is not a controlled benchmark designed to isolate the adapter's own execution cost.

Related studies:

- [EXP-001 — Local model comparison](EXP-001-Local-Model-Comparison.md)
- [EXP-002 — Local inference concurrency and mixed workloads](EXP-002-Local-Inference-Concurrency-and-Mixed-Workloads.md)
- [EXP-003 — Request translation and NDJSON framing](EXP-003-Request-Translation-and-NDJSON-Framing.md)
- [Teachable Moment 03 — Streaming inference](../Nexus-Teachable-Moment-03-Streaming-Inference.md)
- [Teachable Moment 05 — Ollama adapter](../Nexus-Teachable-Moment-05-Ollama-Adapter.md)
- [Milestone 03 specification](../../specifications/milestone-03-inference.md)

## 2. Component coverage

```text
Standalone experiment consumer
        |
        v
InferenceRequest                 <-- Real typed request
        |
        v
OllamaProvider.stream()          <-- Actual Nexus adapter
        |
        v
_build_payload()                 <-- Actual request translation
        |
        v
HTTPX AsyncClient                <-- Real HTTP, shared across all three runs
        |
        v
Ollama /api/chat                 <-- Real local service and qwen3.5:4b
        |
        v
HTTP streamed response           <-- Real response bytes
        |
        v
read_ndjson()                    <-- Actual parser, no synthetic transport
        |
        v
Ollama record interpretation     <-- Actual neutral event translation
        |
        v
InferenceStarted
TextDelta (50 fragments)
InferenceFinished               <-- Normalized usage and timings
        |
        v
Standalone experiment consumer  <-- Text assembly and measurement
```

| Component | Location | Evidence from this experiment |
|---|---|---|
| Profile and typed Ollama options | `src/hic_svnt_nexus/core/config.py` | Profile constructed with the configured model, context and thinking mode |
| Neutral request and events | `src/hic_svnt_nexus/harness/inference.py` | Typed request consumed; start, text and finish events received |
| Native provider and payload translation | `src/hic_svnt_nexus/inference/llm/ollama.py` | Real native chat requests succeeded |
| NDJSON framing | `src/hic_svnt_nexus/inference/protocols/ndjson.py` | Real streamed responses interpreted successfully |
| HTTP client | HTTPX, constructed by the experiment | One client and provider instance used for three successive requests |
| Inference service | Local Ollama, `http://localhost:11434` | Actual model execution and reported usage/timings |
| Text assembly, TTFT and client elapsed | Script in section 4 | Measurement and response comparison outside the provider |

The client was created by the experiment, **not by NexusRuntime**. Reusing the client and provider is established by the script; TCP connection reuse was not measured.

The following components are outside this experiment:

- 03.2B.3: admission control, adapter-owned overall deadlines and cancellation/cleanup hardening.
- 03.2B.4: automated capture and replay of provider responses.
- 03.2B.5: integrated observability.
- 03.3: conversation history and prompt construction.
- 03.4: AgentEngine integration, conversation leases and completion/commit boundary.
- The frontend, voice terminals and runtime activation.

## 3. Environment and controls

| Setting | Value |
|---|---|
| Host | Kenneth's MacBook, local inference |
| Working directory | `hic_svnt_nexus-inference` worktree |
| Provider | Ollama |
| Adapter | `ollama_native` |
| Endpoint | `http://localhost:11434` |
| Model | `qwen3.5:4b` |
| Model ID reported by `ollama ps` | `7f3251fa6878` |
| Runner | MLX |
| Processor reported by Ollama | 100% GPU |
| Model footprint reported after experiment | 4.1 GB |
| Configured and reported context | 4096 |
| Thinking | false |
| Temperature | 0 |
| Seed | 42 |
| Output limit | 128 tokens |
| HTTP client timeouts | 10 seconds default; 30 seconds read |
| Whole script deadline | 120 seconds |
| HTTPX environment trust | false |
| Redirect following | false |
| Workload | One cold request, followed by two sequential warm requests |

The whole script deadline is supplied by the experiment, not by the adapter. The HTTP read timeout is an inactivity limit, not a total generation deadline. The reported footprint is Ollama's residency figure, not a measured peak GPU allocation.

System message:

> Respond in Italian. Use a single sentence.

User message:

> Explain why the sky is blue in one sentence.

## 4. Reproduction

Run from the inference worktree. Ensure Ollama is running with the model already installed. To obtain a cold model request, unload it and verify that it is no longer listed:

```bash
ollama stop qwen3.5:4b
ollama ps
```

Run the following script with `uv run python` (for example, through a shell heredoc or a temporary Python file outside the repository). This is the experiment program supplied to Kenneth. It is not a production consumer or an automated acceptance test.

```python
import asyncio
import time
from contextlib import aclosing

import httpx

from hic_svnt_nexus.core.config import InferenceProfile
from hic_svnt_nexus.harness.inference import (
    GenerationOptions,
    InferenceFinished,
    InferenceRequest,
    InferenceStarted,
    Message,
    TextDelta,
)
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider

PROFILE = InferenceProfile.model_validate(
    {
        "provider": "ollama",
        "adapter": "ollama_native",
        "base_url": "http://localhost:11434",
        "model": "qwen3.5:4b",
        "ollama_options": {
            "think": False,
            "num_ctx": 4096,
        },
    }
)

REQUEST = InferenceRequest(
    (
        Message(
            "system",
            "Respond in Italian. Use a single sentence.",
        ),
        Message(
            "user",
            "Explain why the sky is blue in one sentence.",
        ),
    ),
    GenerationOptions(
        max_output_tokens=128,
        temperature=0,
        seed=42,
    ),
)


async def generate(provider, label):
    print("\n" + "=" * 70)
    print(label)
    print("=" * 70)

    fragments = []
    first_text = None
    finished = None
    started = time.perf_counter()

    async with aclosing(provider.stream(REQUEST)) as events:
        async for event in events:
            match event:
                case InferenceStarted():
                    print(f"Provider: {event.provider}")
                    print(f"Model: {event.model}")
                    print("\nRESPONSE:\n")

                case TextDelta():
                    if event.text and first_text is None:
                        first_text = time.perf_counter()

                    fragments.append(event.text)
                    print(event.text, end="", flush=True)

                case InferenceFinished():
                    finished = event

    elapsed = time.perf_counter() - started

    print("\n\n--- Normalized inference statistics ---")

    if first_text is not None:
        print(f"TTFT: {first_text - started:.3f}s")

    print(f"Client elapsed: {elapsed:.3f}s")
    print(f"Fragments: {len(fragments)}")

    if finished is None:
        print("ERROR: Missing terminal event")
        return

    print(f"Completion: {finished.reason}")
    print(f"Usage: {finished.usage}")
    print(f"Timings: {finished.timings}")

    if finished.usage and finished.timings:
        tokens = finished.usage.output_tokens
        duration = finished.timings.generation_seconds

        if tokens is not None and duration:
            print(f"Generation rate: {tokens / duration:.1f} tok/s")

    return "".join(fragments)


async def main():
    timeout = httpx.Timeout(10, read=30)

    async with httpx.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        timeout=timeout,
    ) as client:
        provider = OllamaProvider(client, PROFILE)

        cold = await generate(provider, "RUN 1 — Cold start")
        warm1 = await generate(provider, "RUN 2 — Warm model")
        warm2 = await generate(provider, "RUN 3 — Warm model")

        print("\n" + "=" * 70)
        print("RESPONSE COMPARISON")
        print("=" * 70)

        print(f"Cold == Warm 1: {cold == warm1}")
        print(f"Warm 1 == Warm 2: {warm1 == warm2}")


asyncio.run(asyncio.wait_for(main(), timeout=120))
```

The program counts `TextDelta` events, prints them incrementally and assembles the answer. Its equality check is illustrative; it does not assert valid completion or reject two equally missing results. All three observed runs in this experiment did explicitly finish with `stop`. The production engine's full sequence validation and commit policy remain separate work.

## 5. Recorded results

### 5.1 Terminal evidence

The following inference output is reproduced from Kenneth's terminal. Shell prompt lines are omitted.

```text
======================================================================
RUN 1 — Cold start
======================================================================
Provider: ollama
Model: qwen3.5:4b

RESPONSE:

Il cielo appare blu perché la luce solare viene diffusa dall'atmosfera terrestre, e le molecole di azoto e ossigeno disperdono preferenzialmente i lunghezze d'onda più corte, che corrispondono al colore blu.

--- Normalized inference statistics ---
TTFT: 1.347s
Client elapsed: 1.938s
Fragments: 50
Completion: stop
Usage: TokenUsage(input_tokens=37, output_tokens=50, cached_input_tokens=0)
Timings: InferenceTimings(total_seconds=1.923719209, load_seconds=1.218422792, prompt_seconds=0.089130542, generation_seconds=0.603185042)
Generation rate: 82.9 tok/s

======================================================================
RUN 2 — Warm model
======================================================================
Provider: ollama
Model: qwen3.5:4b

RESPONSE:

Il cielo appare blu perché la luce solare viene diffusa dall'atmosfera terrestre, e le molecole di azoto e ossigeno disperdono preferenzialmente i lunghezze d'onda più corte, che corrispondono al colore blu.

--- Normalized inference statistics ---
TTFT: 0.140s
Client elapsed: 0.736s
Fragments: 50
Completion: stop
Usage: TokenUsage(input_tokens=37, output_tokens=50, cached_input_tokens=33)
Timings: InferenceTimings(total_seconds=0.733655667, load_seconds=0.001122542, prompt_seconds=0.017815458, generation_seconds=0.610587958)
Generation rate: 81.9 tok/s

======================================================================
RUN 3 — Warm model
======================================================================
Provider: ollama
Model: qwen3.5:4b

RESPONSE:

Il cielo appare blu perché la luce solare viene diffusa dall'atmosfera terrestre, e le molecole di azoto e ossigeno disperdono preferenzialmente i lunghezze d'onda più corte, che corrispondono al colore blu.

--- Normalized inference statistics ---
TTFT: 0.037s
Client elapsed: 0.633s
Fragments: 50
Completion: stop
Usage: TokenUsage(input_tokens=37, output_tokens=50, cached_input_tokens=33)
Timings: InferenceTimings(total_seconds=0.630353041, load_seconds=0.001056875, prompt_seconds=0.016289917, generation_seconds=0.606343042)
Generation rate: 82.5 tok/s

======================================================================
RESPONSE COMPARISON
======================================================================
Cold == Warm 1: True
Warm 1 == Warm 2: True
```

Kenneth also supplied the following model residency observations (the same populated row appeared in five successive checks):

```text
ollama stop qwen3.5:4b
ollama ps
NAME    ID    SIZE    PROCESSOR    CONTEXT    RUNNER    UNTIL

ollama ps
NAME          ID              SIZE      PROCESSOR    CONTEXT    RUNNER    UNTIL
qwen3.5:4b    7f3251fa6878    4.1 GB    100% GPU     4096       mlx       4 minutes from now
```

The supplied transcript lists these shell checks after the experiment output. Their exact temporal relationship to the three runs is not established by that transcript. The first request's reported 1.218-second model load and zero cached input tokens are consistent with a cold load, while the subsequent measurements are consistent with a resident model.

### 5.2 Summary

All durations below are in milliseconds unless indicated otherwise.

| Measurement | Cold | Warm 1 | Warm 2 |
|---|---:|---:|---:|
| Client elapsed | 1938 | 736 | 633 |
| TTFT | 1347 | 140 | 37 |
| Provider total | 1923.719 | 733.656 | 630.353 |
| Model load | 1218.423 | 1.123 | 1.057 |
| Prompt processing | 89.131 | 17.815 | 16.290 |
| Generation | 603.185 | 610.588 | 606.343 |
| Input tokens | 37 | 37 | 37 |
| Cached input tokens | 0 | 33 | 33 |
| Output tokens | 50 | 50 | 50 |
| Text fragments | 50 | 50 | 50 |
| Generation rate (tokens/s) | 82.9 | 81.9 | 82.5 |
| Completion reason | stop | stop | stop |

## 6. Analysis

### 6.1 Cold versus warm

The two warm requests average 684.5 ms client elapsed, 88.5 ms TTFT and approximately 82.2 generated tokens/s (arithmetic mean of the per-request rates).

The cold request takes approximately 2.83 times the warm mean. Generation itself varies only from 603.185 to 610.588 ms across all three requests. Most of the cold-to-warm difference is associated with model loading: the reported load time drops from 1218.423 ms to approximately 1 ms. The warm prompt processing also benefits from a different cache state: 33 of 37 input tokens are reported cached (about 89.2%), compared with none in the cold run.

Warm TTFT varies considerably (140 ms versus 37 ms). The data does not identify the cause of this variation; scheduling, transport and service-side activity were not separately measured. With only two warm runs, the mean is descriptive, not a latency target, percentile or stable service estimate.

### 6.2 Client–provider timing difference

Subtract the provider-reported total duration from client elapsed:

| Run | Client elapsed (ms) | Provider elapsed (ms) | Difference (ms) |
|---|---:|---:|---:|
| Cold | 1938 | 1923.719 | 14.281 |
| Warm 1 | 736 | 733.656 | 2.344 |
| Warm 2 | 633 | 630.353 | 2.647 |

The warm mean difference is approximately 2.496 ms, about 0.36% of the mean warm client duration.

The client clock starts after client/provider construction and immediately before stream creation and consumption. It stops after the asynchronous iteration and context cleanup. It includes local event handling and flushed terminal printing. TTFT is measured at the receipt of the first nonempty text delta, before printing that delta.

The provider's reported total is a separate service-side measurement. Subtracting these measurements gives a useful descriptive difference, **not a direct measurement of adapter overhead**. HTTP transport, scheduling, event processing, terminal output and potentially different measurement boundaries contribute to the difference. Client elapsed is printed to millisecond precision, so the calculated differences are approximate.

The results show no obvious performance penalty from the abstraction in the observed workload. They cannot establish a universal overhead bound.

### 6.3 Comparison with previous direct requests

EXP-001 reported a controlled short Italian answer from the same model with matching generation settings, requesting a 4096-token context. Its two warm non-streaming requests took 700.265 and 688.759 ms (mean 694.512 ms, provider-reported), and the later cold request took 1433.346 ms. The earlier native streaming study also recorded 50 text fragments and 50 output tokens for the same answer.

| Metric | Earlier direct Ollama | EXP-004 through Nexus |
|---|---:|---:|
| Warm provider total, mean | 694.512 ms | 682.004 ms |
| Cold provider total | 1433.346 ms | 1923.719 ms |
| Generation throughput | approximately 82 tokens/s | approximately 82 tokens/s |
| Prompt tokens | 37 | 37 |
| Output tokens | 50 | 50 |
| Stream text fragments (observed streaming runs) | 50 | 50 |
| Reconstructed answer | Italian answer | Same Italian answer |

These are separate runs and the latency comparison includes earlier non-streaming requests. They have different load and cache states and were not performed as alternating direct-versus-adapter trials. The cold provider latency in particular is higher in EXP-004. We cannot credit a warm speedup or a cold slowdown to Nexus.

The useful conclusion is that the observed warm response times and generation rates are comparable to the prior direct-request measurements.

### 6.4 Text and provider-neutral metadata

The observed answer was exactly repeated across all three runs, including its original grammatical mistake in Italian (the text says “i lunghezze” rather than “le lunghezze”). The experiment does not establish language quality or general determinism.

Each run produced 50 fragments and reported 50 output tokens. That equality is an observation of this workload, not a contract that one fragment always corresponds to one token.

All three runs returned an explicit neutral completion reason of `stop`, usage counts and timing fields. These are service-reported measurements translated into Nexus types; the raw response bytes were not saved for independent field-by-field comparison during these specific runs.

The output and script demonstrate incremental consumption, including a first text delta before total completion, but do not record every fragment's arrival time. They therefore do not establish token arrival cadence or absence of all intermediate buffering.

## 7. Engineering lesson

The earlier experiments established the service's wire format. This one demonstrates that a consumer can use Nexus's own contract against that service without implementing Ollama-specific protocol handling.

```python
async for event in provider.stream(request):
    match event:
        case InferenceStarted():
            ...
        case TextDelta():
            ...
        case InferenceFinished():
            ...
```

This illustrative consumer is deliberately incomplete: production code must validate the full event sequence, close the stream, and enforce the completion boundary.

The architectural benefit is that a future OpenAI, OpenRouter or Anthropic adapter can implement the same contract while handling its own wire format and capabilities. Those adapters have not been implemented or verified by EXP-004.

The normalized telemetry provides a starting point for observability without coupling consumers to Ollama response fields. In this example, model loading dominates the cold latency, while generation throughput is similar across requests. That distinction matters for diagnosing responsiveness in voice applications.

## 8. Implications for subsequent checkpoints

| Checkpoint | Relevance of EXP-004 |
|---|---|
| 03.2B.2 | Successful real native Ollama path observed, supplementing deterministic protocol tests and source review |
| 03.2B.3 | Cold and warm measurements provide initial timeout context, not evidence for a specific timeout guarantee; concurrent admission, cancellation and cleanup remain to be tested |
| 03.2B.4 | Capture actual provider records through an explicitly invoked capture tool for deterministic replay; terminal event representations from this experiment are not raw wire fixtures |
| 03.2B.5 | Consider client TTFT, client elapsed, provider timings and token usage as distinct measurements; local measurement does not require external tracing |
| 03.3 / 03.4 | The neutral contract can now be studied using a real adapter; no conversation, routing or commit behavior has yet been validated through this path |

No new configuration defaults or architecture changes are approved by this experiment. In particular, three sequential successful requests provide no evidence for raising the admission limit. The earlier EXP-002 concurrency study remains the basis for the separately approved concurrency policy.

## 9. Limitations and review status

- One model, one local inference service, one prompt and three successful sequential requests.
- The cold/warm interpretation is supported by reported load and cache data, but exact command chronology and executed Git revision were not captured.
- No randomized, interleaved direct-versus-adapter benchmark.
- No raw response capture, packet trace or isolated CPU/allocation benchmark.
- No live truncation, malformed response, service-error, cancellation, timeout or concurrent adapter scenarios were exercised here.
- No runtime activation, engine commit, frontend, physical devices or cloud inference.
- No independent live rerun, source-code review or software test-suite execution was performed as part of drafting this record.
- Results do not replace the 03.2B.2 source review or authorize 03.2B.3.

## 10. Conclusion

The native Ollama adapter successfully performed three real inference requests, streamed text through the neutral contract and returned normalized usage and timing information. The observed performance is comparable to earlier raw Ollama measurements, with a small client–provider timing difference on the warm requests.

This is evidence that the actual adapter works for the observed successful path — not merely that the fake provider, request translator or parser passes isolated tests.

The next architectural work remains 03.2B.3, after independent review and formal acceptance of 03.2B.2.

## 11. Repository review

Added by Claude Code on 2026-12-27, when this document was added to the repository. The live experiment was not repeated, and no inference service was contacted. The recorded output and all measurements are unchanged.

**One change to the text.** Section 6.3 said that the two warm requests in EXP-001 had a 4096-token context. They requested it, but `ollama ps` still listed 262144 at that time, as [EXP-001](EXP-001-Local-Model-Comparison.md) explains. In EXP-004, Ollama listed 4096. The context is therefore one more difference between the runs compared there.

**Checked**

| Subject | Result |
| --- | --- |
| Calculations in sections 5.2 and 6 | Recomputed from the recorded output; correct |
| Figures quoted from EXP-001 | Agree with that document |
| Recorded answer | Identical in all three runs, and to the answers in EXP-001 and Teachable Moment 03 |
| Relative links | All targets exist |
| Script in section 4 | Runs with the corrected adapter against a local stub server, which returns synthetic records |

**Where the warm TTFT differed.** Section 6.1 leaves the cause open, and it remains unknown. The recorded timings do narrow down the place. Subtracting load, prompt and generation time from Ollama's own total leaves:

| Run | Not attributed by Ollama (ms) |
| --- | ---: |
| Cold | 12.98 |
| Warm 1 | 104.13 |
| Warm 2 | 6.66 |

The two warm runs differ by about 97 ms here, and by 103 ms in TTFT. Most of the variation was thus inside the time that Ollama reports as its own, not in Nexus or in the HTTP transport.

**Which version ran.** The executed revision was not recorded. The baseline named above, `a55f552`, was followed by the review corrections in `c935ba057970ab1d5c5c024c39a7433408c52014`. They refuse malformed input more strictly and do not change how well-formed records like these are interpreted. This follows from the source code and the automated tests. It was not tested live.

**Two kinds of evidence**

| | Automated tests | This experiment |
| --- | --- | --- |
| Input | Scripted responses, mostly synthetic | One real model and service |
| Shows | Every rule and failure that the tests cover, repeatably | That real responses satisfy the rules on the successful path |
| Does not show | That Ollama behaves as scripted | Anything about failures, truncation, thinking or cancellation |

Neither replaces the other.
