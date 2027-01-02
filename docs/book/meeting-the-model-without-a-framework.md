# Meeting the Model Without a Framework

**Status:** published on 2027-01-02\
**Describes:** Nexus at commit `9f607cd`, and experiments of 2026-12-27\
**Evidence:** exploratory experiments with single requests, captured responses and code reading\
**Waits for:** nothing

*Part II — The Harness Engine*

Before introducing language model inference into Nexus, we wanted to understand what was actually happening between the application and the model.

Rather than start with an inference framework, we went straight to the source — the Ollama HTTP API.

What did we need to send? What came back? What could we measure? And how would we know when the model had actually finished?

## Talking Directly to the Model

We started with a simple request to our local Ollama server.

```bash
curl http://localhost:11434/api/chat \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "qwen3.5:4b",
    "messages": [
      {
        "role": "system",
        "content": "Respond in Italian."
      },
      {
        "role": "user",
        "content": "Explain why the sky is blue in one sentence."
      }
    ],
    "stream": false,
    "think": false
  }'
```

This simplified example illustrates the message-based interface we were working with.

There was nothing particularly complicated about making the request. What was more interesting was the information that came back alongside the answer.

Ollama provided measurements for model loading, prompt processing, generated tokens and generation duration, as well as information about why generation had stopped.

This gave us a starting point for understanding inference performance.

## Where Does the Time Go?

One of the first things we noticed was the difference between cold and warm inference.

A model that is not already loaded needs to be brought into memory before it can process the request. A resident model can avoid most of that loading work.

In our initial experiments on the MacBook, Qwen3 produced the following results for the same Italian-language request:

| Measurement | Cold | Warm |
|---|---:|---:|
| Model loading | 3.477 s | 0.004 s |
| Prompt processing | 0.133 s | 0.043 s |
| Generation | 1.105 s | 1.039 s |
| Total reported duration | 4.719 s | 1.090 s |

![Reported Qwen3 inference time, cold and warm](assets/inference/cold-vs-warm-inference.svg)

*EXP-001, one cold and one warm request. A small remainder is not itemized by Ollama.*

The generation time was fairly similar. Most of the difference came from loading the model.

This distinction matters to Nexus. If we switch between different local models, the cost of loading them may outweigh the benefits of using a smaller or more specialized model.

Model residency and prompt caching are also different things. Having a model loaded does not necessarily mean it can reuse the processing of a previous prompt.

## Faster Does Not Necessarily Mean Better

We also experimented with Llama 3.2, Qwen3 and Qwen3.5 4B.

For the same question about why the sky is blue, requested in Italian, we recorded these warm inference results:

| Model | Reported duration | Output tokens |
|---|---:|---:|
| Llama 3.2 | 0.636 s | 64 |
| Qwen3.5 4B | 0.699 s | 50 |
| Qwen3 | 1.090 s | 61 |

![Warm inference times for three local models](assets/inference/local-model-comparison.svg)

*EXP-001. Exploratory results on one question, not a standardized benchmark.*

Llama was the fastest in this particular comparison, but its explanation contained a scientific error. Qwen3 provided the strongest answer, while Qwen3.5 produced a substantially faster, scientifically correct answer with a grammatical error.

These were exploratory experiments, not comprehensive model benchmarks. We were testing one question, and the models differed in their tokenizers, output lengths and other characteristics.

Nevertheless, the exercise reinforced something important: measuring inference performance without evaluating the answer tells us only part of the story.

## From Complete Responses to Streaming

Our initial request waited for the model to finish before returning a response.

The next step was to enable streaming.

With Ollama's native API, the response arrived as a sequence of JSON records separated by newlines — commonly referred to as NDJSON.

For example, the beginning of one answer arrived in separate text fragments:

```json
{"message":{"content":"Il"},"done":false}
{"message":{"content":" cielo"},"done":false}
{"message":{"content":" appare"},"done":false}
```

These simplified records illustrate an important detail. The spaces are part of the response and must be preserved.

Eventually, the service sends a terminal record indicating that generation has ended and providing the available usage and timing information.

We also experimented with Ollama's OpenAI-compatible endpoint, which used Server-Sent Events, or SSE, rather than NDJSON.

Both interfaces delivered incremental model output, but their message formats and completion signals were different.

This was one of the reasons for separating the inference provider from the harness itself.

## Measuring the User's Wait

Streaming introduced another measurement that was particularly relevant to Nexus: the time before the first visible text arrives.

In one of our direct streaming experiments with Qwen3.5 4B, we recorded:

- Time to first visible text: 0.851 seconds.
- Total client elapsed time: 1.444 seconds.
- Output tokens: 50.

The first text arrived approximately 593 milliseconds before the response had finished.

![Time to first visible text and total client elapsed time](assets/inference/first-visible-text.svg)

*One direct streaming request, recorded in Teachable Moment 03.*

This does not mean streaming made the model generate faster. It meant that the consumer could begin receiving its output earlier.

For browser conversations and voice interaction, that distinction becomes particularly important.

The figures belong to one exploratory request, probably involving model loading, rather than representing typical warm inference or end-to-end Nexus response times.

## When Is an Answer Actually Finished?

One of the more interesting results came when we deliberately restricted the model's output to eight tokens.

The HTTP request succeeded, the server returned a valid stream, and the stream ended normally at the protocol level.

But the answer was incomplete.

The model had reached its output limit, which was indicated by the generation's completion reason.

We encountered a related problem when experimenting with thinking models. In one capture, the model began producing thinking information almost immediately, but the first visible answer didn't arrive until 2.410 seconds after the request was sent.

In another capture with a restricted output budget, the model exhausted that budget without producing any visible answer at all.

These experiments made it clear that the harness needed to distinguish between several things:

- Whether the network request succeeded.
- Whether the response stream was complete.
- Why model generation stopped.
- Whether we had a usable answer for the conversation.

Simply receiving the end of a stream was not enough.

We retained actual responses from these experiments and used them as test fixtures. This allowed us to test how the adapter handled normal answers, thinking, truncation and errors without having to run a language model every time.

## Connecting Inference to the Harness

The asynchronous generator architecture we had already established turned out to be particularly useful here.

The inference layer could receive model output incrementally, while the harness could pass that information on to its own event consumers.

But the two streams were not the same thing.

![The flow from model tokens through the inference protocol and adapter to Nexus execution events](assets/inference/streaming-layers.svg)

*Conceptual illustration of the streaming boundaries.*

The inference service supplied model output and generation metadata. The Nexus harness supplied application events and controlled the lifecycle of the run.

Our next challenge was to establish a contract between these two layers, without making the harness dependent on Ollama or any other particular inference service.

## Further Reading

- [Teachable Moment 02 — Raw Model Inference](../learning/Nexus-Teachable-Moment-02-Raw-Inference.md)
- [Teachable Moment 03 — Streaming Inference](../learning/Nexus-Teachable-Moment-03-Streaming-Inference.md)
- [EXP-001 — Local Model Comparison](../learning/experiments/EXP-001-Local-Model-Comparison.md)
- [EXP-005 — Thinking, Truncation and Captured Responses](../learning/experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md)
