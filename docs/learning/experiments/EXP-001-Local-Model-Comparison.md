# EXP-001 — Local Model Comparison and MLX Context Configuration

**Date:** 27 December 2026  
**Project:** Hic Svnt Nexus  
**Related milestone:** 03 — Inference and General Conversation  
**Related study:** [Teachable Moment 02 — Raw Inference](../Nexus-Teachable-Moment-02-Raw-Inference.md)  
**Status:** Exploratory experiment completed; no production model or context-size decision.

## 1. Purpose

Nexus should use deterministic execution for predictable operations and the least resource-intensive inference that satisfies the quality requirements of other requests.

In checkpoint 03.1B, two existing models were examined through Ollama's native HTTP API: Llama 3.2 and Qwen3. This supplementary experiment evaluates a newer, smaller Qwen3.5 model as a potential everyday conversational model and investigates an unexpected context-setting behaviour of the Ollama MLX runner.

The questions were:

1. Can Qwen3.5 4B provide acceptable multilingual responses at lower latency than the existing Qwen3 model?
2. What is the difference between cold and warm inference?
3. Is the requested runtime context limit reflected in Ollama's running-model information?
4. Which conclusions are relevant to the future harness and evaluation architecture?

This is a small exploratory comparison, not a standardized benchmark, an adapter implementation, or a recommendation to change the approved milestone scope. No model selection, routing policy or production default is adopted here.

## 2. Environment and experimental conditions

Kenneth executed the requests on his Apple Silicon MacBook using the existing local Ollama service on `http://localhost:11434`. The requests were independent of the Nexus runtime, used no credentials, and did not invoke paid inference or physical voice devices.

Model identifiers and sizes observed during the session:

| Tag | Model ID (short) | Reported disk size | Notes |
| --- | --- | ---: | --- |
| llama3.2:latest | a80c4f17acd5 | 2.0 GB | Original baseline, Llama 3.2 3B |
| qwen3:latest | 500a1f067a9f | 5.2 GB | Original Qwen baseline |
| qwen3.5:4b | 7f3251fa6878 | Not separately measured here | Ollama reports 4.1 GB in the loaded-model listing |

The MacBook is the intended external inference host; the Raspberry Pi is not tested in this experiment. Exact MacBook RAM, Ollama server version, background workload and prior filesystem-cache state were not captured in these results. The model's minimum required version must not be mistaken for the installed server version.

The measured Qwen3.5 samples are five requests to one model with a single Italian-language test prompt. The earlier Llama and Qwen measurements are reused from the raw inference lesson. Their runtime backends were not recorded. No assumption is made that their inference backends, quantizations or tokenizers were equivalent.

## 3. New model inspection

Commands used to obtain the model and inspect it:

```bash
ollama pull qwen3.5:4b
ollama show qwen3.5:4b
```

The pull command is provided for reproduction. The supplied session output confirms the model was available and inspected; it did not include the download transcript.

Observed model properties:

| Property | Value |
| --- | --- |
| Architecture | qwen3_5 |
| Parameters | 4.5B |
| Model maximum context | 262,144 tokens |
| Embedding length | 2,560 |
| Quantization | nvfp4 |
| Minimum required Ollama version | 0.19.0 |
| Renderer / parser | qwen3.5 / qwen3.5 |
| Template source | renderer_parser |
| Advertised capabilities | completion, vision, thinking, tools |
| Thinking levels / default | false, true / true |
| License | Apache License 2.0 |

Reported default generation parameters:

```text
repeat_penalty      1
temperature         1
top_k               20
top_p               0.95
min_p               0
presence_penalty    1.5
```

The experiment overrides temperature, seed and maximum output length, and explicitly disables thinking. It tests completion only. Vision and tool-calling support are advertised capabilities, not capabilities verified by these requests.

## 4. Experimental method

All model comparisons use the same test messages:

- System: "Respond in Italian. Use a single sentence."
- User: "Explain why the sky is blue in one sentence."

Replay the new model request:

```bash
curl -sS --noproxy '*' http://localhost:11434/api/chat \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "qwen3.5:4b",
    "messages": [
      {
        "role": "system",
        "content": "Respond in Italian. Use a single sentence."
      },
      {
        "role": "user",
        "content": "Explain why the sky is blue in one sentence."
      }
    ],
    "stream": false,
    "think": false,
    "options": {
      "temperature": 0,
      "seed": 42,
      "num_predict": 128
    }
  }' | python3 -m json.tool --no-ensure-ascii
```

For the older Qwen baseline, change only the model tag to `qwen3:latest`. For Llama, use `llama3.2:latest` and omit `think`, as in the actual earlier experiment.

`--noproxy '*'` bypasses configured proxies for this local request. Curl does not follow redirects by default. These choices do not establish a general adapter security policy. The Unicode formatting switch affects how JSON is printed, not what the model generates.

A fixed seed and zero temperature improve reproducibility but do not guarantee universal deterministic output. Different models still use different templates, tokenizers and defaults not overridden by this request.

Replay the same request to observe warm inference. To obtain an unloaded-model run, when no other request or application is using that model, use `ollama stop MODEL` and verify the residency state with `ollama ps` before sending the request. This does not clear all operating-system or runtime caches.

## 5. Observed answer quality

### Llama 3.2

> Il cielo appare blu a causa della diffusione della luce solare nel nostro atmosfera, che è composta principalmente di azoto e ossigeno, che assorbono le lunghezze d'onda più lunghe e lasciano passare la luce blu.

- Italian grammar error: `nel nostro atmosfera` instead of `nella nostra atmosfera`.
- Scientific error: the explanation incorrectly attributes the sky's blue appearance to the absorption of longer wavelengths.

### Qwen3

> Il cielo appare blu perché la luce del Sole, composta da diverse lunghezze d'onda, viene diffusa in modo più efficace dalle particelle dell'atmosfera per le lunghezze d'onda più corte, come il blu.

- Correct physical principle: shorter wavelengths are scattered more strongly.
- Grammatical Italian, though slightly cumbersome phrasing.

### Qwen3.5 4B

> Il cielo appare blu perché la luce solare viene diffusa dall'atmosfera terrestre, e le molecole di azoto e ossigeno disperdono preferenzialmente i lunghezze d'onda più corte, che corrispondono al colore blu.

- Correct central physical principle.
- Italian grammatical error: `i lunghezze d'onda` should be `le lunghezze d'onda`.
- The answer was identical on all five recorded Qwen3.5 requests, including the context-setting experiments.

### Illustrative manual evaluation

| Criterion | Llama 3.2 | Qwen3 | Qwen3.5 4B |
| --- | --- | --- | --- |
| Italian response | Pass | Pass | Pass |
| One sentence | Pass | Pass | Pass |
| Scientific accuracy | Fail | Pass | Pass |
| Italian grammar | Error | Pass | Error |

Scoring here is a manual assessment of one response per model on one prompt, not an evaluation dataset. The single-sentence instruction appears in both the user and system messages, so the system message alone cannot be credited for that behaviour. In the earlier experiment, its demonstrable effect was changing the answer language from English to Italian.

Qwen3 produced the strongest answer in this particular comparison. Qwen3.5 is a promising faster candidate, not an established replacement.

## 6. First-request and warm inference results

Ollama durations are reported in nanoseconds. The following tables convert them to milliseconds (three decimal places). Token counts are as reported by Ollama.

| Model / condition | Total ms | Load ms | Prompt ms | Generation ms | Input | Cached input | Output | Reason |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Llama 3.2, warm | 635.687 | 4.182 | 101.861 | 527.290 | 45 | 15 | 64 | stop |
| Qwen3, cold | 4719.311 | 3477.333 | 133.143 | 1104.987 | 41 | 0 | 61 | stop |
| Qwen3, warm | 1090.268 | 4.304 | 42.663 | 1038.684 | 41 | 40 | 61 | stop |
| Qwen3.5, first load/default context | 3780.728 | 1020.148 | 1788.929 | 669.210 | 37 | 0 | 50 | stop |
| Qwen3.5, warm/default context | 699.069 | 1.723 | 84.540 | 606.308 | 37 | 33 | 50 | stop |

The Qwen3.5 default-context first request contained a substantial prompt-evaluation duration (1.789 s) even though its input was only 37 tokens. The warm request reported 84.54 ms for prompt evaluation. The difference is not attributable exclusively to caching; initialization and other backend or runtime conditions may contribute.

About 302 ms of that first request's total duration (302.441 ms, or 8.0%) is not covered by the reported loading, prompt-processing and generation durations. For the other runs in this document, the same remainder is between about 2 and 34 ms. The cause was not investigated and is left unexplained.

Warm comparison:

| Model | Total ms | Output tokens | Output tokens/s |
| --- | ---: | ---: | ---: |
| Llama 3.2 | 635.687 | 64 | 121.4 |
| Qwen3.5 4B | 699.069 | 50 | 82.5 |
| Qwen3 | 1090.268 | 61 | 58.7 |

For this question, warm Qwen3.5 was about 35.9% lower in total reported latency than warm Qwen3 (391.2 ms difference), and approximately 63.4 ms slower than Llama. Its shorter answer accounts for some of the latency difference. Generation throughput is output token count divided by the generation duration in seconds, as reported by the inference service; different tokenizers also limit comparability.

The current working model for subsequent learning need not be the final production model. No energy consumption, host-wide memory use, time to first visible text, end-to-end voice latency, or concurrent-load performance was measured.

## 7. MLX context-setting investigation

After the initial request, `ollama ps` reported:

```text
NAME          ID              SIZE      PROCESSOR    CONTEXT    RUNNER    UNTIL
qwen3.5:4b    7f3251fa6878    4.1 GB    100% GPU     262144     mlx       4 minutes from now
```

This establishes that Ollama identified the runner as MLX and reported a loaded size of 4.1 GB and 100% GPU processing. It is not a measurement of total system or process memory consumption.

### 7.1 Request a smaller context while the model is resident

Repeat the request in section 4 with the following options:

```json
"options": {
  "temperature": 0,
  "seed": 42,
  "num_predict": 128,
  "num_ctx": 4096
}
```

The fragment above replaces the options object in the complete request; it is not a standalone JSON document.

Actual results:

| Condition | Total ms | Load ms | Prompt ms | Generation ms | Input | Cached input | Output |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Warm/default context | 699.069 | 1.723 | 84.540 | 606.308 | 37 | 33 | 50 |
| Resident model, request 4096 — 1 | 700.265 | 0.899 | 58.268 | 606.995 | 37 | 33 | 50 |
| Resident model, request 4096 — 2 | 688.759 | 0.976 | 65.017 | 609.918 | 37 | 33 | 50 |

Both 4096 requests returned the identical answer and normal completion. The mean reported total of the two requests was 694.512 ms; relative to the single warm default-context result, this is about 0.65% lower. This is not a meaningful demonstrated improvement.

Afterward, `ollama ps` still reported:

```text
NAME          ID              SIZE      PROCESSOR    CONTEXT    RUNNER    UNTIL
qwen3.5:4b    7f3251fa6878    4.1 GB    100% GPU     262144     mlx       4 minutes from now
```

We therefore cannot assert that the resident runner changed its actual effective context configuration. The requested value and the reported value diverged.

During the session, we found [Ollama issue #18125](https://github.com/ollama/ollama/issues/18125). The issue discussion includes a report that on MLX the running-model context field reflects the request that loaded the model, while subsequent requests with a different context value can retain the runner and leave the reported value unchanged. This is third-party issue evidence consistent with our observations, not proof of enforcement semantics for the exact installed version.

### 7.2 Unload and reload requesting 4096

When the model was not being used elsewhere, Kenneth ran:

```bash
ollama stop qwen3.5:4b
ollama ps
```

The actual listing was empty:

```text
NAME    ID    SIZE    PROCESSOR    CONTEXT    RUNNER    UNTIL
```

Then he replayed the same Italian request with `num_ctx: 4096`.

Complete observed response:

```json
{
  "model": "qwen3.5:4b",
  "created_at": "2026-12-27T07:50:49.707865Z",
  "message": {
    "role": "assistant",
    "content": "Il cielo appare blu perché la luce solare viene diffusa dall'atmosfera terrestre, e le molecole di azoto e ossigeno disperdono preferenzialmente i lunghezze d'onda più corte, che corrispondono al colore blu."
  },
  "done": true,
  "done_reason": "stop",
  "total_duration": 1433346375,
  "load_duration": 722674542,
  "prompt_eval_count": 37,
  "prompt_eval_cached_count": 0,
  "prompt_eval_duration": 94091917,
  "eval_count": 50,
  "eval_duration": 603922375
}
```

This time, the running-model listing showed:

```text
NAME          ID              SIZE      PROCESSOR    CONTEXT    RUNNER    UNTIL
qwen3.5:4b    7f3251fa6878    4.1 GB    100% GPU     4096       mlx       4 minutes from now
```

The initial-load request changed the **reported context length** to 4096.

| Metric | Default first load | Reload with 4096 |
| --- | ---: | ---: |
| Reported context | 262144 | 4096 |
| Reported loaded size | 4.1 GB | 4.1 GB |
| Total ms | 3780.728 | 1433.346 |
| Load ms | 1020.148 | 722.675 |
| Prompt ms | 1788.929 | 94.092 |
| Generation ms | 669.210 | 603.922 |
| Input tokens | 37 | 37 |
| Cached tokens | 0 | 0 |
| Output tokens | 50 | 50 |

The model was unloaded between the relevant requests, but the OS or other backend caches may have remained warm. The elapsed-time difference cannot be causally attributed to context size.

### Complete Qwen3.5 sequence

| Run | Requested context | Reported runner context | Total ms | Input/cache/output |
| --- | --- | ---: | ---: | --- |
| 1 — first load | Default | 262144 | 3780.728 | 37 / 0 / 50 |
| 2 — warm | Default | 262144 (most recent listing) | 699.069 | 37 / 33 / 50 |
| 3 — resident | 4096 | 262144 (listing after runs 3–4) | 700.265 | 37 / 33 / 50 |
| 4 — resident | 4096 | 262144 | 688.759 | 37 / 33 / 50 |
| 5 — unloaded then reloaded | 4096 | 4096 | 1433.346 | 37 / 0 / 50 |

The runner context column reflects the listings at the indicated points, not a separate inspection after every call. All five responses indicated `done: true`, `done_reason: stop` and contained the same assistant text.

No second warm request was run after the confirmed 4096 initial load. The earlier two warm requests asking for 4096 were made while the listing still showed 262144, so they cannot be described as measured warm inference with a verified 4096 runner.

## 8. Conclusions and limitations

Established in this session:

- Qwen3.5 4B ran using the Ollama MLX runner.
- On the single Italian test case, it gave a scientifically accurate response with a grammar error and normal completion.
- All five recorded Qwen3.5 requests returned identical text and output token counts.
- Warm requests with the default-loaded runner were approximately 0.69–0.70 s.
- A change in requested context size during model residency did not change the reported context value in the subsequent listing.
- Unloading and reloading with the explicit context value changed the listing from 262144 to 4096, a reduction in reported context capacity of 98.4375%.
- The reported loaded-model size was still 4.1 GB.

Not established:

- Whether the active runner enforces the requested limit for prompts near or beyond 4096 tokens. These prompts were only 37 input tokens.
- Whether a smaller context reduces runtime or host-wide memory usage. No peak-memory, cache-allocation or process-wide measurement was made.
- Whether reducing configured context improves cold or warm latency under controlled conditions.
- Whether the smaller model is consistently better or more cost-efficient than the alternatives over a representative task set.
- Performance on the Raspberry Pi, multi-client inference, tool calling, vision, streaming, cancellation or real voice interactions.

## 9. Implications for Nexus

The experiment illustrates three distinct concepts:

| Budget | Ownership |
| --- | --- |
| Model's advertised context capacity and effective runtime limits | Inference service / runner |
| Context included in one inference request | Nexus context construction |
| Maximum generation length | Requested by Nexus, enforced by the inference service |

These budgets should be designed and tested independently. The nominal context window is not a target to fill, and a requested configuration value is not proof of runtime enforcement.

Behaviour specific to one inference service belongs in its adapter, outside the transport-independent AgentEngine. In this example, the same native Ollama HTTP service may use different inference runners; empirical results and issue reports indicate that model residency and reporting behaviour can differ.

Potential future requirements, to discuss in the appropriate checkpoint:

- Document runtime options specific to an inference service, and their limitations, without making all of them part of the provider contract.
- Record configured profile and model identity, requested generation settings and available usage/latency measurements. Track observed runtime information separately when it is reliable.
- Define a harness context selection policy and output budget in 03.3, independently of the server's advertised maximum.
- Build repeatable model evaluations (quality, reliability, latency, resource use) with the same task set, fixed model identities, multiple replicates, separate cold/warm conditions and controlled backend/configuration differences.
- Include multilingual instruction following, factual accuracy, Italian grammar, concise answers, conversational recall, and later structured tool selection in that evaluation set.

These are study conclusions and candidate evaluation requirements. They are not authorization to change the architecture, add a context setting to 03.1A, implement a model selector, or expand the approved milestone.

## 10. Outcome

Keep Llama 3.2 and Qwen3 as measured baselines and add Qwen3.5 4B as a candidate for later model evaluations. The additional observations are promising, but insufficient to select a permanent model or prescribe a context size.

Do not extend this exploratory comparison into a prerequisite for designing the provider contract. Return to the planned study of streaming protocols and subsequent abstraction design.

The experimental values and outputs in this record came from Kenneth's terminal transcripts supplied in chat on 27 December 2026. ChatGPT interpreted the results and assembled this record; it did not rerun the model requests. No Nexus source, provider contract, deployment default or test suite was changed or executed during the supplementary experiment. Repository integration and review remain separate steps.

## References

[docs/references.md](../../references.md) records which parts of the external sources were used. Terms such as inference service, adapter and provider contract are defined in Teachable Moment 02.

- [Ollama native chat API](https://docs.ollama.com/api/chat)
- [Ollama Modelfile reference](https://docs.ollama.com/modelfile)
- [Qwen3.5 model catalog](https://ollama.com/library/qwen3.5)
- [Qwen3.5 4B model page](https://ollama.com/library/qwen3.5:4b)
- [Ollama issue #18125 — MLX context-limit enforcement and resident-runner reporting discussion](https://github.com/ollama/ollama/issues/18125)
- [Teachable Moment 02 — Raw Inference](../Nexus-Teachable-Moment-02-Raw-Inference.md)
- [Milestone 03 specification](../../specifications/milestone-03-inference.md)
- [ADR 0003 — Inference configuration and secret management](../../adr/0003-inference-configuration-and-secret-management.md)
