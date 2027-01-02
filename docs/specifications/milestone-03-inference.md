# Milestone 03 — Inference & General Conversation

**Status:** Approved high-level direction; living specification. Checkpoints 03.1A, 03.1B, 03.1C, 03.2A, 03.4 (with 03.4A) and 03.5 and all stages of 03.2B are accepted; subsequent implementation details remain provisional.  
**Date:** 2026-12-28  
**Project:** Hic Svnt Nexus  
**Code baseline:** Milestone 02, accepted at `beee3cd42e9e3b6da4f7b51cc8b36cbf404ae3f9`. Verify the current clean main HEAD, including subsequent documentation-only commits, before starting this milestone.

## 1. Purpose

Introduce contextual, streamed general text conversation into Nexus without compromising its deterministic execution path, asynchronous run lifecycle or device independence.

Nexus remains a local-first, hardware-independent personal assistant. Model inference is a capability that the harness uses when appropriate, not the harness itself.

We are simultaneously building the product and studying Agent Harness Engineering. We will implement the milestone in small, independently reviewed increments. The specification will develop as our understanding develops.

## 2. Baseline and references

Read these documents and relevant source files before implementation:

- `AGENTS.md` and `README.md`
- `docs/handoffs/milestone02.md` and Milestone 01 handoff, if present
- `docs/specifications/milestone-02-agent-harness.md`
- `docs/specifications/milestone-02-validation.md`
- `docs/adr/0001-http-streaming-for-conversations.md`
- `docs/adr/0002-harness-execution-architecture.md`, if present; honor its actual approval status
- `docs/references.md` and the asynchronous harness teaching note under `docs/learning/`
- `pyproject.toml`, configuration, harness, runtime, memory and frontend sources

The accepted implementation contains a single-pass agent engine, deterministic phrase routing, a skill registry, an in-memory conversation store, asynchronous lifecycle events and HTTP NDJSON streaming. It has no model inference or agentic execution loop.

Donkey-01 is connected through Wyoming; captured audio is measured and discarded. Its device runtime does not call the harness.

The Milestone 02 validation record reports 132 standard tests, 126 browser tests and 13 successful physical-device checks. These are historical results, not tests performed for this milestone.

## 3. Architectural direction

```text
Browser / future voice adapter
             |
       AgentEngine
             |
     deterministic router
       /               \
  skill match         no match
      |                  |
  existing skill     general inference
                         (if enabled)
       \               /
         shared completion boundary
```

- Preserve deterministic phrase routing and current skill contracts. A successful deterministic request makes zero inference calls.
- A router or skill failure is not grounds for automatically falling back to an LLM.
- Inference begins only when no deterministic rule matches and inference is explicitly enabled.
- Preserve the existing unsupported response when inference is disabled.
- Use a vendor-neutral provider contract defined within the transport-independent harness. Vendor HTTP adapters live outside it under `inference/`.
- Use our own small, understandable abstraction and existing `httpx` infrastructure. No LangChain, LangGraph or new provider SDK dependencies without separate justification and approval.
- The runtime constructs, configures and owns provider instances and their asynchronous client lifecycle. The engine receives the dependency, rather than constructing a vendor client.
- Ollama is the initial real provider. Start by studying its native API; compare its OpenAI-compatible API as an educational exercise. Native Ollama remains the approved initial implementation unless a later decision changes it.
- Support one selected provider profile for general conversation initially; do not implement automatic model or cloud fallback.
- Do not require all future provider profiles to be implemented now.

### Terminology

A provider profile identifies a service connection, including its provider identity, endpoint, credential reference, selected model and adapter type. An adapter implements a specific wire protocol. A model identifier is meaningful in the context of a provider. The same adapter may support multiple provider profiles, and a model may be available from multiple providers.

OpenAI Chat Completions compatibility is useful but does not guarantee identical support for features, usage, errors or completion semantics. Evaluate compatibility rather than assuming it.

## 4. Invariants to preserve

- The harness imports only itself and the Python standard library.
- Shared execution machinery; isolated per-run state. No mutable current-request or current-response fields.
- One active run per conversation; refuse another request before streaming starts. Other conversations can progress independently.
- The consuming task owns execution. The engine creates no background tasks.
- Cancellation of the consuming task propagates, with cleanup; cancellation originating within an operation becomes a controlled failure when appropriate.
- Failed or cancelled runs must not commit an incomplete conversation turn.
- Commit, release and terminal event emission retain the existing synchronous completion boundary with no intervening await.
- A normally consumed run delivers exactly one terminal event, last.
- Ordered run events go directly to the consumer, not through the lossy telemetry EventBus.
- The frontend never automatically resends a message with an unknown outcome.
- Credentials and private provider error bodies must not appear in logs, events, API responses or repository history.
- Inference outages, saturation or cancellation must not interfere with deterministic skills, device heartbeat, reconnection or audio capture.
- No new runtime or test dependencies without approval.

## 5. Checkpoint plan

| Checkpoint | Learning objective | Deliverable | Status |
| --- | --- | --- | --- |
| 03.0 | Understand the current async harness | Learning note, reference provenance and execution architecture review | Studied; verify documentation checkpoint |
| 03.1A | Provider configuration and secrets | Typed settings, environment policy, safe templates and tests | Accepted 2026-12-27; see its closure record |
| 03.1B | Raw model inference | Isolated native Ollama request and response inspection | Accepted 2026-12-27; see its closure record |
| 03.1C | Streaming protocols | Inspect native and compatible wire formats, terminal signals, usage and errors | Accepted 2026-12-27; see its closure record |
| 03.2A | Provider abstraction | Neutral contract, request/result types and fake provider | Accepted 2026-12-27; see its closure record |
| 03.2B | Adapter implementation | Async Ollama adapter and deterministic protocol tests, in five stages | Accepted 2026-12-28 with its last stage, telemetry (checkpoints A to D); see the [closure record](#closure-record-for-032b5d). See sections 6.4 and 6.6 to [6.9](#69-checkpoint-032b5d--local-activity-view) |
| 03.2C | Observability | Instrument the first provider; measure time to first text, duration and usage | Merged into stage 03.2B.5; not a separate checkpoint |
| 03.3 | Model context | System prompt, roles, bounded history and output budget | Basic part in 03.4A; the rest, enhanced context management, is postponed until after voice interaction |
| 03.4 | Harness integration | Optional fallback, lifecycle events, deadlines, cancellation and ownership tests | Accepted 2026-12-28 with 03.4A; see the [closure record](#closure-record-for-034a) |
| 03.5 | Frontend streaming | Provisional text, terminal results, failures, stop behaviour | Accepted 2026-12-28 with 03.4A; see the [closure record](#closure-record-for-034a) |
| 03.6 | Evaluation and validation | Repeatable language/behaviour evaluations, regression suite and hardware independence | Planned; postponed until after voice interaction |

**Revised delivery order**, approved by Kenneth on 2026-12-27. It changes the order of work, not the requirements:

1. **Minimal text integration** of the frontend and the AgentEngine, as checkpoint 03.4A: accepted on 2026-12-28; see [section 6.5](#65-checkpoint-034a--minimal-text-integration). It takes what it needs from 03.3, 03.4 and 03.5, including the basic bounded context and every requirement that applies before activation.
2. **Directly afterwards: local telemetry and observability**, stage 03.2B.5: accepted on 2026-12-28 with all four checkpoints, including [Local Activity View](#69-checkpoint-032b5d--local-activity-view), which Kenneth added on that day; see the [closure record](#closure-record-for-032b5d). The follow-up issues #5, #6 and #7 are still open.
3. **Then: enhanced context management**, beyond the basic selection in step 1. Postponed; see below.

**Changed by Kenneth on 2026-12-28:** after observability, including checkpoint D, the next priority is end-to-end voice interaction with the physical Donkey devices, including speech recognition and speech synthesis. It is outside the scope of this milestone ([section 9](#9-out-of-scope)) and needs its own specification. Enhanced context management and evaluation (03.6) come after it. **Their requirements are unchanged, and Milestone 03 is not complete without them.** They are kept in [D2](../roadmap/deferred-work.md#d2-advanced-context-management) and [D3](../roadmap/deferred-work.md#d3-evaluation-harness).

Other enhancements stay deferred, as recorded in the [register of deferred work](../roadmap/deferred-work.md).

Each step still needs its own design, authorization and review. The acceptance criteria in section 8 are unchanged.

Checkpoint order is provisional after 03.1A. Security and reliability required by a component are to be implemented with that component, not deferred merely because a later checkpoint covers integration.

Each checkpoint follows study, design, specification, implementation, review and validation. Stop for architectural review before progressing. Do not silently expand scope or commit/push without authorization.

## 6. Checkpoint 03.1A — Configuration and secret management

### Learning objective

Understand how provider connections are configured independently of the models and protocols they use, and how the runtime can resolve dependencies without exposing credentials. No model invocation is required for this checkpoint.

### Current implementation to inspect

`core/config.py` already defines typed, frozen settings and a custom source order: constructor values, nested `NEXUS_*` environment variables, then TOML. Before this checkpoint it did not include the dotenv source.

`config/nexus.example.toml` is the documented configuration template. The real local configuration must remain outside Git. Inspect current ignore rules; do not read or print unrelated secrets.

### Required configuration behaviour

- Inference defaults to disabled, including when existing configuration has no inference section. Existing Nexus startup and normal deterministic operation remain compatible.
- Define typed settings for an enabled flag, selected profile, provider identity, adapter kind, model identifier, endpoint and optional credential reference. Provider identity is separate from the profile name, because profiles may share a provider and section 8 requires recording it.
- Require a model only for the active profile, and only when inference is enabled.
- Separate a configured profile from an implemented adapter. Disabled or unused profiles may exist as examples without making network calls or requiring keys.
- Configuration-only setup must not instantiate a client or activate an inference execution path. While inference is not yet implemented, no configuration may falsely report it as operational. Enabling inference before an adapter is implemented must be refused with a safe message. The refusal belongs to `NexusRuntime`, which every entry point constructs, not to the command line.
- Treat endpoint configuration as deployment-controlled, not an arbitrary per-request value. The HTTPS policy depends on the configured endpoint, not on the provider label: a provider or adapter name says nothing about where a service runs. HTTPS is required unless the host has a local form. Plain HTTP is an intentional local deployment choice, accepted only for loopback, private IP addresses, single-label hostnames, `.local` and `.home.arpa`. These are checks of the URL text, without DNS; they do not establish network trust. A profile with a credential reference must use HTTPS, except on loopback (`localhost`, `127.0.0.0/8`, `::1`), which names the machine itself. Reject embedded credentials, query/fragment components and malformed URLs. Do not send credentials to a different origin because of redirects or arbitrary configuration changes. Validation cannot ensure that: redirects and proxies, including proxies set through the environment, decide where a request really goes, even for a loopback URL. Each adapter checkpoint must define and test both.
- Use backend-controlled secret resolution. Do not store API key values in TOML, frontend storage, browser payloads, logs or generated example files.
- Actual process environment values take precedence over dotenv values for referenced keys and `NEXUS_*` settings. A key that is present but empty counts as missing and does not fall through to dotenv. Missing optional dotenv file must not break existing startup.
- Settings, including endpoints, have one source order: explicit settings > `NEXUS_*` process environment > `NEXUS_*` dotenv entries > TOML > defaults. Endpoints are overridden through their setting, such as `NEXUS_INFERENCE__PROFILES__OLLAMA__BASE_URL`; conventional names such as `OLLAMA_BASE_URL` are not read, so there is no second source for the same value. There is no default endpoint and no silent fallback to a different provider.
- Restrict dotenv loading to expected configuration/environment references; do not import arbitrary variables into global process state. Do not execute or source dotenv as shell code. Use its values literally, without `${NAME}` interpolation.
- Reserve `NEXUS_*` for settings. Reject an `api_key_env` in that namespace, without showing it, so that no variable is both a setting and a credential.
- Refuse to load configuration while `PYDANTIC_SETTINGS_DEBUG` has any value, since Pydantic would log the raw content of every source before validation. This applies to `load_settings` and to constructing `Settings` directly.
- Read dotenv with `python-dotenv`, already installed through `pydantic-settings` and approved as a direct dependency.
- Resolve credentials only while activating the active profile, so not at all in this checkpoint. The dotenv file is parsed as a whole, both for settings and for a key; what is limited is which credential is resolved and passed on. Missing credentials for an unused cloud example must not break deterministic or local-only use.
- Report parsing and validation failures as errors that contain only known field names, positions, error types and fixed messages. Names that Nexus does not define, including profile names, are hidden, since a secret may have been entered as a name. The original error must not be attached, because its structured form holds the rejected values. This does not extend to arbitrary operator-controlled strings, such as device names, elsewhere in the application.
- Do not change runtime binding, authentication, rate limiting, device connection settings or existing transport semantics.

### Validation, activation and credential resolution

| Stage | When | Checks | Resolves a key? | In 03.1A |
| --- | --- | --- | --- | --- |
| Validation | Every startup | Types, names, URLs, active profile, model if enabled | No | Implemented |
| Activation | Constructing the runtime, if enabled | An adapter exists; later builds its client | Triggers resolution | Always refuses |
| Credential resolution | During activation, for the active profile | Key is present and is printable ASCII without spaces | Yes | Function and tests only; not called |

### Dotenv template

Commit `.env.example` with placeholders only. Actual `.env` stays ignored.

```dotenv
OPENROUTER_API_KEY=
OPENAI_API_KEY=
ANTHROPIC_API_KEY=

# NEXUS_INFERENCE__PROFILES__OLLAMA__BASE_URL=http://your-computer.local:11434
# NEXUS_INFERENCE__PROFILES__OPENROUTER__BASE_URL=https://openrouter.ai/api/v1
```

Keys use conventional names; everything else is a Nexus setting in the `NEXUS_*` namespace. No real credentials or private hostnames are needed.

### Configuration schema

```toml
[inference]
enabled = false
active_profile = "ollama"       # must exist if set; required when enabled

[inference.profiles.ollama]
provider = "ollama"
adapter = "ollama_native"
base_url = "http://localhost:11434"
# model = "your-model"          # required for the active profile when enabled

[inference.profiles.openrouter]
provider = "openrouter"
adapter = "openai_compatible"
base_url = "https://openrouter.ai/api/v1"
api_key_env = "OPENROUTER_API_KEY"
```

- `adapter` is `ollama_native`, `openai_compatible` or `anthropic_native`. Only `ollama_native` has an adapter; section 6.5 defines when it may be activated.
- `base_url` is required and includes any version prefix.
- Profile and provider names match `^[a-z][a-z0-9]*(_[a-z0-9]+)*$`, so that environment variables can address them.
- `api_key_env` matches `^[A-Z][A-Z0-9_]*$` and does not start with `NEXUS_`.
- Stage 03.2B.3 added `max_concurrent_generations`, `read_timeout`, `overall_timeout` and `cleanup_timeout`; see section 6.4.
- Stage 03.2B.1 added the optional table `ollama_options`; see section 6.4.

The rationale is recorded in [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md).

OpenAI and Anthropic are documented as future profile examples. The sample must not imply that they are implemented. Do not introduce a model catalog, database or generic plugin system.

### Frontend settings and persistence direction

Eventually Nexus should offer a frontend settings interface for provider/model selection and safe application configuration. The backend will validate and persist non-secret changes; it will never return API key values. It may return a boolean credential-availability indicator.

This is an approved product direction, not a 03.1A implementation requirement. Do not add a credential entry interface, dynamic endpoint editor, settings API, hot-reload mechanism or database in this checkpoint. The current unauthenticated API and outstanding Host-header and resource protection issues must be addressed before browser-controlled settings or paid cloud inference are exposed. A future configuration checkpoint must define persistence, precedence, concurrency and safe activation.

### Proposed files and tests

Inspect existing file layout first. Expected changes are limited to:

- `.env.example`, relevant `.gitignore` rules
- `config/nexus.example.toml`
- `src/hic_svnt_nexus/core/config.py`
- `src/hic_svnt_nexus/core/runtime.py`, for the activation refusal, and `src/hic_svnt_nexus/__main__.py`, for reporting errors
- `pyproject.toml` and `uv.lock`, for declaring `python-dotenv` only
- Relevant configuration, runtime and command-line tests using fake values and temporary files
- README/configuration documentation and this specification

### Acceptance criteria for 03.1A

1. Existing configuration without inference settings continues to load and preserves disabled behaviour.
2. Templates contain no secrets and actual dotenv/private configuration are ignored by Git.
3. Typed profiles distinguish model, provider connection and adapter; invalid active configurations are rejected safely where applicable.
4. Defined source precedence is tested, including process environment versus dotenv and TOML.
5. Missing optional dotenv and unused cloud secrets are handled correctly.
6. Endpoint validation and redaction are tested with synthetic values. Errors, representations and logs must not disclose secrets.
7. No real HTTP calls, paid inference, model invocation, AgentEngine change, frontend change or device activity is introduced by this checkpoint.
8. Ruff lint/format, Pyright and appropriate pytest checks pass; report actual results and any skipped checks.
9. Present the exact configuration schema, source-precedence matrix, file diff and unresolved design questions for review.

The schema and secret-loading mechanism were reviewed and approved before implementation. Report before any commit, push or next checkpoint.

### Closure record for 03.1A

Accepted on 2026-12-27, after independent architectural and source-code review. [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md) was accepted with it.

| Commit | Content |
| --- | --- |
| `59b47bab969a02c5cfe8a7c5874ab32c27b67de0` | Original implementation |
| `9477c5aeff0f2f32ff8ef02ff8addc3ad00cb716` | Corrections from the first independent review; the accepted version |

| Validation | Result |
| --- | --- |
| Ruff lint and format, Pyright | Passed on the accepted version |
| Standard tests | 276 passed on the accepted version, with one existing `audioop` deprecation warning from `wyoming` |
| Browser tests (Chromium, Firefox, WebKit) | 126 passed on the original implementation. **Not rerun after the corrections**, which changed no frontend or API code |
| Physical devices | **Not validated** |
| Inference providers | Not contacted; none is implemented |

Known limitations:

- Redaction is not universal. A secret in a valid field that is meant to be shown, such as a device name or a path in `base_url`, stays visible.
- Constructing `Settings` directly raises Pydantic's own error, whose `errors()` method still holds rejected values. The application uses `load_settings`.
- `.env` is plain text, protected only by file permissions and Git's ignore rules.
- Any value of `PYDANTIC_SETTINGS_DEBUG` is refused, including `0`.
- Names that Nexus does not define appear as `<name>` in errors, so typing mistakes are harder to find.

Outstanding requirements for later checkpoints:

- Enabled inference stays refused by `NexusRuntime` until an adapter is implemented. `resolve_api_key` is not called yet.
- Each adapter must define and test its redirect and proxy behaviour, and must never log request headers.
- Authentication, Host-header and resource protection must be addressed before browser-controlled settings or paid cloud inference are exposed.

## 6.1 Checkpoint 03.1B — Closure record

Accepted on 2026-12-27, after documentation review. This was a study checkpoint: it changed no application code and approved no provider contract, adapter, model or streaming design.

**Learning deliverable:** [Teachable Moment 02](../learning/Nexus-Teachable-Moment-02-Raw-Inference.md), with its sources in [references](../references.md#model-inference).

**Experimental evidence.** Kenneth ran the requests on a MacBook against its local Ollama server, using `llama3.2:latest` and `qwen3:latest` without streaming.

| Subject | Observation |
| --- | --- |
| Native response | Text, completion reason, token counts and durations inspected |
| Repeatability | Four controlled Llama requests returned identical text |
| Cold start | Model loading made up 99.5% (Llama) and 95.7% (Qwen) of the difference between a cold and a warm request |
| System message | Both models switched to Italian; Llama's answer had language and factual errors |
| Conversation history | A question became answerable once a prior turn was supplied in the request |
| Completion | `done: true` also occurred with `done_reason: length` on a visibly truncated answer |
| Asynchronous request | A simulated heartbeat kept its interval while one HTTPX request waited |

**Validation and limitations**

- The review checked the arithmetic, internal links, code syntax and agreement with the source, this specification and the ADRs. It did not rerun the experiments.
- The figures were transcribed from terminal output supplied during the session. The full raw output is not in the repository.
- The samples are small, from one computer. They support neither a choice of model nor performance predictions for other hardware.
- Not tested: streaming, cancellation, concurrent generations, inference on a separate host, a Raspberry Pi or physical devices.
- No software tests were run for this checkpoint, because no code changed. The results recorded for 03.1A still apply.

**Carried forward**

- Truncated responses must not be committed, as section 7 requires. How the provider contract represents them is open for 03.2A.
- 03.3 decides whether turns that recorded an unsupported request are sent to a model.
- 03.2A should settle one term for what this document calls provider instances and the note calls adapters.

## 6.2 Checkpoint 03.1C — Closure record

Accepted on 2026-12-27, after documentation review and correction. This was a study checkpoint: it changed no application code and implemented no provider contract or adapter.

**Learning deliverable:** [Teachable Moment 03](../learning/Nexus-Teachable-Moment-03-Streaming-Inference.md), with its sources in [references](../references.md#model-inference).

**Experimental evidence.** Kenneth ran the requests on a MacBook against its local Ollama server, using `qwen3.5:4b`.

| Subject | Observation |
| --- | --- |
| Native streaming | NDJSON: 50 text records, then one terminal record with completion reason, usage and durations |
| Python client | The same text; first visible text after 0.851 s of 1.444 s |
| OpenAI-compatible streaming | SSE: 50 text events, a finish reason, a requested usage event with empty `choices`, then `[DONE]` |
| Truncation | With a limit of 8 tokens, the compatible stream returned HTTP 200, `finish_reason: length` and `[DONE]` around an incomplete answer |
| Unknown model | HTTP 404 with a JSON error from both endpoints, in different structures |

**Review findings**

- The first version of the note presented the choice of the first adapter as open and listed existing requirements as suggestions. Both were corrected. **Native Ollama remains the approved initial adapter** (section 3); the compatible endpoint is supplementary research.
- HTTPX's `aiter_lines()` also splits at Unicode separators that may appear unescaped inside JSON strings. The review reproduced failures with U+0085 and U+2028.
- Stream cleanup on cancellation belongs to the adapter (03.2B); run, ownership and commit behaviour belongs to the engine (03.4).

**Validation and limitations**

- The review recalculated the figures, reconstructed the text from the recorded fragments, and checked internal links, example syntax and agreement with the source, this specification and the ADRs. It ran the note's Python script only against a local stub server. It did not rerun the experiments or open the external sources.
- The full terminal output and the original Python script are not in the repository. Fixtures based on the note are therefore partly synthetic.
- It is unknown whether the Python measurement included construction of the HTTP client. That the run was a cold start is an unverified hypothesis, so 0.851 s is not a typical value.
- Observed only with synthetic streams: a missing terminal signal and an error after HTTP 200. Not tested: native streaming truncation, cancellation, thinking output, an unreachable or busy service, slow clients, other inference services, a separate host or physical devices.
- No software tests were run for this checkpoint, because no code changed. The results recorded for 03.1A still apply.

**Carried forward**

- 03.2A designs the provider contract from the requirement in section 7.
- 03.2B must split native records only at `\n`, with a regression test for U+0085, U+2028 and U+2029 inside text.
- Slow-consumer behaviour remains an open question; see section 7.

## 6.3 Checkpoint 03.2A — Inference provider contract

**Status:** accepted on 2026-12-27; see the [closure record](#closure-record-for-032a). The contract is `src/hic_svnt_nexus/harness/inference.py`. The rationale is in [ADR 0004](../adr/0004-inference-provider-contract.md).

This checkpoint defines types and rules. It contains no adapter, changes neither the engine nor the configuration, and leaves enabled inference refused.

### Terminology

| Term | Meaning |
| --- | --- |
| Adapter | A class that speaks one wire protocol |
| Provider | An adapter instance bound to one profile's endpoint, model and credential; satisfies `InferenceProvider` |
| Provider identity | The configured label, such as `ollama` |

This settles the question carried forward from 03.1B.

### Types

| Type | Content |
| --- | --- |
| `InferenceRequest` | Messages and `GenerationOptions`. The last message comes from the user; only the first may be a system message |
| `GenerationOptions` | A required output limit, optional temperature and seed. `None` leaves the choice to the service |
| `InferenceStarted` | Configured provider identity and model; not evidence of what a service used |
| `TextDelta` | An exact, nonempty piece of visible text. Whitespace counts and is never stripped |
| `InferenceFinished` | Completion reason `stop` or `length`, with usage and timings |
| `TokenUsage` | Input tokens, including cached ones; output tokens; cached input tokens |
| `InferenceTimings` | Total, load, prompt and generation time in seconds, as reported by the service |
| `InferenceError` | One of the codes below, and nothing else |

Types are immutable, and numbers are validated at runtime:

- The output limit is a positive integer. Token counts are integers and not negative. The seed is an integer. Booleans are not integers here.
- Temperature and durations are finite and not negative.
- Cached input tokens do not exceed the input tokens, if both are known.
- Invalid values raise `ValueError`, which means a defect in Nexus rather than a provider failure.

| Error code | Meaning |
| --- | --- |
| `busy` | The local limit on concurrent generations is reached |
| `invalid_request` | Rejected by the service, or an explicitly set option is not supported |
| `unavailable` | Unreachable, disconnected or overloaded |
| `timeout` | A deadline owned by the provider expired |
| `authentication_failed` | Credentials rejected |
| `rate_limited` | The service's request limit is reached |
| `model_not_found` | The configured model does not exist at the service |
| `invalid_response` | Malformed output, or a missing or contradictory terminal signal or completion reason |
| `unsupported_response` | Well-formed, but outside this contract, such as an unknown completion reason |
| `provider_error` | Any other failure reported by the service |

An unrecognized code is refused with a fixed message that does not show it.

### What a provider must do

1. Do nothing until iteration begins.
2. Keep the execution state of each invocation separate. Invocations may share the provider's client and admission limit. Model and connection settings do not change.
3. Refuse locally (`busy`, unsupported options) before `InferenceStarted`. Without a start event, the service was not contacted.
4. Yield one `InferenceStarted`, any number of `TextDelta` and one `InferenceFinished`, then end. Anything else must be an `InferenceError` or a cancellation.
5. Validate the service's whole protocol and release the invocation's resources, including admission, before yielding `InferenceFinished`.
6. Never report an unknown completion reason as `stop`.
7. Report a missing or invalid optional measurement as unknown. This does not fail a valid answer, and must never hide a malformed protocol or an invalid completion outcome. A valid total that the service reports itself stays known, even if its parts are unavailable. Only a total that the adapter would have to add up from parts is unknown when one of them is missing.
8. Raise known failures as `InferenceError` after leaving the handler of the original error, so that it is not attached. Let programming errors propagate unchanged.
9. Let `CancelledError` propagate, whatever its origin. Errors during cleanup must not replace it.
10. Clean up promptly, without yielding. Never hold a timeout or task group across a `yield`.

### What a consumer must do

1. Consume from one task and close the generator, for example with `contextlib.aclosing`.
2. Read to the end of the stream. Seeing `InferenceFinished` is not enough.
3. Validate the entire sequence: exactly one `InferenceStarted` first, only `TextDelta` after it, and exactly one `InferenceFinished` last, with a supported completion reason. Anything else is a failure, including an empty stream and an object of any other type. The engine's implementation belongs to 03.4.
4. Commit nothing unless the reason is `stop`. A stream that ends with `stop` but without acceptable visible text must not automatically become a completed turn; 03.4 defines what is acceptable.

Closing a stream does not prove that the service stopped computing or billing.

### Tests

`tests/fixtures/inference.py` has a scripted provider and a check for the event order, which adapter tests can reuse. The provider exists only for tests and cannot be configured. Its `active` counter shows which generators are still open. It does not show that an adapter releases its admission slot before `InferenceFinished`; 03.2B must test that.

| Checkpoint | Established by its tests |
| --- | --- |
| 03.2A | Values, immutability, error content, typing, import boundary, and the behaviour of the scripted provider and the check |
| 03.2B | An adapter's framing, protocol validation, error mapping, redirects, proxies, admission, and HTTP cleanup under cancellation |
| 03.4 | The engine's stream checks, accepted answers, deadlines, commits, and no model calls for deterministic requests |

The 03.2A tests are not evidence for any adapter or for the engine.

### Open questions for 03.2B

Section 6.4 records which of these have been decided since.

- **Thinking.** The Qwen experiments all disabled thinking with a native option. Neither the request nor `InferenceProfile` can express that. Decide where the setting belongs, and what happens to thinking output that arrives anyway or uses up the output limit.
- **Context window.** Decide how the native `num_ctx` setting is chosen, and how a prompt that does not fit is noticed. This also affects the context budget in 03.3.
- **Cleanup.** Decide how long closing an HTTP stream may take, and how cleanup errors are handled without losing a cancellation.
- **After the terminal record.** Decide how long to wait for the end of the response, and what to do with further data.
- **Evidence.** Verify how Ollama treats special values of its output limit, and which completion reasons it sends.

### Closure record for 03.2A

Accepted by Kenneth Pouncey on 2026-12-27, after independent source-code review. [ADR 0004](../adr/0004-inference-provider-contract.md) was accepted with it.

| Commit | Content |
| --- | --- |
| `d34aaeb7621f128114aac144ae51ccf6cc8f9dfd` | Original implementation |
| `3fcb0441a4ed519cda8f3ee5cb09f321c6230b59` | Corrections from the review, in tests and documentation only; the accepted version. The production contract is identical in both |

**Implementation validation**, run by Claude on the accepted version:

| Validation | Result |
| --- | --- |
| Ruff lint and format | Passed |
| Pyright | 0 errors, 0 warnings |
| Standard tests | 428 passed, with the existing `audioop` deprecation warning from `wyoming` |

**Independent verification**, as reported by the reviewer. These were targeted checks; the review does not claim to have rerun the full test suite.

| Subject | Result |
| --- | --- |
| Production source code | Unchanged by the correction commit |
| Stream check | 4 valid sequences accepted, 21 invalid sequences rejected |
| Concurrent consumers | Cancellation, and task cleanup when a deadline expires or an assertion fails, behaved as intended |
| Teaching scripts | Both scripts in section 19 of [Teachable Moment 04](../learning/Nexus-Teachable-Moment-04-Inference-Provider-Contract.md) exercised successfully |

**Not performed**

- Browser tests; no frontend or API code changed.
- Validation on physical devices.
- Validation with a real inference provider. No adapter exists, and no service was contacted.

**Known limitations**

- No application code uses the contract yet. The tests establish the types, the scripted provider and the stream check, not an adapter or the engine.
- Python does not check message roles, completion reasons or that messages are a tuple; Pyright does. Consumers must therefore validate the completion reason.
- Usage is lost when an invocation fails or ends with an unsupported outcome. Resolve this before paid providers are used.

**Outstanding requirements for later checkpoints**

The open questions above remain open. In addition:

- **Admission control (03.2B).** The provider enforces the limit of one concurrent generation and refuses with `busy` before `InferenceStarted`. A test must show that the slot is released before `InferenceFinished`, and also after errors and cancellation. The scripted provider's counter does not show this.
- **Cancellation (03.2B and 03.4).** The adapter closes its HTTP stream, and cleanup errors must not replace a cancellation. The engine distinguishes cancellation of the run from cancellation inside a step, commits nothing and releases the conversation.
- **Protocol (03.2B).** The framing requirement carried forward from 03.1C, and the redirect, proxy and header-logging requirements from 03.1A, still apply.
- **Observability (03.2C).** Instrumentation is not designed. Local measurements stay separate from durations reported by the service, and failed invocations must be represented honestly.
- **Engine integration (03.4).** Validation of the whole event sequence, acceptance of answers, deadlines for inactivity and in total, and slow consumers; see section 7.
- Enabled inference stays refused by `NexusRuntime` until an adapter is implemented.

## 6.4 Checkpoint 03.2B — Native Ollama adapter

The adapter is built in stages. Each one is reviewed before the next begins, and needs its own authorization.

| Stage | Content | Status |
| --- | --- | --- |
| 03.2B.1 | Adapter foundations: options, request translation, NDJSON parsing | Accepted 2026-12-27; see its [closure record](#closure-record-for-032b1) |
| 03.2B.2 | Native streaming adapter and error normalization | Accepted 2026-12-27; see its [closure record](#closure-record-for-032b2) |
| 03.2B.3 | Admission, timeouts, cancellation and cleanup | Accepted 2026-12-27; see its [closure record](#closure-record-for-032b3) |
| 03.2B.4 | Live experiments, fixture capture and replay | Accepted 2026-12-27; see its [closure record](#closure-record-for-032b4) |
| 03.2B.5 | Observability and optional LangSmith integration | Checkpoint A, [request records](#66-checkpoint-032b5a--request-records), is accepted. Checkpoint B, [stored records](#67-checkpoint-032b5b--stored-records), and checkpoint C, [export to LangSmith](#68-checkpoint-032b5c--export-to-langsmith), are [accepted](#closure-record-for-032b5b-and-032b5c) too. Checkpoint D, [Local Activity View](#69-checkpoint-032b5d--local-activity-view), is [accepted](#closure-record-for-032b5d) as well. Rescheduled on 2026-12-27 to directly after minimal integration (03.4), with unchanged requirements. See the [register of deferred work](../roadmap/deferred-work.md#d1-observability-and-langsmith) |

**Observability has one implementation, in stage 03.2B.5.** Checkpoint 03.2C is merged into it and will not be carried out separately. Its objective and the requirements recorded for it move there unchanged: section 7, and the closure record for 03.2A, where "03.2C" now means 03.2B.5. The stage has two parts:

- **Required:** local instrumentation of the first provider, covering time to first visible text, duration, usage, completion and failures. It works without any external service.
- **Optional:** LangSmith, as one possible destination for those same measurements, never a second instrumentation. It would be a new dependency and may send conversation content to a cloud service. It therefore needs separate approval under section 3, and the rule against recording raw prompts in section 7 applies to it.

### Stage 03.2B.1 — Adapter foundations

This stage contains no HTTP client and no `InferenceProvider`. Nothing in the application calls the new code, and enabled inference stays refused. The neutral contract is unchanged.

The independent review of the first version, `4fc43920efdf0089a412dae78e0b99891b5972da`, led to two corrections in `a9c81c6d9c638c18531d35769c52274461b92e79`: the parser checks a record's length before copying it, and refuses repeated keys. [EXP-003](../learning/experiments/EXP-003-Request-Translation-and-NDJSON-Framing.md) records the behaviour before and after. It covers request translation and parsing separately, without HTTP or Ollama.

**Options.** An `ollama_native` profile may have a table of options that only this adapter understands:

```toml
[inference.profiles.ollama.ollama_options]
think = false
num_ctx = 4096
```

| Option | Values | If left out |
| --- | --- | --- |
| `think` | `true` or `false` | Ollama and the model decide; a model that can think may do so |
| `num_ctx` | Positive integer: the context window in tokens | Ollama decides |

- The type is `OllamaOptions` in `core/config.py`, immutable like all settings. The options are part of a profile, so they are the same for every invocation of a provider.
- A profile with another adapter must not have the table, not even an empty one. It is refused, because ignoring it would hide a mistake.
- Values are not converted between booleans and numbers: `think = 1`, `num_ctx = true` and `num_ctx = 4096.0` are refused. Text such as `"false"` or `"4096"` is accepted, because environment variables have no other type.
- The usual source order applies, for each option separately, for example with `NEXUS_INFERENCE__PROFILES__OLLAMA__OLLAMA_OPTIONS__THINK=false`.
- Named thinking levels are not supported.

**Request translation.** A pure, private function in `inference/llm/ollama.py` builds the body of `POST /api/chat`:

| Neutral or configured value | Native field |
| --- | --- |
| Model of the profile | `model` |
| Messages, in order and with their exact text | `messages` |
| Always `true` | `stream` |
| `max_output_tokens` | `options.num_predict` |
| `temperature`, `seed` | `options.temperature`, `options.seed` |
| `num_ctx` | `options.num_ctx` |
| `think` | `think`, at the top level |

`None` leaves a field out. Zero and `false` are sent. No other field is sent.

**NDJSON parsing.** `read_ndjson` in `inference/protocols/ndjson.py` turns chunks of bytes into JSON objects. It imports only the standard library and knows nothing about Ollama.

1. Only the byte `\n` ends a record. U+0085, U+2028 and U+2029 are text. Chunk boundaries have no meaning, even inside a character.
2. Empty lines and lines with only JSON whitespace are skipped.
3. Every other line must be one JSON object in UTF-8. Other JSON values, invalid UTF-8, a byte order mark, `NaN`, `Infinity` and excessive nesting are errors. So is an object that repeats a key, at any depth, even with equal values: `{"done":false,"done":true}` is ambiguous, and Python would silently keep the last value. Keys are compared after their escapes are resolved.
4. The caller sets the longest permitted line in bytes, without its `\n`. The length is checked before anything is copied, so the parser never copies more than that from a chunk for one record, or keeps more between chunks. The chunk itself was already allocated by its source, so its size is not limited here.
5. The last record may lack its `\n`; see the policy below. Input that ends inside a record is an error.
6. The first violation ends the stream with `NdjsonError`, after every earlier record was delivered. The message is a fixed text, and no original error is attached.
7. Errors and cancellation from the source of the chunks propagate unchanged. Closing that source is up to the caller.

**Policy: a last record without `\n`.** NDJSON expects every record to end with `\n`. The parser nevertheless accepts a last record without it, if it is a complete and valid object, under the same rules and size limit as any other. A JSON object ends with its own closing brace, so a record that was cut off cannot be mistaken for a complete one. Refusing it would discard an answer whose content arrived in full. If the rest is not a valid object, the input ended inside a record, and `NdjsonError` is raised.

Accepting the record says nothing about the answer. The end of the input is never success: the adapter must still find a valid terminal record (03.2B.2).

### Stage 03.2B.2 — Streaming adapter

`OllamaProvider` in `inference/llm/ollama.py` satisfies `InferenceProvider`. The runtime does not construct it, and enabled inference stays refused.

**Construction.** `OllamaProvider(client, profile)` takes a shared `httpx.AsyncClient` and one profile, which holds the model, the endpoint and `OllamaOptions`. It refuses a profile for another adapter, or without a model. It also validates the options again and refuses anything but valid `OllamaOptions`, because copying a profile or its options with `model_copy` skips validation. Only `None` means the defaults.

**Credentials are not supported.** The configuration accepts `api_key_env` for an `ollama_native` profile, but the adapter refuses such a profile, because sending requests without the configured key would hide the problem. This stays so until a way to pass credentials to the adapter is approved and implemented.

**The client's owner** creates and closes it, and decides its policies. The adapter never closes it.

- **Proxies:** the client must be created with `trust_env=False`. Otherwise a proxy from the environment could carry even loopback traffic elsewhere. The adapter cannot check this.
- **Timeouts:** the client's network timeouts apply. They limit each wait for the network, not the whole invocation. Since 03.2B.3, the profile sets the one for reading.
- **Redirects:** never followed, whatever the client's default is.

**Request.** The body is built before `InferenceStarted` is yielded, and sent after it. `Accept-Encoding: identity` asks for an uncompressed response, because decompression could delay text or expand a small chunk into a large one.

**Reading.** Bytes go to `read_ndjson` as HTTPX receives them, without a requested chunk size, because HTTPX would hold text back to fill such chunks. The installed `httpcore` reads at most 64 KiB at a time. A record may have at most 1 MiB. **This is a provisional safety limit**, not derived from real responses.

**Records.** Unknown fields are ignored.

| Condition | Result |
| --- | --- |
| `error` is present | `provider_error` |
| `message` is not an object from the role `assistant` | `invalid_response` |
| `message.thinking` is neither absent, `null` nor text | `invalid_response` |
| `message.tool_calls` is neither absent, `null` nor a list of objects | `invalid_response` |
| `message.tool_calls` is a list with at least one object | `unsupported_response`; no tools are offered. The objects are not examined |
| `message.content` is not text, or holds half of a character | `invalid_response`, before any `TextDelta` for that record |
| `message.thinking` is text, even empty | Dropped; `content` may then be missing |
| `content` is not empty | One `TextDelta` with the exact text, also from the terminal record |
| `done` is `false`, without a reason | The stream goes on |
| `done` is `true`, with the reason `stop` or `length` | The terminal record |
| `done` is `true`, with another reason | `unsupported_response` |
| Any other combination of `done` and `done_reason` | `invalid_response` |

Reading continues to the end of the response. Anything but blank lines after the terminal record is `invalid_response`, and so is an end without a terminal record.

| Native field | Neutral value |
| --- | --- |
| `prompt_eval_count`, `eval_count`, `prompt_eval_cached_count` | `input_tokens`, `output_tokens`, `cached_input_tokens` |
| `total_duration`, `load_duration`, `prompt_eval_duration`, `eval_duration` | `total_seconds`, `load_seconds`, `prompt_seconds`, `generation_seconds`; Ollama reports nanoseconds |

A missing or invalid measurement is unknown. If more input tokens are cached than there are, the cached count is unknown.

**Failures**

| Cause | Code |
| --- | --- |
| HTTP 400, 413, 422 | `invalid_request` |
| HTTP 401, 403 | `authentication_failed` |
| HTTP 404 with Ollama's report of a missing model | `model_not_found` |
| HTTP 404, if reading its body exceeds the read timeout or the deadline | `timeout` |
| Any other HTTP 404 | `provider_error` |
| HTTP 429 | `rate_limited` |
| HTTP 408, 502, 503, 504 | `unavailable` |
| Other statuses from 400 | `provider_error` |
| Other statuses below 400 except 200, including redirects | `unsupported_response` |
| A network timeout of the client | `timeout` |
| Network and proxy errors, and disconnection within a response | `unavailable` |
| Malformed NDJSON | `invalid_response` |

HTTP 404 alone does not show what is missing: a wrong path in `base_url` has the same status. Only for this status, the adapter reads the body and keeps at most 4096 bytes of it. This limits what is retained for the decision, not the size of a chunk that HTTPX has already allocated; reading stops at the chunk that exceeds the limit. The body is parsed by the same rules as a record, so a repeated key makes it unrecognized. The adapter recognizes a JSON object whose `error` is text that begins with `model '<name>' not found`, as recorded in [Teachable Moment 03](../learning/Nexus-Teachable-Moment-03-Streaming-Inference.md); double quotes are accepted too, which is an assumption. A body that is longer, different, malformed or cut off by a lost connection is not recognized. If the service falls silent within the body, the result is `timeout` since 03.2B.3, for the read timeout as for the deadline: the same silence must not have two codes, and `provider_error` would hide that the service stopped answering. Its text is used for this decision only. It is never logged, stored or attached to an error. If Ollama changes the wording, a missing model becomes `provider_error`.

Other error bodies are not read. Other exceptions propagate unchanged, because they indicate a defect.

**Resources.** The response is closed before `InferenceFinished`, and after failure, cancellation or an early stop by the consumer. An error while closing after a failure or cancellation is logged by type and does not replace it.

**Live evidence.** In [EXP-004](../learning/experiments/EXP-004-Live-Ollama-Adapter-and-Normalized-Inference-Performance.md), Kenneth ran the adapter against a local Ollama with `qwen3.5:4b`. Three sequential requests, one cold and two warm, ended with `stop`, text and complete measurements. This supplements the automated tests, which use scripted responses only. It covers the successful path, without truncation, thinking, errors, cancellation or concurrency, and is not part of any automated check. The executed revision was not recorded.

**Limitations until later stages.** Stage 03.2B.3 removed the missing limits on admission, duration and closing.

- The rules follow the recorded responses, which had thinking disabled. Tool calls and errors within a stream are tested with synthetic records only. Thinking and truncation have since been captured and are replayed; see [EXP-005](../learning/experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md).

### Stage 03.2B.3 — Admission, deadlines, cancellation and cleanup

**Status:** accepted on 2026-12-27; see the [closure record](#closure-record-for-032b3). The runtime still does not construct the adapter, and enabled inference stays refused. The neutral contract is unchanged.

**Settings.** They belong to every inference profile, because they are not specific to Ollama:

| Setting | Default | Meaning |
| --- | --- | --- |
| `max_concurrent_generations` | 1 | Active invocations of the provider; see the [concurrency policy](#concurrency-policy) |
| `read_timeout` | 30 seconds | Longest wait for bytes from the service, including its headers and loading a model. Any bytes restart it. Replaces the client's read timeout; the client's other timeouts still apply |
| `overall_timeout` | 120 seconds | The deadline of a whole invocation, counted from its admission, even if data keeps arriving. Not a hard limit for a run: it is noticed only when the provider continues; see [section 6.5](#two-kinds-of-deadlines) |
| `cleanup_timeout` | 5 seconds | Longest time for closing a response |

The adapter validates the profile again, because copying one skips validation, and uses only the validated result. As from environment variables, text such as `"4"` is accepted and converted. The stricter rules for `OllamaOptions` are unchanged. Adapters that do not exist yet must honour these settings when they are built.

**Admission.** The place is taken when iteration begins, before `InferenceStarted`, and given back on every path. On success, the order is: close the response, check the deadline, give the place back, yield `InferenceFinished`.

**Deadline**

- It is a point in time. Each step that waits for the service gets its own timeout, which ends before anything is yielded.
- The clock is also compared before and after each step, because a timeout does not interrupt code that never waits. A record that arrives late is not delivered, and a response that arrives late is closed before `timeout` is raised.
- Time during which the consumer holds an event counts. After the deadline, the next step fails with `timeout`, even if the rest of the answer has already arrived.
- Success requires that the response was closed before the deadline. The deadline does not interrupt closing at the normal end, but the result is then `timeout`.

**Closing**

- The adapter reads `response.stream`: undecoded bytes in chunks as they arrive, as before. Unlike `aiter_raw()`, it does not close the response at its end. HTTPX would mark the response as closed before closing succeeds, and so hide a failure.
- Each explicit close may take `cleanup_timeout`.
- When a step is interrupted, HTTPX's transport closes its connection within that step. This may last until `cleanup_timeout` after the deadline.

| Closing fails after a valid terminal record | Result |
| --- | --- |
| It exceeds its limit, or HTTPX reports a timeout | `timeout` |
| `OSError`, or a network error of HTTPX | `unavailable` |
| Any other exception | Propagates unchanged, as a defect |

No case yields `InferenceFinished`, and no original error is attached to an `InferenceError`. **This also changes stage 03.2B.2:** an `OSError` while sending or reading is now `unavailable`, and a `TimeoutError` is `timeout`, instead of propagating. After another failure, an error while closing is logged by type and does not replace it.

**Cancellation** always propagates, also when it coincides with one of the limits or arrives during cleanup.

**Limitations**

- **A consumer that holds an event is not limited.** The invocation keeps its connection and its place until the consumer continues or closes the generator. With a limit of one, a single stalled consumer blocks the provider. This must be resolved with the question of slow consumers in section 7, before inference is activated.
- **Limits are cooperative.** They cannot interrupt code that blocks the event loop or keeps ignoring cancellation. After an external cancellation or a read timeout, closing inside HTTPX's transport is limited by the deadline, not by `cleanup_timeout`. The installed `httpcore` does not wait for the network there.
- **The deadline is not the longest possible duration.** After it, releasing resources may take up to two more cleanup periods.
- **Interrupted cleanup costs a connection.** HTTPX's pool keeps an entry until its client is closed. The place is free again, and later requests use another connection. If the client has none left, they fail with `timeout`. The adapter never closes the client to recover.
- **The client needs enough connections:** at least `max_concurrent_generations`, and some to spare for the previous point. HTTPX allows 100 by default. With fewer, admitted requests would wait for a connection. The runtime must ensure this in 03.4.
- **To resolve before activation (03.4): repeated interruptions use up the client.** Each one costs another connection. After as many as the client allows, every admitted request waits for the pool timeout and fails with `timeout`, until the client is replaced. The admission limit does not prevent this, because the places are given back. With 100 connections and a transport that does not wait while closing, this is unlikely but not impossible, and Nexus is meant to run for a long time. Whoever owns the client must be able to notice this and replace it without harming active invocations. No recovery is implemented, and 03.2B.3 proposes none.
- **Disconnecting does not prove that Ollama stops generating.** An experiment was inconclusive; see [EXP-007](../learning/experiments/EXP-007-Cancellation-and-Timeout-Recovery.md).
- **Admitted requests may still be generated one after another.** This was observed in one session, with silences of up to 12 s and for an unknown reason; see [EXP-006](../learning/experiments/EXP-006-Admission-Control-and-Concurrent-Generation.md). The wait counts towards the time limits.
- A cold start succeeded with the default `read_timeout`, on one computer with one model, after a reported load of 0.7 s. With 300 ms, 20 attempts in a row timed out. The limit needs room for loading and for waiting at the service; see [EXP-007](../learning/experiments/EXP-007-Cancellation-and-Timeout-Recovery.md). An `overall_timeout` during a real answer was not tested.

**Tests.** `tests/unit/test_ollama_limits.py` moves the clock of the event loop instead of waiting. `tests/integration/test_ollama_http.py` uses HTTPX's real transport and a stub server on loopback. Neither contacts Ollama. [Teachable Moment 05](../learning/Nexus-Teachable-Moment-05-Ollama-Adapter.md#4-stage-032b3--limits-cancellation-and-cleanup) separates these tests from the discoveries that led to the design.

### Concurrency policy

**Approved requirement, 2026-12-27.** It replaces the earlier limit of one concurrent generation for every provider, based on [EXP-002](../learning/experiments/EXP-002-Local-Inference-Concurrency-and-Mixed-Workloads.md). Implemented in 03.2B.3 as `max_concurrent_generations`.

- Each provider has its own limit on concurrent generations. It is configurable and does not change while Nexus runs.
- The default is one, for a service that has not been measured.
- The initial operational setting for the MacBook is four. This is a deployment setting that leaves headroom, not a default and not a measured optimum.
- At the limit, a request is refused immediately with `busy`, before `InferenceStarted`. There is no queue, retry or fallback.
- The slot is released on every path, and before `InferenceFinished`, as section 6.3 requires.
- Deterministic requests do not depend on the limit.
- The limit is local to a provider. Several providers that use one server can together exceed what it can handle; reconsider this before more than one is active.

Where the closure record for 03.2A mentions one concurrent generation, this policy applies.

### Status of the open questions from 03.2A

| Question | Status after 03.2B.3 |
| --- | --- |
| Thinking | Decided. Thinking output is dropped. If it uses up the output limit, the stream ends with `length`, which consumers must not commit |
| Context window | The setting is decided. How a prompt that does not fit is noticed is open, and also affects 03.3 |
| Cleanup | Decided; limited by `cleanup_timeout`, and a cancellation is kept |
| After the terminal record | Further records are refused. The wait for the end is limited by `read_timeout` and `overall_timeout` |
| Evidence on output limits and completion reasons | `stop` and `length` observed in native streams, also when thinking uses up the limit ([EXP-005](../learning/experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md)). Special values of the limit are untested |

Further questions and requirements for the next stages:

- **Record limit (03.2B.4).** The adapter uses 1 MiB provisionally. The largest record captured so far has 322 bytes ([EXP-005](../learning/experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md)), from short answers. The longest record that Ollama sends is still unknown.
- **Configuration of live scripts (from 03.2B.4).** Approved requirement, 2026-12-27: future live inference and capture scripts should consume the existing configuration through `load_settings()`, rather than define their own profile, endpoint or model. The script in EXP-004 predates this and stays as the record of what was run.
- **Escaped Unicode surrogates (03.2B.2).** JSON writes characters such as 😀 as two escapes, `"\ud83d\ude00"`, which the parser joins correctly. One half alone, such as `"\ud83d"`, is also accepted by Python's JSON parser, by `read_ndjson` and by `TextDelta`, but the resulting text cannot be encoded as UTF-8. It would fail only later, outside the adapter, when the text is sent to a client. **Decided and implemented in 03.2B.2:** the adapter refuses such visible text with `invalid_response` before it yields a `TextDelta`. The parser stays unchanged, because only the adapter knows which field holds visible text. The same bytes without an escape are invalid UTF-8 and already refused. No recorded response shows either case.

### Closure record for 03.2B.1

Accepted by Kenneth Pouncey on 2026-12-27, after the final independent review of `189c104aaa32851de6c6efeefae71571e7d19a70`, which had no blocking findings.

| Commit | Content |
| --- | --- |
| `4fc43920efdf0089a412dae78e0b99891b5972da` | Original implementation |
| `a9c81c6d9c638c18531d35769c52274461b92e79` | Corrections from the review: length check before copying, and refusal of repeated keys; the accepted source code |
| `189c104aaa32851de6c6efeefae71571e7d19a70` | [EXP-003](../learning/experiments/EXP-003-Request-Translation-and-NDJSON-Framing.md) and links to it; the reviewed version |

**Implementation validation**, run by Claude on the reviewed version: Ruff lint and format passed, Pyright reported 0 errors and 0 warnings, and 525 standard tests passed, with the existing `audioop` deprecation warning from `wyoming`.

**Independent verification**, as reported by the reviewer. It was targeted; the full test suite was not rerun.

| Subject | Result |
| --- | --- |
| Repeated keys | All 10 rejection cases passed |
| Oversized input | Over six cases, peak additional allocation fell from 8,390,715 bytes to 2,853 bytes |
| Behaviour to preserve | Valid Unicode, fragmented records and complete final objects without a newline remained supported |

**Experiment.** Kenneth ran the script of EXP-003 before and after the corrections. Peak additional allocation fell from 8,390,077 to 1,468 bytes. These figures come from a different probe than the reviewer's.

**Not performed:** browser tests, validation on physical devices, and any request to an inference service.

**Known limitations**

- The code is not used by the application. The tests use synthetic input, not bytes captured from Ollama.
- Escaped surrogates in visible text are not validated until 03.2B.2.
- The parser limits what it copies, not the size of the chunks it receives.
- Options are immutable at runtime, but Pyright does not report assignments to them.

### Closure record for 03.2B.2

Accepted by Kenneth Pouncey on 2026-12-27, following independent review.

| Commit | Content |
| --- | --- |
| `a55f55288cc494752fd1b0c8bd9e3a7b0a6e9188` | Original implementation |
| `c935ba057970ab1d5c5c024c39a7433408c52014` | Corrections from the review; the accepted source code |
| `e7a8572761cc0ea6e3f9f93d19e84c20bf15d7c1` | [EXP-004](../learning/experiments/EXP-004-Live-Ollama-Adapter-and-Normalized-Inference-Performance.md) and links to it; documentation only |

**Validation**, as stated in the acceptance; not rerun for this documentation-only closure: Ruff lint and format passed, Pyright reported 0 errors and 0 warnings, and 693 standard tests passed, with the known `audioop` deprecation warning from `wyoming`.

**Live evidence.** Kenneth ran three successful requests against a local Ollama, documented in EXP-004. They cover the successful path only, and the executed revision was not recorded.

**Not performed:** browser tests and validation on physical devices.

**Known limitations.** Acceptance removes none of them. The limitations listed under stage 03.2B.2, the mandatory requirements for 03.2B.3, the concurrency policy and the open questions above all remain in force. In particular:

- There is no admission limit and no overall deadline, closing has no time limit, and an error at the normal end of a response is not translated (03.2B.3).
- Truncation, thinking, tool calls, failures, cancellation and concurrency have not been observed live through the adapter. The record limit of 1 MiB is provisional (03.2B.4).
- Profiles with `api_key_env` are refused.
- The runtime does not construct the adapter, and enabled inference stays refused (03.4).

### Closure record for 03.2B.3

Accepted by Kenneth Pouncey on 2026-12-27, after completion of the independent review.

| Commit | Content |
| --- | --- |
| `75277f819130e9121fde58c43f37d2651ef04425` | Original implementation |
| `0f371f3debf95bc60e3bc6b0c715059b25d7b792` | Corrections from the review: use of the validated profile, deadline checks after each step, closing of late responses, `timeout` for silence within the body of a 404, and tests that end their tasks; the accepted version |

**Implementation validation**, run by Claude for the corrections and not rerun for this documentation-only closure: Ruff lint and format passed, Pyright reported 0 errors, and 797 standard tests passed, with the known `audioop` deprecation warning from `wyoming`.

**Independent verification**, as reported by the reviewer: an experiment had shown that an operation that never waits could cross its deadline and return successfully. Repeated against the corrected method, this regression experiment passed.

**Not performed:** browser tests, validation on physical devices, and any request to Ollama.

**Requirements before runtime activation.** Acceptance removes none of the limitations listed under stage 03.2B.3. These in particular must be addressed before the runtime activates inference:

- **Stalled consumers.** A consumer that holds an event keeps its place and its connection without limit. With a limit of one, it blocks the provider.
- **Exhaustion of the connection pool.** Each interrupted cleanup costs a connection of the shared client. Once all are used up, every admitted request fails with `timeout` until the client is replaced. There is no recovery.
- **Cooperative cancellation.** Cancellation and time limits cannot stop code that blocks the event loop or keeps ignoring them. After an external cancellation or a read timeout, closing inside HTTPX's transport is limited by the overall deadline only.

The runtime does not construct the adapter, and enabled inference stays refused.

### Closure record for 03.2B.4

Accepted by Kenneth Pouncey on 2026-12-27.

| Commit | Content |
| --- | --- |
| `c88244ecee9ad6e8460b50590153252260f200c0` | Tooling: configuration-driven inference probe, response capture, reviewed promotion of captures, and live experiments, with their tests |
| `65fcb7eb1812b873a0410b5ff1a71c58aab63e74` | [Register of deferred work](../roadmap/deferred-work.md), and the rescheduling of observability |
| `cf6d40c6002461c8390ee51ab78f67359ac65d68` | Five approved fixtures from real responses, and deterministic replay tests |
| `59e6854f21cc30013c206544179783d866f6d03b`, `ce6d01dcf2b275ff4edeaf08572b2de1db085883` | First version of the experiment records, and follow-up investigations |
| `8592d5ed6e2edd97c8e95af3cf31bd4a6704fee1` | Evidence correction: terminal evidence, measurements and corrected analysis of EXP-006 and EXP-007; the accepted version |

The stage changed no production source: `src/` is identical to its baseline, `bbc9b70e4c9914483cbf181c9249eea496ed8b4f`. The tooling is in `scripts/`. It reads the configuration through `load_settings()` and does not start the runtime.

**Fixtures:** `answer`, `truncated`, `thinking`, `thinking-truncated` and `missing-model`, in `tests/fixtures/captures/ollama/`. Each has the exact body bytes, its provenance, and an expected result that was derived without the adapter and approved by Kenneth. The synthetic tests remain.

**Live evidence.** Kenneth ran all requests, against Ollama 0.40.21 with `qwen3.5:4b`.

| Record | Established | Not established |
| --- | --- | --- |
| [EXP-005](../learning/experiments/EXP-005-Thinking-Truncation-and-Captured-Responses.md) | How thinking, truncation and a missing model appear in real responses. Thinking can use up the output limit | A comparison of thinking modes; the longest record that Ollama sends |
| [EXP-006](../learning/experiments/EXP-006-Admission-Control-and-Concurrent-Generation.md) | Admission, immediate refusal and reuse of a place work live. Four admitted requests were generated one after another in one run, and together in a later one | The cause of the serialization |
| [EXP-007](../learning/experiments/EXP-007-Cancellation-and-Timeout-Recovery.md) | A cold start succeeded with the default `read_timeout`. With 0.3 s, 20 attempts in a row timed out. New requests succeeded after a cancellation | Whether Ollama stops computing after a cancellation; recovery on the same client after a timeout |

**Implementation validation**, as reported by Claude and not rerun for this documentation-only closure: Ruff lint and format passed, Pyright reported 0 errors, and 919 standard tests passed, with the known `audioop` deprecation warning from `wyoming`. The figures of EXP-006 and EXP-007 were compared with the terminal evidence again for this closure, without a discrepancy.

**Not performed:** browser tests, validation on physical devices, and an `overall_timeout` during a real answer.

**Known limitations**

- The live evidence comes from one computer, one model and one session. It is not a benchmark.
- The terminal evidence is a consolidated copy, not a direct shell log. The revision of the runs for EXP-006 and EXP-007 was not printed.
- Tool calls, malformed records and errors within a stream are still tested with synthetic records only. The tooling cannot turn an error within a stream into a fixture.
- The record limit of 1 MiB remains provisional.

**Open follow-up issues.** Acceptance resolves none of them. They are scheduled after integration, with telemetry; see the [register](../roadmap/deferred-work.md#follow-up-investigations).

| Issue | Subject |
| --- | --- |
| [#5](https://github.com/kjpou1/hic_svnt_nexus/issues/5) | Intermittent serialization of generations |
| [#6](https://github.com/kjpou1/hic_svnt_nexus/issues/6) | Throughput and upstream computation after a cancellation |
| [#7](https://github.com/kjpou1/hic_svnt_nexus/issues/7) | Recovery on the same client after a timeout |

**Requirements before runtime activation** are unchanged. All those in the [closure record for 03.2B.3](#closure-record-for-032b3) remain in force: stalled consumers, exhaustion of the connection pool, and cooperative cancellation. Issue #7 does not replace the one about the connection pool. The runtime does not construct the adapter, and enabled inference stays refused.

## 6.5 Checkpoint 03.4A — Minimal text integration

**Status:** design approved by Kenneth on 2026-12-27. Implemented in `eb746ad9d786fc4a9bc66648fc92aaeca9c8f48c`, and [demonstrated live](#live-acceptance) by Kenneth. **Accepted by him on 2026-12-28, after independent source-code review**; see the [closure record](#closure-record-for-034a).

A message that matches no phrase is answered by the configured local model, and the answer appears in the browser as it arrives. Decisions: [ADR 0005](../adr/0005-delivery-deadlines-and-connection-isolation.md). Lessons: [Teachable Moment 06](../learning/Nexus-Teachable-Moment-06-From-Model-to-Browser.md).

### Activation

`NexusRuntime` constructs the provider and one shared HTTP client, and closes the client when it stops, after the requests have ended. Such a runtime cannot be started again. It refuses to be created, with a message that quotes no configured value, unless all of this holds:

- the active profile has the adapter `ollama_native`, a model and no `api_key_env`,
- the host of its `base_url` is loopback,
- `backend.host` is loopback. `--lan` and `--port` are applied to the settings first, so the address that is really used is judged.

With inference enabled, requests whose `Host` is not `localhost`, `127.0.0.1`, `[::1]` or `backend.host` get HTTP 400. **The restriction to this computer is temporary**; see [D8](../roadmap/deferred-work.md#d8-inference-beyond-this-computer). With inference disabled, everything behaves as before.

### Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `inference.system_prompt` | A short text | First message of every request |
| `inference.max_output_tokens` | 1024 | Tokens, counted by the service. Not a number of text deltas |
| `inference.max_history_characters` | 4000 | Earlier turns sent with a message; 0 sends none |
| `backend.send_timeout` | 10 s | Longest wait for a client to accept one piece of a streamed response |

The values are engineering policies, not measured optima.

### Execution

1. The router decides first. A match makes no model call. A router or skill that fails does not lead to the model.
2. Without a match and without a provider, the reply is the unsupported one, as before.
3. Otherwise the engine builds the request, calls the provider once and reports `model_started` and `answer_delta` events.
4. It reads the stream to its end and checks the whole sequence, as [section 6.3](#what-a-consumer-must-do) requires.
5. It commits only an answer with the reason `stop` and visible text other than whitespace, after the provider has cleaned up. The text is kept exactly.

| Event | Fields besides `run_id` | Meaning |
| --- | --- | --- |
| `model_started` | `provider`, `model` | As configured, not as reported by the service |
| `answer_delta` | `text` | A piece of a provisional answer. `run_completed` holds the one that counts |

| `run_failed` code | Cause |
| --- | --- |
| `model_busy` | `busy`, `rate_limited` |
| `timeout` | `timeout` |
| `model_unavailable` | `unavailable`, `model_not_found`, `authentication_failed` |
| `answer_truncated` | The reason `length` |
| `model_failed` | Any other inference error, an invalid sequence, no visible text, or a cancellation inside the provider |

The provider's refusal arrives after the run has started. `model_busy` is therefore a failed run with HTTP 200, while a busy *conversation* is an HTTP 409.

### Context

The request has the system prompt, the selected history and the current message. The selection goes back from the latest turn, takes whole turns only, and ends at the first that does not fit. The current message is never shortened. Each committed turn now records its outcome, and `unsupported` turns are left out. Turns answered by skills are included.

Characters only approximate tokens. Whether a prompt fits into `num_ctx` is not checked, and Ollama may shorten it silently. This question stays open.

**Context retention is limited, and Kenneth observed this live** (reported on 2026-12-28; see [live acceptance](#live-acceptance)). The cause was not established. The first mechanism below is a plausible explanation for the later loss of all facts. Each follows from the code; the first two were confirmed with the engine and a scripted provider on 2026-12-28.

| Mechanism | Effect |
| --- | --- |
| The selection ends at the first turn that does not fit | **One long answer can remove all earlier turns, and itself.** After an answer of 3990 characters, the next request had no history at all |
| Truncated, failed and stopped answers are not committed | The user's message is lost with the answer, although both stay visible in the browser |
| 4000 characters of history | Facts from early in a conversation are forgotten without notice: of ten turns with 1000 characters each, four are sent |
| The limit counts characters, and `num_ctx` counts tokens | A prompt may exceed the window, more easily in languages that need more tokens for each character |
| A small model | It may ignore or misread what it was sent |
| Conversations are in memory only | A restart of Nexus, or reloading the page, starts anew |

The browser does not show which turns were sent. Investigating this, and choosing better limits, is deferred to enhanced context management; see [D2](../roadmap/deferred-work.md#d2-advanced-context-management). The values stay unchanged until then.

### Two kinds of deadlines

| | Inference deadlines | Delivery deadline |
| --- | --- | --- |
| Settings | `read_timeout`, `overall_timeout` | `send_timeout` |
| Limits | The service | The client |
| At its end | `run_failed` with `timeout` | The response is abandoned, and a warning logged |

The engine adds no limit of its own. **`overall_timeout` does not limit a run from end to end:** while a client holds an event, the provider cannot notice it. Such a run ends after its delivery deadline, plus cleanup.

| Delivery fails | Result |
| --- | --- |
| Before the commit | The run is cancelled, and nothing is saved |
| After the commit | The turn stays. Only the last event is lost |

### Measurements

One log line for each model call, at the level INFO. It has no text of the conversation. Unknown values are `unknown`, never zero.

- **Measured by Nexus:** `result`, `first_text_s`, `elapsed_s`, `delivery_s` (the part of it during which the consumer held an event) and `text_deltas`.
- **Reported by the service**, once its terminal record has arrived, even if the stream then proves invalid: input, cached and output tokens, and its own durations.

This is the minimum for 03.4A. It does not replace stage 03.2B.5, whose [first checkpoint](#66-checkpoint-032b5a--request-records) changed where these lines come from.

### Requirements before activation

| Requirement | Solution | Evidence |
| --- | --- | --- |
| Stalled consumers | Delivery deadline | Reproduced with a prototype and with the integrated engine: [EXP-008](../learning/experiments/EXP-008-HTTP-Backpressure-and-Stalled-Consumers.md); `test_inference_api.py` |
| Exhaustion of the connection pool | A separate pool for each exchange. **Replaces** the requirement to notice exhaustion and replace the client | EXP-008; `test_inference_client.py` |
| Cooperative cancellation | Every wait has a limit, each level closes the one below, and the client outlives the requests | Tests for each phase; the limits of the approach remain |

### Known limitations

- The socket of a stalled client stays open until the client goes away.
- Clients that read very slowly may lose large answers.
- Code that blocks the event loop, or keeps ignoring cancellation, cannot be interrupted.
- A model may repeat outdated answers of skills from the history, such as an earlier time.
- Usage of failed calls is lost, except after a valid end.
- Context retention is limited; see [Context](#context). Nothing tells the user when earlier turns are left out.
- Answers are shown as plain text, so Markdown from a model appears unformatted.
- Issues #5, #6 and #7 are unchanged.

### Live acceptance

Kenneth used the integrated application with Ollama through the frontend, and reported the results on 2026-12-28. Claude did not contact Ollama and did not see the session.

| Kind of evidence | What it covers |
| --- | --- |
| **Observed live**, reported by Kenneth | Answers from live Ollama appear in the frontend; successful interactions in English, Italian and Spanish; follow-ups that use the conversation; corrections understood from the context; limits of context retention |
| **Verified automatically**, with scripted services | Exact order of events, commit boundary, failures, stalled and slow clients, cancellation, separate connections, activation rules, history selection, three browser engines |
| **Not tested** | See the closure record |

The conversation about an imaginary donkey, as reported:

| Step | Observed |
| --- | --- |
| Kenneth gave a name, a location, and the donkey's name and colour | Nexus retained all of them |
| Kenneth corrected the donkey's name from Giuseppe to Leonardo | Nexus used the new name and kept the original colour |
| Nexus told a long story in Italian | It called the donkey **Bruno** instead of Leonardo |
| Kenneth asked for a longer version | Nexus indicated that it lacked information about Kenneth and the donkey |

**The cause was not established.** The last step fits the history selection: a long story can remove itself and all earlier turns from the next request. The wrong name appeared *in* the story, so that explanation applies to it only if earlier turns were already missing from that request. Otherwise the model did not use what it was sent. The log would not show the difference, because it does not record how much history was sent.

The live result is a functional acceptance, not an evaluation: exact prompts, answers, timings and the revision used were not recorded. The local configuration, read on 2026-12-28, names `qwen3.5:4b` with `think = false`, `num_ctx = 4096` and four concurrent generations, and leaves the settings of this checkpoint at their defaults. Quality in each language and recall belong to the evaluation of 03.6.

### Closure record for 03.4A

Accepted by Kenneth Pouncey on 2026-12-28 for the initial local text integration, after independent source-code review. **03.4 and 03.5 are closed with it.**

| Checkpoint | Documented criterion | Evidence |
| --- | --- | --- |
| 03.4 | Optional fallback; no model calls for deterministic requests | `test_generation.py`, `test_inference_api.py` |
| 03.4 | Lifecycle events, checks of the whole stream, accepted answers, commits | `test_generation.py` |
| 03.4 | Deadlines, slow consumers, cancellation, ownership | `test_generation.py`, `test_inference_api.py`, EXP-008 |
| 03.4 | The client has enough connections | `test_inference_client.py`; solved by separate pools (ADR 0005) |
| 03.5 | Provisional text, terminal results, failures, stop | `tests/frontend/test_chat.py`, in three browsers |

All these criteria are met. The remaining criteria of section 8 belong to the milestone.

| Item | Result |
| --- | --- |
| Implementation | `eb746ad9d786fc4a9bc66648fc92aaeca9c8f48c`, on `07f13e69353441eb63088d310c6a0f8ae52db780` |
| Self-review by Claude, who wrote the code, 2026-12-28 | No blocking finding. **Not an independent review** |
| Independent source-code review, 2026-12-28 | ChatGPT, of `07f13e6..eb746ad`: no blocking finding within the reviewed scope; two others, below |
| Standard checks, 2026-12-28 | Ruff lint and format passed; Pyright 0 errors; 1020 tests passed, with the known `audioop` deprecation warning from `wyoming` |
| Browser tests, 2026-12-28 | 186 passed on Chromium, Firefox and WebKit; their type check reported 0 errors |
| Live use with Ollama | Carried out and reported by Kenneth; see above |

**Independent review**, as reported by Kenneth. ChatGPT read the committed source on GitHub: integration, configuration, runtime ownership, engine, generation policy, delivery deadlines, connection isolation, frontend and relevant regression tests. **It was a static review:** the reviewer did not run the tests, change files or contact Ollama. The later changes, for this closure, are documentation only and were not part of it.

**Not tested**

- Physical devices together with inference. Section 8 requires this before the milestone is accepted.
- Stalled clients, saturation, timeouts and cancellation in the integrated application with a real model.
- A Raspberry Pi, Linux, other networks, phones, the Safari application and screen readers.
- Prompts that exceed `num_ctx`, and long conversations measured systematically.

**Findings that do not block**

- *Independent review:* the log line may contain usage and timings from a stream that proves invalid after its terminal record. Its `result` may also be `stop` although the run fails, such as for an answer of whitespace. Completion by the provider and acceptance by the run must be distinguished in 03.2B.5; see [D1](../roadmap/deferred-work.md#d1-observability-and-langsmith).
- *Independent review:* two tests start tasks without the supervision that other tests use; see [T1](../roadmap/deferred-work.md#test-maintenance).
- *Self-review:* If discarding a connection fails or exceeds its limit of 1 s, its transport is kept until Nexus stops. Repeated failures of this kind would slowly use memory. They were only produced artificially.
- The limits of context retention above.

**Still open:** telemetry (03.2B.5), issues #5, #6 and #7, and everything in the [register](../roadmap/deferred-work.md). Work on telemetry has not started.

## 6.6 Checkpoint 03.2B.5A — Request records

Accepted on 2026-12-28; see its [closure record](#closure-record-for-032b5a). The first part of stage 03.2B.5: one local instrumentation, without a new dependency or an external service. Storing records is [checkpoint B](#67-checkpoint-032b5b--stored-records). Sending them to LangSmith is [checkpoint C](#68-checkpoint-032b5c--export-to-langsmith).

**One record for each request.** `AgentEngine` accepts an optional `observer`, a function that receives a `RunRecord` or a `RefusedRequest` when the request has ended. The types are in `harness/records.py`. The runtime passes `log_record` from `observability/log.py`, which writes the operational log. Run events, the HTTP API, the provider contract and the commit boundary are unchanged.

### Ownership

| Part | Created and finished by | Handed on |
| --- | --- | --- |
| Run | `open_run()`, from the claim of the conversation until everything is released | To the observer |
| Routing, skill | `_execute()` | In the run's recording |
| Model call | `ModelCall.events()`, when it ends in any way | Collected by `_execute()` |

The recording and its clock are passed as arguments. A `ContextVar` would not do: with a client that stops reading, the run begins in one task and is closed by another, where resetting the variable raises `ValueError`. This was reproduced with the real engine on 2026-12-28.

The observer runs in the event loop and must not block. An error that it raises is logged, and changes neither the result nor a cancellation. Without an observer, the engine writes no summaries; it still logs failures.

### Three facts that are kept apart

| Request | Run: `outcome` | `failure` | Model call: `outcome` | `reported` | Verified |
| --- | --- | --- | --- | --- | --- |
| Success | `completed` | none | `completed` | `stop` | Yes |
| Truncated answer | `failed` | `answer_truncated` | `completed` | `length` | Yes |
| Answer of whitespace | `failed` | `model_failed` | `completed` | `stop` | Yes |
| Error of the provider, such as a timeout | `failed` | its code | its code | none | No |
| Refused by the provider | `failed` | `model_busy` | `busy`, without provider and model | none | No |
| Invalid after its terminal record | `failed` | its code | its code | present | **No** |
| Cancelled | `cancelled` | none | `cancelled` | none, or present if cancelled during cleanup | No |
| Events never read | `cancelled` | none | no model call | | |
| Refused by the engine | `RefusedRequest` with its reason; there is no run | | | | |

**Verified usage.** Everything the service claims is under `reported`. `report_verified` is true only if the stream also ended as the protocol requires. Measurements of usage must read `verified_usage`, which is `None` otherwise. In the log, unverified values have names of their own, such as `unverified_output_tokens`. A truncated answer counts as verified, because the service completed the stream and reported the work; to count successful runs only, look at the run's `outcome` as well. Verified does not mean that the service counted correctly.

**Consumed, sent and received are different.** `terminal_event_consumed` says that the consumer asked for more after the last event. Nothing records whether the event was *sent*: Uvicorn discards data for a client that has left, without an error. Nothing can record whether a browser *received* it.

### Times

- One wall-clock time for each run, `started_at`. Everything else is a monotonic duration or an offset from it, so overlapping runs can be compared.
- `first_text_seconds` ends when text arrives in Nexus. It includes `delivery_before_first_text_seconds`, because the client receives `model_started` before the service is contacted.
- `conversation_held_seconds` ends when the conversation is free. `seconds` also includes delivery of the last event and cleanup.
- Throughput is not recorded. Calculate it from verified output tokens and the generation time of the service. Those tokens may include some that are not visible.
- `history_turns`, `history_turns_sent` and `history_characters_sent` show what the model was given.

### Changes to the log

- The logger is `hic_svnt_nexus.observability.log`. Both lines are written when the request has ended, and the duration of a run now starts when its conversation is claimed.
- Without a report from the service, its values are left out, as before.
- Refused requests have a line: `Request refused: conversation_busy`.

### Limitations

- `cancelled` does not say why: a client that left, a stalled client and a shutdown look the same. The warning about a stalled client does not name the run.
- A request that FastAPI rejects never reaches the engine and is not recorded, such as one without `text`.
- Nothing is recorded before the request has ended. If the process dies, its record is lost.
- The log shows only part of a record. History, offsets and `terminal_event_consumed` appear only in [stored records](#67-checkpoint-032b5b--stored-records).
- Usage is unknown for calls that end without a terminal record. The service may still have done work.
- The admission place and the connection are not measured by themselves. By contract, both are released when the model call ends. Whether Ollama has stopped computing is unknown.
- None of this establishes the causes of issues #5, #6 and #7.

### Evidence

`test_generation.py`, `test_engine.py` and `test_observability_log.py` cover every row above, overlapping runs, failing observers and the absence of conversation text. `test_inference_api.py` covers stalled clients over real sockets. Services are scripted; no model was contacted.

### Closure record for 03.2B.5A

Closed on 2026-12-28, on Kenneth Pouncey's instruction, after independent review of `dfe81d8e971216d94068dc70f841ea1362d0568b` and validation of the correction below.

**Finding of the review**, as reported by Kenneth: the recording of a run was created after its conversation had been claimed, but before the block that releases it. An error in between would have kept the conversation busy until Nexus stopped.

**Correction:** the recording is created inside that block. Such a request fails, releases its conversation and has no record. `test_conversation_is_released_if_recording_cannot_begin` fails with the reviewed code and passes with the correction.

| Check, 2026-12-28 | Result |
| --- | --- |
| Ruff lint and format, Pyright | No findings |
| Standard tests with the correction, before 03.2B.5B was begun | 1045 passed, with the known `audioop` warning |
| Live use with Ollama, by Kenneth, before the correction | Ten requests; see [Teachable Moment 07](../learning/Nexus-Teachable-Moment-07-Observability.md) |
| Browser tests, physical devices | Not run for this checkpoint |

The limitations above remain.

## 6.7 Checkpoint 03.2B.5B — Stored records

Implemented on 2026-12-28, [reviewed independently and corrected](#independent-review-of-032b5b-and-032b5c), and [accepted](#closure-record-for-032b5b-and-032b5c) on the same day. It stores the records of section 6.6, whose types are unchanged. There is no new dependency.

```toml
[observability.jsonl]
enabled = false                 # the default
path = "data/requests.jsonl"    # relative to where Nexus is started
max_bytes = 5000000             # for each file; at least 10000
max_files = 4                   # including the current one; at least 2
```

### Form

One JSON object per line, in the order in which requests end. `data/` is ignored by Git. New files can be read by their owner only.

| Field | Meaning |
| --- | --- |
| `schema_version` | 1. It changes when a field changes its meaning or disappears; new fields may be added without that |
| `kind` | `run` or `refused_request` |
| `recorded_at` | When the record was handed over, in UTC |
| `started_at`, or `refused_at` | When the run began, or the request was refused, in UTC |
| `measured_by_nexus` | For the run and for the model call: what Nexus measured. Since Milestone 06, `route` also has the `outcome` and the `attempts`: which routers were asked, what each found, and why the chain [went on or stopped](milestone-06-routing-design.md#6-composition-and-records). Since [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md), an attempt also has the skills that were `offered` and the `reason` why an answer was not accepted, and `interrupted_model_calls` has the calls of routing that never returned |
| `call_id`, `purpose`, `prompt`, `answer_schema` | For each model call since Milestone 06: its identifier, what it was for, and the fingerprints of its prompt and its schema. Never their text |
| `model_call.reported_by_service` | What the service claimed; `null` if its last record never arrived |
| `verified`, `verified_usage`, `unverified_usage` | Only one of the two usages is ever present, so unverified counts cannot be added up by mistake. `verified` applies to `timings` too |

`null` means unknown or not applicable, never zero.

### What cannot enter a record

The types of Python are not enforced when the program runs, so a defective provider could deliver any text as a name or reason. Every value is therefore checked before it is stored:

| Value | Accepted | Otherwise |
| --- | --- | --- |
| Outcomes, failures, reasons | The words that the contracts define | `unrecognized` |
| Provider, model, skill | The names of the active profile and of the registered skills | `unrecognized` |
| Identifiers of runs and conversations | 32 hexadecimal digits, as Nexus generates them | `unrecognized` |
| Identifier of the client | Lowercase letters, digits, `-` and `_`, up to 64. It is set by the code of an adapter, never taken from a message | `unrecognized` |
| Numbers | Finite, not negative, at most 2^53 | `null` |

### Storage

- **Nobody waits for the disk.** Files have no asynchronous interface, so one thread writes. The event loop only builds the line and puts it into a queue of at most 1000. This is the justified use of a thread that `AGENTS.md` asks for.
- **Why not `RotatingFileHandler`,** as first proposed: it buffers, so a line that failed could still appear later, and Python flushes it at exit, which could wait for a disk that does not answer.
- **Bounded.** Before a file would exceed `max_bytes`, it is renamed, and the oldest is replaced. At most `max_bytes * max_files` are used. A line larger than `max_bytes` is refused before anything is changed, and counted as lost. There is no limit by age.
- **Failures stay here.** Records that cannot be written or do not fit into the queue are lost. The log says so once, when it begins, and how many when it ends. A later record tries again, and creates a missing directory or file.
- **Damaged lines.** A partly written line is removed. If a crash leaves one, the next record starts on a new line, so only that one is unreadable.
- **Shutdown** stores what is waiting, for at most 2 s. The thread is a daemon, so it cannot keep Nexus from ending. A blocked thread is not interrupted. It ends by itself after the disk answers again and the waiting lines are written, even if the queue was full at the time limit.

### Limitations

- Records are not forced onto the disk. A crash of Nexus loses those in the queue, and a power failure may lose more.
- A run that ends after storage has stopped is not stored. This can happen to runs that are still being cancelled during a shutdown.
- Only one process may write to a file. This is not checked.
- Reducing `max_files` does not delete older files.
- The conversation's identifier connects its records, so the file shows when and how much somebody used Nexus, although not what was said.
- The operational log does not have these checks: with a defective provider, it could show a name that the provider invented.
- The [activity view](#69-checkpoint-032b5d--local-activity-view) reads the files. Comparing and evaluating records over longer periods is later work.

### Evidence

`test_observability_jsonl.py` covers the form, defective providers through the real engine, rotation, damaged lines, failing and recovering storage, and a disk that does not answer. `test_inference_api.py` covers the running application: one line for each request, an unusable disk, and nothing stored by default. Services are scripted; no model was contacted.

## 6.8 Checkpoint 03.2B.5C — Export to LangSmith

Implemented on 2026-12-28, [reviewed independently and corrected](#independent-review-of-032b5b-and-032b5c), and [accepted](#closure-record-for-032b5b-and-032b5c) on the same day. Kenneth carried out the [acceptance demonstration](#acceptance-demonstration) successfully on the same day. The decisions are in [ADR 0006](../adr/0006-optional-export-to-langsmith.md).

```toml
[observability.langsmith]
enabled = false                     # the default
api_key_env = "LANGSMITH_API_KEY"   # the name of the variable, in the environment or .env
agent_id = "hic-svnt-nexus"         # as registered in LangSmith
environment = "local"               # or development, staging, production
```

It is independent of `[observability.jsonl]`: either, both or none may be enabled. Install the SDK with `uv sync --extra langsmith`.

### What is sent

The input is the line that the file would get, so the table in section 6.7 on what cannot enter a record applies here too.

| Trace | Content |
| --- | --- |
| `request` | One for each run. Its identifier is the `run_id` of the file and the log, written with hyphens. Start, duration, outcome, and all measurements of the run |
| `route` | Child: the search for a skill, with its outcome and attempts |
| The skill's name | Child, if a skill was used |
| The model's name | Child, if a model was called: duration, time to first text, outcome, and what the service reported |
| `refused request` | A request that did not become a run, with the reason |

- **Conversations:** `thread_id` is the conversation's identifier, so LangSmith can show the requests of one conversation together.
- **Tokens:** only verified usage goes into the field that LangSmith adds up, and only if both counts are known. Unverified usage is visible in the details of the model call, under that name.
- **Inputs and outputs** are always empty. There is no setting that adds text.
- **Costs:** none are sent. LangSmith may estimate some if it knows a model by that name.

### Protection

- The address is the European service, fixed in the code. Redirects are refused, because they would take the key along. Proxies named by the environment are not used.
- Only keys that begin with `lsv2_tr_` are accepted. They can submit traces, but not read them.
- The environment variables of the SDK cannot change the destination, the sampling or the content. Its description of the computer is left out.

### Failures

- The export has its own queue of at most 1000 records and its own thread, so it delays neither requests nor the file.
- The SDK makes up to three attempts for a record. What cannot be sent is lost, not kept for later. The log says so once, and when it works again.
- Shutdown takes at most 5 s for what is waiting; the file's 2 s run at the same time.
- Without a key or the package, Nexus starts, and the log says why nothing is sent.

### Isolation of the tests

`tests/conftest.py` applies to every test, including the browser tests:

- Connections and name lookups for other computers are refused inside the test process, and also fail the test afterwards. Browsers are separate processes, which this does not cover; their tests use no export.
- Variables beginning with `NEXUS_`, `LANGSMITH_` and `LANGCHAIN_` are removed.
- The working directory is a temporary one, so `data/requests.jsonl` and `.env` of the project are out of reach.
- The pytest plugin that the SDK installs is not loaded.

A test activates the export with a well-formed key and the real address, and expects the attempt to be stopped.

### Acceptance demonstration

One complete request, followed by four that overlap, shown in LangSmith. It needs an account in the EU region and is for a person to carry out. The [evidence](#evidence-for-032b5c) follows below.

1. In LangSmith, choose *Connect an existing agent* and give it the ID `hic-svnt-nexus`. A tracing-only key cannot do this.
2. Under *Settings > API Keys*, create a key of the kind *Tracing Only*, for one workspace. Put it into `.env` as `LANGSMITH_API_KEY=…`.
3. The active profile needs `max_concurrent_generations = 4`; with less, some of the four are refused. Then start Nexus with a separate file, so that the demonstration does not mix with everyday records:

   ```bash
   NEXUS_OBSERVABILITY__LANGSMITH__ENABLED=true \
   NEXUS_OBSERVABILITY__JSONL__PATH=data/langsmith-demo.jsonl \
   uv run --extra langsmith nexus serve --port 8001
   ```

4. In another terminal: `uv run python scripts/langsmith_demo.py`. It prints five identifiers.
5. In LangSmith, open the agent's traces in the environment *Local*. Expect five traces with these identifiers, each with `route` and the model as children. The four model calls overlap. If Ollama answers them one after the other, their times to first text grow; that is the service's queue, and not an error of the export.

### Limitations

- The real service has received five successful runs without a skill. Traces of failures, refusals and skills have only reached the fake service.
- `thread_id` makes the requests of a conversation linkable, in LangSmith and with local data. The records are pseudonymous, not anonymous; see [ADR 0006](../adr/0006-optional-export-to-langsmith.md).
- A record is lost if the service is unreachable, but remains in the file if that is enabled. There is no later transfer.
- One record is sent at a time. If they arrive faster for long, the queue fills and records are lost.
- Skills have no outcome of their own; the record does not hold one. `route` has one since Milestone 06.
- In a network that requires a proxy, nothing can be exported. Certificates named by `REQUESTS_CA_BUNDLE` or `CURL_CA_BUNDLE` are not used either, because the SDK's HTTP library treats them like the proxy settings.

### Evidence for 03.2B.5C

**Live, 2026-12-28.** Kenneth ran the demonstration with `qwen3.5:9b` on local Ollama. It was an integration demonstration, not a controlled performance benchmark.

| Request | Run | Duration | Outcome |
| --- | --- | ---: | --- |
| Single | `0c84be28` | 3.789 s | Completed |
| Parallel 1 | `6b6d9809` | 4.045 s | Completed |
| Parallel 2 | `a6511e25` | 4.166 s | Completed |
| Parallel 3 | `fe113bf9` | 3.918 s | Completed |
| Parallel 4 | `2dbcc1d8` | 4.137 s | Completed |

| Claim | Source |
| --- | --- |
| The four parallel runs began within 9.419 ms, were over within 4.173 s, and were all active for 3.916 s | Calculated from the stored records |
| All usage is verified: 420 input tokens, 316 of them cached, and 550 output tokens | Stored records |
| All five run identifiers printed by the demonstration match the records | Kenneth's report |
| LangSmith shows five successful traces, no failures, and five calls of the model | [Overview](../learning/images/TM07-langsmith-overview.webp) and [list](../learning/images/TM07-langsmith-traces.webp) |
| One request has routing and the model call as children, and no inputs and outputs. Its latency and tokens, including cached ones, equal the stored record of Parallel 4 | [Detail](../learning/images/TM07-langsmith-trace-detail.webp) |

**This shows overlapping execution in the harness, not simultaneous computation on the GPU,** which was not measured. The records stay in `data/`, outside Git. [Teachable Moment 07](../learning/Nexus-Teachable-Moment-07-Observability.md#9-a-second-session-five-traces-in-langsmith) has the calculation.

**Automated, with a fake service on this computer.** Only these tests cover empty inputs and outputs in every part of a trace, defective providers, unverified usage, failures, refused requests, skills, redirects, rejected keys, and a service that does not answer.

| Check, 2026-12-28 | Result |
| --- | --- |
| Ruff lint and format, Pyright | No findings |
| Standard tests, before the independent review | 1095 passed. Two warnings: the known one about `audioop`, and one that a test provokes with contradictory variables |
| Browser tests, with checkpoints A, B and C together | 186 passed on Chromium, Firefox and WebKit |
| Tests with export and storage enabled in the environment, and a well-formed key | 1095 passed; the files in `data/` were unchanged |
| Physical devices | Not run |
| Independent source-code review of B and C | Three findings, corrected; see [below](#independent-review-of-032b5b-and-032b5c) |

### Independent review of 03.2B.5B and 03.2B.5C

ChatGPT reviewed the source code of `feature/observability` up to `0de173238ef35fd24995ca3fa7bb5be8ee64d1f0` on 2026-12-28, as reported by Kenneth. **The review was static:** the reviewer ran no tests and contacted no external service. It found the architecture sound, and three points to correct before closure:

| Finding | Correction | Evidence |
| --- | --- | --- |
| **P2, writer lifecycle.** If the queue was still full at the time limit of the shutdown, no end was queued. After the destination recovered, the thread emptied the queue and then waited forever | The shutdown also sets a signal, which the thread notices after the last line. The time limit is unchanged, and a blocked operation is not interrupted | `test_writer_ends_after_a_blocked_sink_returns`, and one for a destination that returns just after the limit |
| **P2, isolation of the network.** The HTTP session followed proxies named by the environment. A proxy on this computer could have forwarded traces past the isolation of the tests | The session ignores the environment | Two tests with a fake local proxy, one of them with the real address. With the reviewed code, that proxy received `CONNECT` for the European service |
| **P3, bounds of the storage.** A line larger than `max_bytes` was written anyway, after a rotation | It is refused before any file is touched, counted and logged | Tests with a missing, an existing and a damaged file, and through the writer |

The tests for the three findings failed with the reviewed code and pass with the corrections. The test for a destination that returns just after the limit was added with the correction, and fails if that part of it is removed.

| Check with the corrections, 2026-12-28 | Result |
| --- | --- |
| Ruff lint and format, Pyright | No findings |
| Standard tests | 1103 passed, with the two known warnings |
| Browser tests | 186 passed on Chromium, Firefox and WebKit |
| Live demonstration | Not repeated. It was carried out before the corrections |

### Closure record for 03.2B.5B and 03.2B.5C

Kenneth Pouncey accepted both checkpoints on 2026-12-28, including the three corrections in `dc1911cf912b53095fe3c69f0c89583be1283987`. [ADR 0006](../adr/0006-optional-export-to-langsmith.md) is accepted with them.

- **Basis:** the live demonstration, the independent static source-code review by ChatGPT, and the validation of the corrections above. The corrections themselves were not reviewed independently.
- **Limitations:** those of sections 6.7 and 6.8 remain.
- **Merge:** Kenneth decided that stage 03.2B.5 is merged into `main` as a whole, after the acceptance of checkpoint D; see its [closure record](#closure-record-for-032b5d).

## 6.9 Checkpoint 03.2B.5D — Local Activity View

Implemented on 2026-12-28 after Kenneth approved the design. Kenneth approved the visual design and functionality of the page on the same day. It was [reviewed independently and corrected](#independent-review-of-032b5d). Kenneth accepted the checkpoint, also on 2026-12-28; see the [closure record](#closure-record-for-032b5d). A page of the frontend shows recent requests from the files of [section 6.7](#67-checkpoint-032b5b--stored-records). It needs neither LangSmith nor the internet, and adds no dependency. The form of the records, the writer and the harness are unchanged.

### API

`GET /api/activity` is the only endpoint, and only reads.

| Parameter | Values | Applies to |
| --- | --- | --- |
| `period` | `1h`, `24h` (default), `7d`, `all`; by the start of the request | Summary and list |
| `from`, `to` | Times with a time zone; both narrow the period further, by the start of the request. The page sends them with `all` for *Custom* | Summary and list |
| `model` | A name; empty for requests without a model | Summary and list |
| `client` | `http` for a browser, or the name of a device. Since checkpoint 07.5 of Milestone 07 | Summary and list |
| `outcome` | `completed`, `failed`, `cancelled`, `refused` | List only: a completion rate among failures would mean nothing |
| `run` | The identifier of a run, or how it begins | List only |

| Field | Content |
| --- | --- |
| `storage` | `ok`, `empty`, `damaged` (there are lines, but no readable record), `disabled` or `unavailable` |
| `summary` | Counts, averages and token totals, each with the number of requests or calls behind it |
| `coverage` | What was read, as opposed to what was asked for; see below |
| `models`, `clients` | All names in the records that were read |
| `matching`, `requests` | How many match, and the newest 200 of them, each with its `group` |

- **Unknown is never zero.** A total or average without any known value is `null`.
- **Since checkpoint 07.4 of Milestone 07,** a request also has `response`, `conversation_held_seconds`, `delivery_seconds` and `delivery_before_first_text_seconds`. They were stored before, and not passed on. See [what they mean](milestone-07-execution-architecture.md#c3-data-for-the-page-g6-g7-g8).
- **Tokens** come only from verified usage. The page shows for each count how many calls it is based on, because these need not be the same calls. The cache hit rate uses only calls that reported both input and cached input.
- **Completion rate:** completed requests among all, including cancelled and refused ones. Decided by Kenneth.
- **First answer text** in the summary and the table counts from the start of the request, so it includes routing, and only for answered runs: [definition](milestone-09-calls-in-activity.md#first-text). The record counts from the start of the model call.
- **Groups:** a group ends when nothing has been running for 30 s. What counts is the end of the longest request so far, not the distance between two starts. Refused requests never ran, so they are shown in a group but do not keep it open; during inactivity, they form groups of their own. Groups are formed before filtering, so a filter does not divide them.

### Reading

- At most 2000 records, 4 MB and 64 files, newest first. All files are opened before any is read, and recognized by their identity, so a rotation meanwhile neither repeats nor loses records.
- Damaged lines are skipped and counted. Numbers outside the bounds of the writer, and more cached than total input, count as damage. A last line without an end is ignored, because it may still be being written.
- **One thread at most.** It is a daemon, like the writer's. Everyone who asks meanwhile shares its result, for at most 2 s. If the disk does not answer, they are told `unavailable`, and no further thread begins until this one has ended.
- **Coverage:** `limited` says that older records exist which were not read, `complete_from` from when on nothing is missing, and `covers_period` whether the selected period is complete all the same. The page shows the selected period and the data that was read separately, and warns if the period is incomplete.

### Access and privacy

- Both the address of the client and the name in `Host` must belong to this computer; otherwise the answer is 403. This holds with `--lan` and without inference, too. The check of the name keeps a website from reading the answer through a name of its own.
- Only named fields are read from a line. The conversation's identifier, paths and unknown fields are dropped while reading.

### Page

Summary, filters, timeline, sortable table, and details beside them, or above them on small screens. It asks every 5 s while it is visible. The selection survives a refresh, even if the request leaves the list. If a refresh fails, the last data stays and is marked.

The timeline shows one group at a time, because a request of 4 s would be invisible in 24 hours. The details keep what Nexus measured apart from what the provider reported. Since Milestone 06, they also show [how the request was routed](milestone-06-routing-design.md#6-composition-and-records). Reported durations have no position in time, because the provider does not say when each began. Since checkpoint 07.5 of Milestone 07, all of this is in the view *Diagnostics*, and *Execution* has [a flowchart of what happened](milestone-07-execution-architecture.md#c4-three-views-of-a-request). Another stage, such as speech recognition, would be an entry in `STAGES` in `js/activity/detail.js`, once records hold it.

The scripts of the frontend are now in one folder for each page, and `shared/`, as Kenneth asked during the implementation.

### Limitations

- A request appears after it has ended. One that is running is not visible.
- Storage is off by default, and the page is empty without it. The page explains how to enable it.
- Requests before `complete_from`, and records whose file was replaced, are missing from all numbers.
- A program on this computer can read the API, as it could read the file. A proxy on this computer that rewrites `Host` and hides the client's address would defeat the check.
- In a container, requests from its host may come from another address, and are then refused.
- Overlap shows that Nexus had several requests open, not simultaneous computation on the GPU.

### Evidence for 03.2B.5D

`test_activity.py` in `tests/unit` covers reading, limits, rotation, totals, groups and a blocked disk; `test_activity_api.py` covers access and the running application; `tests/frontend/test_activity.py` covers the page. All records are invented and temporary.

| Check, 2026-12-28 | Result |
| --- | --- |
| Ruff lint and format, Pyright, also for the browser tests | No findings |
| Standard tests | 1154 passed, with the two known warnings |
| Browser tests | 234 passed on Chromium, Firefox and WebKit, 48 of them for this page |
| Rendered page, inspected by Claude in Chromium | Light and dark, at 1920×1080, 1366×768, 900×1100 and 390×844; see [Teachable Moment 07](../learning/Nexus-Teachable-Moment-07-Observability.md#12-looking-at-our-own-records) |
| A read at the limit of 2000 records | 21 ms in the thread and 4 ms in the event loop, measured once on the development computer |
| Visual design and functionality | Approved by Kenneth, 2026-12-28 |
| Real records, a real model, physical devices | Not used in the checks by Claude |
| Independent source-code review | Three findings, corrected; see [below](#independent-review-of-032b5d) |

### Independent review of 03.2B.5D

ChatGPT reviewed the source code at `0bf8fc2580f42954ec45fe1028c1fa0f27ce2570`, as reported by Kenneth on 2026-12-28. **The review was static:** the reviewer ran no tests and contacted no external service. It found the architecture, visual design, access restrictions, limits of resources and the refresh lifecycle satisfactory, and three points to correct:

| Finding | Correction | Evidence |
| --- | --- | --- |
| **Token coverage.** The page showed the smaller of two numbers of calls as if the same calls had reported input and output | Each count has its own coverage | A browser test in which no call reported both |
| **Damaged records.** Numbers beyond the bounds of the writer were accepted and could distort totals. A log with only damaged records looked empty | The reader has the writer's bounds, and refuses more cached than total input, as the contract of providers does. `storage` can be `damaged`, which the page explains | Tests at and beyond the bounds, for totals, and for both states |
| **Timeline groups.** A refused request extended the time in which something ran, and could connect runs across 30 s of inactivity | Only runs keep a group open. Refused requests stay visible | Tests with refused requests between, after and without runs |

The tests for the three findings failed with the reviewed code and pass with the corrections. The test that the page can show the longest accepted duration was added as a safeguard, and passed before as well.

| Check with the corrections, 2026-12-28 | Result |
| --- | --- |
| Ruff lint and format, Pyright, also for the browser tests | No findings |
| Standard tests | 1161 passed, with the two known warnings |
| Browser tests | 243 passed on Chromium, Firefox and WebKit |
| Review of the corrections themselves | ChatGPT inspected the difference of `72c00e2` and confirmed that the three findings are addressed, as reported by Kenneth on 2026-12-28. It executed no tests |

### Closure record for 03.2B.5D

Kenneth Pouncey accepted checkpoint D on 2026-12-28, including the corrections in `72c00e2bced5cacaa69708e78ccf12f6397a2dec`. **Stage 03.2B.5 and checkpoint 03.2B are complete with it.**

- **Basis:** Kenneth's approval of the page, the independent static source-code review by ChatGPT, its inspection of the corrections, and 1161 standard and 243 browser tests, executed by Claude. The reviewer executed none.
- **Limitations:** those listed above remain, and so does what is deferred in [D9](../roadmap/deferred-work.md#d9-observability-dashboard-history-and-costs).
- **Merge:** Kenneth authorized the fast-forward merge of `feature/observability` into `main` with the acceptance. The branch and its worktree are kept for now.
- **Milestone 03 is not complete.** Enhanced context management (03.3), evaluation (03.6), the checks with physical devices and the final validation documents are outstanding; see [section 8](#8-milestone-wide-acceptance-criteria).

## 7. Later design constraints — not yet detailed contracts

### Inference and streaming

**Approved requirement, 2026-12-27.** Nexus shall expose a single asynchronous streaming inference provider contract supporting both native streaming and native non-streaming services. A complete non-streaming response may be represented as one text fragment followed by an explicit completion outcome. Complete-response consumers may collect and validate the stream. Artificial token-by-token playback of an already completed response is not required.

Section 6.3 defines the exact Python types, event definitions, termination semantics and error representations.

A provider will receive neutral message data and bounded generation options; it will yield neutral text fragments and an explicit completion signal. EOF alone is not success. Truncation, malformed streams, provider failure and cancellation must not commit an incomplete turn.

The execution stream will distinguish model text deltas from lifecycle events. The final `run_completed` response remains authoritative. Provider cleanup must finish before the synchronous commit boundary.

The existing awaitable-based `_limit()` cannot directly wrap an entire generator across outward yields. Specify streaming-safe deadlines and network inactivity handling before integration. Distinguish cancellation of the local run from interruption of upstream computation and billing.

**Outstanding engineering question: slow consumers.** A client that reads slowly or stops reading may delay the run and keep its conversation busy without a time limit. It must be reproduced over a real connection before a solution is selected; see [ADR 0002](../adr/0002-harness-execution-architecture.md). **Reproduced on 2026-12-27** in [EXP-008](../learning/experiments/EXP-008-HTTP-Backpressure-and-Stalled-Consumers.md), with a prototype in place of the engine's inference branch. Decided in [ADR 0005](../adr/0005-delivery-deadlines-and-connection-isolation.md) and implemented in 03.4A; see [section 6.5](#two-kinds-of-deadlines).

Limit concurrent generations for each provider, with one as the default, and answer with a controlled busy response rather than an unbounded queue. Section 6.4 has the approved policy. Deterministic requests remain available.

### Context and prompts

Use the current message, a small system prompt and a bounded chronological selection of committed turns from the same conversation. Preserve whole turns, current request and system instruction. Do not send unrelated conversation history or partial failed responses. Defer exact context/output budgets and prompt wording to 03.3.

### Observability and evaluation

Instrumentation begins with the first real provider, not at the end of the project. Measure provider/model identity, time to first visible text, total generation time, token usage where reported, response completion and failures. Missing usage is unknown, not zero. Local inference has no per-request API charge but is not costless. Never log raw prompts or secret values by default.

Keep conventional software tests, performance measurements and model-behaviour evaluations distinct. Use deterministic fake providers for ordinary tests. Real-provider evaluations are opt-in and separate from CI; no paid service usage without explicit authorization. Future evaluation should compare routing accuracy, multilingual answer quality, context recall, latency and cost.

## 8. Milestone-wide acceptance criteria

- Existing deterministic paths remain unchanged when inference is disabled; recognized requests make zero model calls even when enabled.
- Ollama generates a streamed answer to unmatched requests, and follow-ups use only appropriate committed history.
- Context, generation size and concurrent inference are bounded.
- Incomplete, malformed, failed and cancelled streams are handled safely with no incorrect conversation commit; provider resources and leases are released.
- Existing terminal event and browser unknown-outcome guarantees are preserved.
- Provider failure, silence and saturation do not block deterministic runs or device sessions.
- Provider identity, token usage where available and latency are recorded without exposing private data.
- Standard tests, real-socket cancellation/streaming tests and browser tests across Chromium, Firefox and WebKit pass. Run physical-device independence checks before acceptance; do not claim unexecuted tests passed.
- A small reproducible model evaluation set and measured results are documented.
- Relevant ADRs, validation record and Milestone 03 handoff are completed and reviewed.

## 9. Out of scope

Voice pipeline integration, persistent memory/RAG, model-based routing, full iterative agentic execution, subagents, arbitrary code execution, home automation, automatic cloud fallback, production remote access, broad frontend redesign, and unrelated Milestone 02 fixes. Browser-managed provider settings are deferred until separately specified and approved.

Known Milestone 02 open concerns include issue #3 (premature device readiness signal, cause unconfirmed), explicit run cancellation across proxies, authentication/Host/resource protection, persistent-store completion semantics and broader architecture documentation. Playwright remains pinned to the validated version unless separately reviewed.

## 10. Decision and documentation process

Record significant decisions in ADRs using the next available number. Existing retrospective ADRs may already use 0002; verify before naming new files. Reference actual sources, distinguishing documented inspiration from retrospective reasoning.

Keep learning notes under `docs/learning/`, architectural references in `docs/references.md`, normative designs in specifications/ADRs, and observed outcomes in validation records.

Expected milestone completion documents:

- `docs/specifications/milestone-03-validation.md`
- `docs/handoffs/milestone03.md`

The project owner and principal architect approve each checkpoint; Claude implements and reports approved increments. Architectural approval does not authorize unrelated changes or imply that remaining provisional details are final.

---

**Current authorization:** the accepted checkpoints 03.1A, 03.1B, 03.1C, 03.2A, 03.2B with all of its stages, 03.4 (with 03.4A) and 03.5, including their merge into `main`. No further work on observability is authorized. The next priority is voice interaction, outside this milestone; its specification and implementation are not authorized yet. No live inference by Claude.
