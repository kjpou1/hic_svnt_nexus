# EXP-002 — Local Inference Concurrency and Mixed Workloads

**Date:** 2026-12-27  
**Project:** Hic Svnt Nexus  
**Milestone:** 03 — Inference & General Conversation  
**Checkpoint:** 03.2B — Native Ollama adapter, architectural design  
**Status:** Observed experimental results; operational recommendation for review. Not a checkpoint implementation or acceptance record.  
**Experiment operator:** Kenneth Pouncey. Analysis and reconstruction of experiments: ChatGPT.

## 1. Why we ran this experiment

The initial milestone policy was to permit at most one inference generation at a time, refusing additional requests with a controlled `busy` error. That seemed a prudent starting point, but had not been tested against the actual MacBook inference server.

Nexus will have multiple voice terminals (Donkeys) and browser clients. An asynchronous harness can handle several runs concurrently; this does not establish that its inference service can generate several answers concurrently. We wanted to measure the service rather than design around an assumption.

Questions:

1. Does Ollama accept concurrent requests and produce text on overlapping streams, or serialize generations?
2. How does concurrency affect individual latency, time to first visible text (TTFT), and aggregate throughput?
3. Can a short voice-style answer finish during a long generation?
4. What memory footprint is observed?
5. What admission policy is appropriate for Nexus?

This extends the earlier raw inference and streaming work (Teachable Moments 02 and 03), EXP-001 (local model comparison), and the neutral inference contract (Teachable Moment 04).

## 2. Environment and experimental controls

| Item | Observed configuration |
| --- | --- |
| Host | Kenneth's MacBook, Apple Silicon (previously identified as M2); exact RAM and OS version not recorded for this experiment |
| Service | Local Ollama, `http://localhost:11434/api/chat` |
| Model | `qwen3.5:4b`, ID `7f3251fa6878` |
| Runner | MLX; `ollama ps` reported 100% GPU |
| Ollama version | Not recorded for this run; earlier model metadata stated it required at least 0.19.0 |
| Context option | `num_ctx=4096`; `ollama ps` showed 4096 |
| Thinking | `false` |
| Sampling | Temperature 0, seed 42 |
| Transport | Native HTTP streaming (NDJSON), one shared HTTPX AsyncClient with proxies and redirects disabled |
| Benchmark output limit | 256 tokens per request; 512 for the mixed long request, 64 for the mixed short request |
| Retention | Both benchmark scripts requested `keep_alive="10m"` |
| Concurrent clients | Asyncio tasks submitted together, using separate streaming HTTP requests |
| Timing | Client-side monotonic performance counter; provider token counts and durations from terminal records |

The operator ran `launchctl getenv OLLAMA_NUM_PARALLEL`, `OLLAMA_MAX_LOADED_MODELS` and `OLLAMA_MAX_QUEUE`; each produced no value. This does not establish the running server's effective settings. No explicit server configuration changes were made for these experiments.

The Ollama FAQ describes controls for per-model parallelism, loaded models and queued requests, and explains that MLX on Metal can select parallelism based on memory and cache requirements when the parallelism setting is unset/zero. This is documentary context, not proof of the particular scheduler/backend mechanism used here.

Both benchmark scripts warmed the model before measurement. EXP-002A reused request IDs in later groups, so exact repeated prompts and cache reuse are possible. EXP-002B used distinct trial/request prefixes, reducing exact full-prompt repetition but not eliminating shared-prefix caching or other cache effects. The fixed seed and temperature make the workload more repeatable, not guaranteed deterministic across hardware, settings or server versions.

### Timing definitions

- **TTFT:** from local invocation start to first nonempty visible text fragment. This includes request delivery, server admission, prompt processing and any model loading.
- **Elapsed:** local invocation start to consumption and closure of the response.
- **Visible-text interval:** first to last received visible fragment, relative to the beginning of the concurrent group. Overlap demonstrates that several requests made text-generation progress before earlier streams completed; it does not reveal the exact GPU batching schedule or continuous token interleaving.
- **Provider generation rate:** `eval_count / (eval_duration / 1e9)`.
- **Aggregate throughput:** sum of provider-reported output tokens divided by the group's measured wall time; includes overheads, not just model generation.
- **Load:** provider `load_duration`, converted from nanoseconds to seconds.

Rates and times below retain the precision printed by the operator's scripts unless noted. `length` is intentional in the stress workload; it is a valid native termination, not a fully answered conversational request. Nexus must still reject truncated turns at its future application completion boundary.

## 3. EXP-002A — Baseline, two and four concurrent requests

The workload asked for a numbered list of 100 distinct interesting facts about the natural world, one short sentence each, prefixed with the request ID. Each request had a 256-token limit. Sequence: warm-up (8-token cap), 1, 2, 4, 1.

Warm-up: TTFT 1.435 s, elapsed 1.527 s, 8 output tokens.

### Group results

| Group | Requests completed | Wall time (s) | Output tokens | Aggregate tok/s |
| --- | ---: | ---: | ---: | ---: |
| Single initial | 1/1 | 3.296 | 256 | 77.7 |
| Two concurrent | 2/2 | 5.928 | 512 | 86.4 |
| Four concurrent | 4/4 | 8.693 | 1024 | 117.8 |
| Single final | 1/1 | 3.782 | 256 | 67.7 |

### Individual results

Every measured request reported 256 tokens and `done_reason=length`. All times in seconds; the final three columns use the local group clock.

| Group | ID | TTFT | Elapsed | Load | Provider tok/s | First visible | Last visible |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Single initial | R1 | 0.289 | 3.295 | 0.001 | 84.8 | 0.289 | 3.274 |
| Two | R1 | 0.046 | 5.884 | 0.001 | 43.8 | 0.046 | 5.884 |
| Two | R2 | 0.299 | 5.926 | 0.037 | 44.4 | 0.300 | 5.926 |
| Four | R1 | 0.025 | 8.586 | 0.001 | 29.9 | 0.025 | 8.585 |
| Four | R2 | 0.090 | 8.650 | 0.019 | 29.8 | 0.091 | 8.650 |
| Four | R3 | 0.252 | 8.675 | 0.029 | 30.3 | 0.253 | 8.675 |
| Four | R4 | 0.411 | 8.691 | 0.080 | 30.7 | 0.413 | 8.691 |
| Single final | R1 | 0.026 | 3.781 | 0.004 | 67.9 | 0.026 | 3.780 |

All concurrent requests were submitted within 0.002 s of the group start. Two and four requests produced overlapping visible-text intervals. The aggregate rate increased, while the per-request generation rate fell.

The mean single-request wall time was 3.539 s. At that rate, four sequential 256-token requests would take an estimated 14.156 s, compared with the measured concurrent wall time of 8.693 s (38.6% lower). The sequential figure is an estimate, not a directly measured four-request sequential test.

## 4. EXP-002B — Four and eight concurrent requests

Sequence: warm-up, 1, 4, 8, 1. The warm-up asked to count from one to twenty and was limited to 8 tokens. The measured workload was the same long-list prompt as in EXP-002A, prefixed with distinct trial and request IDs. Warm-up TTFT 0.198 s, elapsed 0.288 s, 8 tokens.

### Group results

| Group | Requests completed | Wall time (s) | Tokens | Aggregate tok/s |
| --- | ---: | ---: | ---: | ---: |
| Single initial | 1/1 | 3.116 | 256 | 82.2 |
| Four concurrent | 4/4 | 8.523 | 1024 | 120.2 |
| Eight concurrent | 8/8 | 10.668 | 2048 | 192.0 |
| Single final | 1/1 | 3.857 | 256 | 66.4 |

### Individual results

Every measured request reported 256 output tokens and `length`. Times in seconds.

| Group | ID | TTFT | Elapsed | Load | Provider tok/s | First visible | Last visible |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Single initial | R1 | 0.094 | 3.116 | 0.001 | 84.4 | 0.094 | 3.115 |
| Four | R1 | 0.113 | 8.449 | 0.002 | 30.7 | 0.113 | 8.449 |
| Four | R2 | 0.232 | 8.479 | 0.053 | 31.0 | 0.233 | 8.479 |
| Four | R3 | 0.358 | 8.504 | 0.099 | 31.3 | 0.360 | 8.505 |
| Four | R4 | 0.482 | 8.520 | 0.151 | 31.7 | 0.484 | 8.522 |
| Eight | R1 | 0.143 | 9.895 | 0.005 | 26.2 | 0.143 | 9.894 |
| Eight | R2 | 0.273 | 10.091 | 0.004 | 26.0 | 0.274 | 10.090 |
| Eight | R3 | 0.862 | 10.632 | 0.130 | 26.1 | 0.863 | 10.633 |
| Eight | R4 | 0.715 | 10.606 | 0.105 | 25.7 | 0.716 | 10.607 |
| Eight | R5 | 0.422 | 10.315 | 0.003 | 25.8 | 0.423 | 10.316 |
| Eight | R6 | 0.986 | 10.653 | 0.182 | 26.4 | 0.989 | 10.654 |
| Eight | R7 | 1.146 | 10.666 | 0.233 | 26.7 | 1.148 | 10.667 |
| Eight | R8 | 0.551 | 10.569 | 0.055 | 25.5 | 0.554 | 10.571 |
| Single final | R1 | 0.101 | 3.857 | 0.006 | 68.0 | 0.101 | 3.855 |

All eight invocations were submitted within 0.003 s. First visible-text arrival order: R1, R2, R5, R8, R4, R3, R6, R7. Finish order was the same in this trial: R1 (9.895 s), R2 (10.092 s), R5 (10.317 s), R8 (10.571 s), R4 (10.607 s), R3 (10.633 s), R6 (10.655 s), R7 (10.668 s).

**All eight streams had begun delivering text by 1.148 s, well before the first finished at 9.895 s.** The system is not serializing entire generations. Arrival order also differed from submission order; no FIFO guarantee can be inferred.

### Derived measurements

| Comparison | Result |
| --- | ---: |
| Mean latest single-request wall time | 3.4865 s |
| Baseline aggregate rate (512 tokens / 6.973 s) | 73.43 tok/s |
| Mean provider generation rate, single baseline | 76.2 tok/s |
| Mean provider generation rate, four concurrent | 31.18 tok/s |
| Mean provider generation rate, eight concurrent | 26.05 tok/s |
| Eight vs four, aggregate throughput gain (192.0 / 120.2 − 1) | 59.7% |
| Eight vs four, wall-time increase (10.668 / 8.523 − 1) | 25.2% |
| Eight vs mean single baseline, aggregate throughput ratio | 2.62× |
| Estimated eight sequential wall time (8 × 3.4865) | 27.892 s |
| Measured eight concurrent wall time | 10.668 s |
| Estimated wall time saved vs sequential | 17.224 s (61.8%) |

Four-request throughput was also consistent across the two experiments (117.8 vs 120.2 tok/s), though one sample per concurrency per trial is not enough to establish a distribution of performance.

There is a clear trade-off: higher aggregate throughput but lower individual token rate and greater completion latency. The final single-request baseline was slower than the initial one in both runs. The cause was not isolated (possible thermal, caching or other runtime effects); the two baselines bracket the measured range, not a controlled estimate of steady-state variance.

## 5. EXP-002C — Short request while a long generation is active

This experiment is closer to our voice-assistant workload than eight equally long responses.

The short prompt was: `Explain why the sky is blue in one short sentence.` It was issued alone first, with a 64-token cap.

The long invocation used the natural-world facts prompt with a 512-token cap. After its first visible text arrived, the script waited one second and submitted the same short prompt, also with a 64-token cap.

### Short baseline

| Metric | Value |
| --- | ---: |
| TTFT | 0.109 s |
| Elapsed | 0.668 s |
| Output | 39 tokens |
| Provider generation rate | 68.0 tok/s |
| Load | 0.001 s |
| Completion | stop |
| Visible-text interval | 0.109–0.640 s |

### Mixed workload timeline

| Time (s) | Event |
| ---: | --- |
| 0.000 | LONG requested |
| 0.157 | LONG first visible text |
| 1.162 | SHORT requested |
| 1.269 | SHORT first visible text |
| 2.296 | SHORT completed, 39 tokens, stop |
| 8.267 | LONG completed, 512 tokens, length |

| Metric | LONG | SHORT |
| --- | ---: | ---: |
| TTFT (s) | 0.157 | 0.108 |
| Elapsed (s) | 8.267 | 1.134 |
| Output tokens | 512 | 39 |
| Provider rate (tok/s) | 63.0 | 37.2 |
| Load (s) | 0.001 | 0.012 |
| First visible (group s) | 0.157 | 1.269 |
| Last visible (group s) | 8.266 | 2.270 |
| Reason | length | stop |

Both short requests produced the same visible answer:

> The sky appears blue because molecules in the atmosphere scatter shorter wavelengths of sunlight (blue and violet) more effectively than longer wavelengths (red and yellow) due to a phenomenon known as Rayleigh scattering.

The short request finished 5.971 s before the long request. Its elapsed time increased by 0.466 s (1.70× baseline), but first-visible-text latency was almost identical in this sample (0.109 vs 0.108 s). Because the short prompt was repeated, caching may have influenced this result; one observed trial does not establish a general latency guarantee.

The important result is responsiveness under contention: the second client did not have to wait for the first generation to finish. This does not establish fairness, preemption, or priority scheduling guarantees.

## 6. Observed memory behavior

The operator sampled `ollama ps` while the concurrency experiment was running. The reported model size changed in this observed order:

| Reported size | Number of consecutive samples | Processor | Context | Runner |
| ---: | ---: | --- | ---: | --- |
| 6.0 GB | 3 | 100% GPU | 4096 | mlx |
| 7.4 GB | 4 | 100% GPU | 4096 | mlx |
| 6.6 GB | 2 | 100% GPU | 4096 | mlx |

In EXP-001, the earlier single-model observation was 4.1 GB. The highest reported size in this later workload was 7.4 GB. The samples were not synchronized to group start/finish times. They cannot establish an exact memory cost per stream, the peak system memory, the amount of shared memory available, or attribution of any single sample to eight requests. No Activity Monitor memory-pressure, swap, thermal or power measurements were supplied. They do show that the model remained reported as 100% GPU with a context setting of 4096 throughout these observations.

## 7. Engineering consequences for Nexus

The earlier proposal to hard-limit every provider to one concurrent generation is unnecessarily conservative for this tested configuration. It would block requests the service has demonstrated it can process concurrently.

We recommend a configurable, immutable per-provider admission limit instead, with:

- Conservative default of one for an uncharacterized service.
- Initial MacBook operational setting of four, subject to Kenneth's approval. Four is an engineering choice for headroom, not the measured optimum.
- Eight is a demonstrated test point for this model/workload, not a generally safe capacity or production recommendation.
- Immediate `busy` refusal when the local limit is reached, rather than an unbounded queue.
- Release admission in every exit path and before `InferenceFinished`, as required by the accepted neutral contract.
- No automatic retries or fallback, and no global scheduler added in checkpoint 03.2B.
- Deterministic skills remain independent of model generation saturation.
- Distinguish configured Nexus admission capacity from the upstream service's effective capacity.

Illustrative future configuration (exact schema placement remains subject to 03.2B design reconciliation):

```toml
[inference.profiles.ollama-local]
provider = "ollama"
model = "qwen3.5:4b"
max_concurrent_generations = 4
```

This snippet is an architectural example, not existing configuration or permission to activate it. The milestone specification still needs an explicit amendment and review before replacing its single-generation starting requirement.

Provider-local limits are not aggregate server limits. If several profiles use one Ollama server, each independently admitting requests can exceed the server's desired capacity. Reconsider shared capacity ownership when multi-profile routing is approved. Cloud APIs can impose account, token, request, provider and capacity limits; their protocol accepting simultaneous HTTP requests does not establish unlimited effective capacity. See the references below.

## 8. Reproduction

The following is a consolidated reconstruction of the two supplied teaching scripts. It reproduces their workloads and group order, but is not a byte-for-byte archival copy of the original scripts. Run from the inference worktree with HTTPX available:

```bash
ollama --version
ollama ps
launchctl getenv OLLAMA_NUM_PARALLEL
launchctl getenv OLLAMA_MAX_LOADED_MODELS
launchctl getenv OLLAMA_MAX_QUEUE
```

Save the following temporarily as `exp002.py`, or run in a Python heredoc. Run `uv run python exp002.py A` for the first benchmark, then `uv run python exp002.py BC` for the second and mixed tests. Sample `ollama ps` from another terminal during the experiment; future runs should timestamp these samples and record host memory pressure.

```python
import asyncio
import json
import sys
import time

import httpx

URL = "http://localhost:11434/api/chat"
MODEL = "qwen3.5:4b"
LONG = (
    "Write a numbered list of 100 distinct interesting "
    "facts about the natural world. "
    "Use a short sentence for every fact."
)
SHORT = "Explain why the sky is blue in one short sentence."


async def generate(client, name, origin, prompt, cap, first_event=None):
    started = time.perf_counter()
    first = last = terminal = None
    fragments = []

    def log(event):
        print(f"{time.perf_counter() - origin:7.3f}s | {name:>8} | {event}", flush=True)

    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "think": False,
        "keep_alive": "10m",
        "options": {
            "temperature": 0,
            "seed": 42,
            "num_ctx": 4096,
            "num_predict": cap,
        },
    }

    log("Request started")
    async with asyncio.timeout(180):
        async with client.stream("POST", URL, json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                record = json.loads(line)
                if "error" in record:
                    raise RuntimeError("Ollama stream error")
                text = record.get("message", {}).get("content", "")
                if text:
                    now = time.perf_counter()
                    if first is None:
                        first = now
                        log("First visible text")
                        if first_event is not None:
                            first_event.set()
                    last = now
                    fragments.append(text)
                if record.get("done") is True:
                    terminal = record

    finished = time.perf_counter()
    if terminal is None:
        raise RuntimeError("Missing terminal record")
    tokens = terminal["eval_count"]
    duration = terminal["eval_duration"] / 1e9
    elapsed = finished - started
    result = {
        "id": name,
        "tokens": tokens,
        "elapsed": elapsed,
        "ttft": None if first is None else first - started,
        "first": None if first is None else first - origin,
        "last": None if last is None else last - origin,
        "finished": finished - origin,
        "rate": tokens / duration if duration > 0 else None,
        "load": terminal.get("load_duration", 0) / 1e9,
        "reason": terminal.get("done_reason"),
    }
    log(f"Finished | {tokens} tokens")
    print(result)
    if name in ("SHORT", "BASELINE"):
        print("Answer:", "".join(fragments))
    return result


async def benchmark(client, count, trial, mode):
    print(f"\nCONCURRENT REQUESTS: {count}")
    origin = time.perf_counter()
    results = await asyncio.gather(
        *(
            generate(
                client,
                f"R{i + 1}",
                origin,
                (f"Exercise R{i + 1}. " if mode == "A" else f"Exercise {trial}-{i + 1}. ") + LONG,
                256,
            )
            for i in range(count)
        ),
        return_exceptions=True,
    )
    wall = time.perf_counter() - origin
    good = [r for r in results if isinstance(r, dict)]
    tokens = sum(r["tokens"] for r in good)
    for result in results:
        if isinstance(result, BaseException):
            print("FAILED:", repr(result))
    print(
        f"Success={len(good)}/{count}; wall={wall:.3f}s; "
        f"tokens={tokens}; aggregate={tokens / wall:.1f} tok/s"
    )


async def mixed(client):
    baseline = await generate(client, "BASELINE", time.perf_counter(), SHORT, 64)
    origin = time.perf_counter()
    first_event = asyncio.Event()
    async with asyncio.timeout(240):
        async with asyncio.TaskGroup() as group:
            long = group.create_task(generate(client, "LONG", origin, LONG, 512, first_event))
            await first_event.wait()
            await asyncio.sleep(1)
            short = group.create_task(generate(client, "SHORT", origin, SHORT, 64))
    a, b = long.result(), short.result()
    print("Short baseline:", baseline["elapsed"])
    print("Short concurrent:", b["elapsed"])
    print("Latency multiplier:", b["elapsed"] / baseline["elapsed"])
    print("Short finished before long:", b["finished"] < a["finished"])


async def main():
    mode = sys.argv[1]
    if mode not in ("A", "BC"):
        raise ValueError("Choose A or BC")
    async with httpx.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        timeout=120.0,
        limits=httpx.Limits(max_connections=12, max_keepalive_connections=12),
    ) as client:
        warm = "Exercise warmup. " + LONG if mode == "A" else ("Count from one to twenty.")
        await generate(client, "WARMUP", time.perf_counter(), warm, 8)
        counts = (1, 2, 4, 1) if mode == "A" else (1, 4, 8, 1)
        for trial, count in enumerate(counts, 1):
            await benchmark(client, count, trial, mode)
        if mode == "BC":
            await mixed(client)


if __name__ == "__main__":
    asyncio.run(main())
```

This is a teaching/benchmark script, not a production inference adapter. It uses `aiter_lines()` for convenience; Teachable Moment 03 identified why that is not a strict NDJSON parser. It does not enforce the complete neutral stream contract or provider admission policy. The reconstruction was syntax-checked, not rerun against Ollama. The recorded values above come from Kenneth's actual terminal output in the architectural discussion, not from executing the reconstruction.

## 9. Limitations and future evaluation

- One local model and short prompts, fixed 4096 context option, thinking disabled; no large-context or multiple-model concurrent workload.
- One trial per group per experiment except the intentionally repeated single/four-request groups across experiments. No randomized ordering, latency percentiles, repeated statistical samples or sustained load tests.
- Output caps fixed the long benchmark token counts; actual input lengths, generated list content and cache statistics were not saved.
- TTFT is visible-text latency, not network acceptance time or the time of the first internal model token.
- No queue saturation beyond eight, cancellation under shared load, provider admission or failure/reset tests.
- Model load, cache, thermal and memory contention were not controlled; the baseline changed after load.
- Ollama version and server startup settings were not fully captured. Empty launchctl values do not prove any particular parallelism default.
- No concurrent Whisper, TTS or physical Donkey sessions, and no full end-to-end voice latency measurements.
- No cloud model was contacted and no cloud concurrency performance claim is made.
- The observed short answer came from a repeated prompt. Additional mixed workload studies should include different prompts, simultaneous speech workloads and a longer sustained test.

The test is sufficient to challenge the assumption of mandatory single inference generation on this particular machine, not sufficient to certify unrestricted production capacity.

## 10. References and provenance

- Ollama Local FAQ: <https://docs.ollama.com/faq> — consulted for documented parallelism and queue settings on 2026-12-27.
- Ollama context length: <https://docs.ollama.com/context-length> — consulted for context/memory considerations on 2026-12-27.
- OpenAI rate limits: <https://developers.openai.com/api/docs/guides/rate-limits> — consulted for rate/capacity-limit context, not benchmarked.
- OpenRouter rate limits: <https://openrouter.ai/docs/api_reference/limits> — consulted for upstream versus service limits, not benchmarked.

These references were retrieved during the architectural discussion; licenses and implementation source were not reviewed. The observed outputs are supplied by Kenneth and transcribed into the tables. No independent live-provider reproduction was performed for this record. Review and add references to the repository's `docs/references.md` consistently with its provenance policy.

## 11. Conclusion

Our harness can remain asynchronous and provider-neutral while exposing configurable admission control. We do not need to serialize all model calls to protect the initial Ollama adapter. The local service has demonstrated overlapping generation of eight bounded streams, substantially higher combined throughput, and completion of a short request while a long request remains active.

The engineering goal is not maximum simultaneous inference for its own sake. It is responsive, bounded service for multiple Donkeys with enough headroom for the rest of the voice pipeline.

**Design recommendation:** Keep admission controls simple and configurable; use four as the proposed initial MacBook operational setting, one as the conservative default, and defer queues, shared scheduling and dynamic model routing until required and explicitly approved.

