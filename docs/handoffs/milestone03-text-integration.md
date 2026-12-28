# Handoff: Milestone 03 up to checkpoint 03.4A, local text conversations

Written 2026-12-28 for whoever continues with telemetry, person or coding agent. Read `AGENTS.md` first, then the [specification](../specifications/milestone-03-inference.md), which holds the exact contracts. This is an interim handoff: **Milestone 03 is not complete**, and its final handoff is still to be written.

**Continued** in the [handoff for observability](milestone03-observability.md), which also has the current order of work. This document describes the state before it.

## Where things stand

With inference enabled, `uv run nexus serve` answers general messages in the browser chat with a local Ollama model, and streams the text as it arrives. The time, date and weekday are still answered without a model. With inference disabled, which is the default, everything behaves as after Milestone 02.

Checkpoint 03.4A is implemented in `eb746ad` and was demonstrated live by Kenneth, who accepted it on 2026-12-28 after independent source-code review. 03.4 and 03.5 are closed with it; see the [closure record](../specifications/milestone-03-inference.md#closure-record-for-034a).

Voice is unchanged: audio is measured and discarded, and devices do not reach the harness.

## How it fits together

```text
frontend/js/chat.js               draft while streaming, then the final answer
backend/routes/conversations.py   HTTP to harness types
  backend/streaming.py            delivery deadline for each piece
harness/engine.py                 route, then a skill or the model, then commit
  harness/generation.py           prompt, history, checks and the log line
  harness/inference.py            neutral provider contract
inference/llm/ollama.py           Ollama's API; admission and inference deadlines
  inference/protocols/ndjson.py   strict record parsing
  inference/client.py             shared client, a separate pool for each exchange
core/runtime.py                   activation rules; builds, owns and closes all of this
core/config.py                    settings, profiles and key names
```

`scripts/` has the probe, capture and experiment tools of 03.2B.4. They are not part of the application.

## Properties to keep

Those of [Milestone 02](milestone02.md#properties-to-keep) still apply, and also:

- A request that matches a phrase never reaches the model. A failing skill or router does not lead to it either.
- `harness/inference.py` imports only the standard library, and knows nothing about runs.
- Only an answer with a valid end, the reason `stop` and visible text is committed, and only after the provider has cleaned up.
- `overall_timeout` limits the service, and `send_timeout` the client. Neither limits a run from end to end.
- The shared client is closed only when the runtime stops, after the requests have ended.
- Output tokens come from the service. Text deltas are counted by Nexus. Neither can be derived from the other.
- Logs hold no conversation text, no keys and no configured values that were rejected. Unknown measurements are `unknown`, not zero.
- Activation requires loopback on both sides, until the API is protected.

## Decisions

| Decision | Record |
| --- | --- |
| Profiles, `.env` rules, and settings without keys | [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md) |
| Neutral streaming contract | [ADR 0004](../adr/0004-inference-provider-contract.md) |
| Delivery deadline, separate pools, local-only activation, visible drafts | [ADR 0005](../adr/0005-delivery-deadlines-and-connection-isolation.md) |

The reasons are explained in Teachable Moments [02](../learning/Nexus-Teachable-Moment-02-Raw-Inference.md) to [06](../learning/Nexus-Teachable-Moment-06-From-Model-to-Browser.md), and measured in [EXP-001 to EXP-008](../learning/experiments/).

## Validation

| Kind | Result |
| --- | --- |
| Automated, 2026-12-28 | Ruff and Pyright without findings; 1020 standard tests; 186 browser tests on Chromium, Firefox and WebKit |
| Experiments with scripted services | Stalled clients, disconnects and interrupted cleanups, with the integrated engine: [EXP-008](../learning/experiments/EXP-008-HTTP-Backpressure-and-Stalled-Consumers.md) |
| Observed live, reported by Kenneth on 2026-12-28 | Answers through the frontend, English, Italian and Spanish, retained facts, a corrected name, and then a wrong name and lost facts around a long story. See [live acceptance](../specifications/milestone-03-inference.md#live-acceptance) |
| Source-code review | Independent review by ChatGPT, 2026-12-28, of `07f13e6..eb746ad`: no blocking finding. It was static; the reviewer ran no tests. Also a self-review by the author, Claude |
| **Not tested** | Physical devices together with inference; failures, stalled clients and cancellation in the integrated application with a real model; Raspberry Pi and Linux; prompts beyond `num_ctx` |

Commands are in the README.

## Known limitations

| Item | Status |
| --- | --- |
| **Context retention** | One long answer can remove all earlier turns. Messages with a truncated, failed or stopped answer are not sent again. Nothing tells the user. [Details](../specifications/milestone-03-inference.md#context); deferred to [D2](../roadmap/deferred-work.md#d2-advanced-context-management) |
| **Prompt size** | Not compared with `num_ctx`; Ollama may shorten a prompt silently |
| **Outdated answers** | The model may repeat an earlier time from the history |
| **Local only** | Ollama and Nexus must be on the same computer, and `--lan` is refused; see [D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer) |
| **Slow and stalled clients** | A stalled client's socket stays open until it leaves. Very slow clients may lose large answers. 10 s is a policy, not an optimum |
| **Cancellation** | Cooperative, and no proof that Ollama stops computing |
| **Failed connection cleanup** | A transport that cannot be discarded within 1 s is kept until Nexus stops |
| **Formatting** | Markdown from the model appears as plain text |

The open items of Milestone 02 also remain, including [issue #1](https://github.com/kjpou1/hic_svnt_nexus/issues/1), [issue #3](https://github.com/kjpou1/hic_svnt_nexus/issues/3), explicit run cancellation and authentication.

## What remains in Milestone 03

In the approved order. Each step needs its own design, authorization and review.

1. **Local telemetry and observability (03.2B.5).** Mandatory. The requirements and known gaps are in [D1](../roadmap/deferred-work.md#d1-observability-and-langsmith). LangSmith is optional and needs separate approval. Issues [#5](https://github.com/kjpou1/hic_svnt_nexus/issues/5), [#6](https://github.com/kjpou1/hic_svnt_nexus/issues/6) and [#7](https://github.com/kjpou1/hic_svnt_nexus/issues/7) are investigated alongside it.
2. **Enhanced context management (the rest of 03.3).** Starts with the questions in [D2](../roadmap/deferred-work.md#d2-advanced-context-management).
3. **Evaluation and validation (03.6).** A small reproducible evaluation, checks with a physical device, the validation record and the final handoff. See [section 8](../specifications/milestone-03-inference.md#8-milestone-wide-acceptance-criteria).

## For the telemetry work

- Start from `ModelCall` in `harness/generation.py`. It already measures the call; there should be one instrumentation, not two.
- Distinguish completion by the provider from acceptance by the run. `ModelCall` may now log usage and `result=stop` for a run that fails.
- It should record how much history was sent and left out. Without that, "it forgot" cannot be explained.
- Conversation text stays out of logs and measurements by default.
- Two tests start unsupervised tasks; see [T1](../roadmap/deferred-work.md#test-maintenance).
- `config/nexus.toml` and `.env` are ignored by Git. A new worktree needs its own copy, and its own `.venv`.
