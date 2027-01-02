# Deferred engineering work

**Status:** living register, started 2026-12-27.

This register records engineering work that Nexus intends to do, but not now. It is an index: the linked specifications, ADRs and learning documents hold the requirements and stay authoritative. If an entry and its source disagree, the source applies.

**An entry changes nothing by itself.** It does not authorize work, change the order of checkpoints, or relax a requirement. Decisions about order are made by Kenneth and recorded in the [Milestone 03 specification](../specifications/milestone-03-inference.md). The [current order](../specifications/milestone-03-inference.md#5-checkpoint-plan) is minimal text integration, then local telemetry and observability (D1), including checkpoint 03.2B.5D. Since 2026-12-28, end-to-end voice interaction with the Donkey devices comes after that, with its own specification. Enhanced context management (D2) and evaluation (D3) follow it. Translation (D21) and a part of D3 were delivered with [Milestone 06, Prompt Architecture and Model-Assisted Skills](../specifications/milestone-06-prompt-architecture.md). The [execution architecture](#d29-execution-pipelines-and-entry-points) was Milestone 07. [Agentic tool execution](#d22-agentic-tool-execution) was Milestone 08, and what it left is planned for [Milestone 09](../roadmap.md#milestone-09). The [roadmap](../roadmap.md) has the order of milestones. The other items have no place in the order yet.

| Kind | Meaning |
| --- | --- |
| **Blocker** | Must be resolved before the activation or exposure it names. Cannot be deferred past that point; see [the next section](#blockers-that-are-not-deferred) |
| **Partly mandatory** | A basic part is still required by Milestone 03. Only the rest may wait |
| **Enhancement** | Useful later; no current milestone depends on it |
| **Follow-up** | An open question from an experiment. Not a feature, and no substitute for a blocker that it touches |

| Item | Kind |
| --- | --- |
| [D1. Observability and LangSmith](#d1-observability-and-langsmith) | Accepted 2026-12-28, checkpoints A to D |
| [D2. Advanced context management](#d2-advanced-context-management) | Partly mandatory; postponed until after voice interaction |
| [D3. Evaluation harness](#d3-evaluation-harness) | Partly mandatory; a part was delivered with Milestone 06, [the rest](#d27-exceptions-of-the-translation-evaluation) waits |
| [D4. Provider discovery and settings](#d4-provider-discovery-and-settings) | Enhancement |
| [D5. Model routing](#d5-model-routing) | Enhancement |
| [D6. Additional adapters](#d6-additional-adapters) | Enhancement |
| [D7. Voice-controlled thinking](#d7-voice-controlled-thinking) | Enhancement |
| [D8. Inference beyond this computer](#d8-inference-beyond-this-computer) | **Mandatory before Nexus is deployed on the Raspberry Pi;** does not block local voice |
| [D9. Observability: dashboard, history and costs](#d9-observability-dashboard-history-and-costs) | Enhancement; a minimal local view is delivered with checkpoint 03.2B.5D, the rest stays deferred |
| [D10. Second speech detector and comparison](#d10-second-speech-detector-and-comparison) | Enhancement; planned after checkpoint 04.3, or sooner |
| [D11. Experiment Lab](#d11-experiment-lab) | Resumed; device experiments delivered with checkpoint 04.1, later parts deferred |
| [D12. Faster voice replies](#d12-faster-voice-replies) | Enhancement; streaming audio to the Donkey is a high-priority follow-up of checkpoint 04.3 |
| [D13. Settings page](#d13-settings-page) | Voice and speech settings implemented and accepted; other groups stay read-only |
| [D14. Conversations for further channels](#d14-conversations-for-further-channels) | Enhancement; waits for another channel that needs it |
| [D15. Shared access to the model](#d15-shared-access-to-the-model) | Known limitation; future investigation |
| [D16. Voice turns in the standard records](#d16-voice-turns-in-the-standard-records) | Enhancement; was step D of the voice diagnostics |
| [D17. Recognition and choice of language](#d17-recognition-and-choice-of-language) | Known limitation; future investigation |
| [D18. Remaining physical validation](#d18-remaining-physical-validation) | Validation; compared with Milestone 05 on 2026-12-30, mostly still open, not a blocker |
| [D19. A fourth language](#d19-a-fourth-language) | Enhancement; deferred from Milestone 05, with the languages that a skill supports |
| [D20. Better voices](#d20-better-voices) | Enhancement. Replacing `en-donkey` is no condition for the publication any more |
| [D21. Translation skill](#d21-translation-skill) | **Delivered** with Milestone 06 |
| [D22. Agentic tool execution](#d22-agentic-tool-execution) | **First version delivered** with Milestone 08; the rest is [D30](#d30-evaluation-of-tools-and-search) and [D36](#d36-the-rest-of-the-agentic-loop) |
| [D23. Distorted and slower speech](#d23-distorted-and-slower-speech) | Deferred investigation; reported by Kenneth |
| [D24. Height of the request table](#d24-height-of-the-request-table) | Defect of the layout; corrected on 2026-12-31 |
| [D25. Repeat skill](#d25-repeat-skill) | Enhancement; deferred by Kenneth |
| [D26. Copying many requests at once](#d26-copying-many-requests-at-once) | Known limitation; measured, deferred by Kenneth |
| [D27. Exceptions of the translation evaluation](#d27-exceptions-of-the-translation-evaluation) | Known limitations, and work on the evaluation; accepted for now by Kenneth; issue #11 |
| [D28. Judging the quality of translations](#d28-judging-the-quality-of-translations) | Evaluation by people; deferred by Kenneth |
| [D29. Execution pipelines and entry points](#d29-execution-pipelines-and-entry-points) | **Delivered** with Milestone 07, closed on 2026-12-31 |
| [D30. Evaluation of tools and search](#d30-evaluation-of-tools-and-search) | **R8 of Milestone 09, deferred** by Kenneth on 2027-01-02; not begun. Its part about context is considered with Milestone 10 |
| [D31. Execution sandboxing](#d31-execution-sandboxing) | **Blocker** for any tool that uses files or commands, and for servers over stdio |
| [D32. Open questions about MCP and search](#d32-open-questions-about-mcp-and-search) | Follow-up of Milestone 08 |
| [D33. Publication considerations](#d33-publication-considerations) | Deferred by Kenneth; no condition for the publication |
| [D34. Recording the attempts at a busy model](#d34-recording-the-attempts-at-a-busy-model) | Known limitation; deferred by Kenneth until a need is shown |
| [D35. Complete diagnostic content](#d35-complete-diagnostic-content) | R2b of Milestone 09, deferred by Kenneth; sensitive content |
| [D36. The rest of the agentic loop](#d36-the-rest-of-the-agentic-loop) | R9 of Milestone 09, deferred by Kenneth; each part only after a real need was shown |
| [D37. Comparison of local and cloud models](#d37-comparison-of-local-and-cloud-models) | Deferred by Kenneth; **has blockers** for paid inference |
| [D38. Open validation of Milestone 09](#d38-open-validation-of-milestone-09) | Accepted limitations of the closure |
| [F1 to F3. Investigations from 03.2B.4](#follow-up-investigations) | Follow-up |
| [T1 to T3. Unsupervised tasks, a type error, and a suspicion about Firefox](#test-maintenance) | Test maintenance; T2 is corrected |

## Blockers that are not deferred

These are listed so that nobody mistakes them for deferred work. None is waived. "Minimal integration" means fewer features, not weaker guarantees: it includes everything in the first table, and the basic context selection described in [D2](#d2-advanced-context-management).

**Before the runtime activates inference (03.4)**

**Resolved on 2026-12-28.** All of these are implemented in [03.4A](../specifications/milestone-03-inference.md#65-checkpoint-034a--minimal-text-integration), which Kenneth accepted after independent source-code review; see its [closure record](../specifications/milestone-03-inference.md#closure-record-for-034a). They stay listed as requirements that later changes must not break. [ADR 0005](../adr/0005-delivery-deadlines-and-connection-isolation.md) changed the second one, with Kenneth's approval: separate connection pools prevent the exhaustion, instead of noticing it and replacing the client.

| Requirement | Source |
| --- | --- |
| A stalled consumer must not hold its place, its connection and its conversation without limit. Reproduce it over a real connection before choosing a solution. Reproduced in [EXP-008](../learning/experiments/EXP-008-HTTP-Backpressure-and-Stalled-Consumers.md) | Specification, [03.2B.3](../specifications/milestone-03-inference.md#closure-record-for-032b3) and [section 7](../specifications/milestone-03-inference.md#7-later-design-constraints--not-yet-detailed-contracts); [ADR 0002](../adr/0002-harness-execution-architecture.md) |
| Exhaustion of the client's connection pool by interrupted cleanups must be noticed, and the client replaced without harming active invocations | Specification, [03.2B.3](../specifications/milestone-03-inference.md#stage-032b3--admission-deadlines-cancellation-and-cleanup) |
| The limits of cooperative cancellation must be addressed | Specification, [closure record for 03.2B.3](../specifications/milestone-03-inference.md#closure-record-for-032b3) |
| The runtime owns the HTTP client and gives it enough connections | Specification, sections [3](../specifications/milestone-03-inference.md#3-architectural-direction) and 6.4 |
| The engine validates the whole event sequence and defines which answers are acceptable. Truncated, failed or cancelled answers are never committed | Specification, [section 6.3](../specifications/milestone-03-inference.md#what-a-consumer-must-do) and section 7 |
| Deterministic requests make no model calls and stay available when inference is saturated or fails | Specification, sections [4](../specifications/milestone-03-inference.md#4-invariants-to-preserve) and 8 |
| Context, generation size and concurrency are bounded | Specification, [section 8](../specifications/milestone-03-inference.md#8-milestone-wide-acceptance-criteria) |

**Before Milestone 03 is accepted:** all of [section 8](../specifications/milestone-03-inference.md#8-milestone-wide-acceptance-criteria), including recorded provider identity, usage and latency, a small reproducible model evaluation, and the standard, browser and physical-device checks.

**Before browser-controlled settings, paid cloud inference or external exposure**

| Requirement | Source |
| --- | --- |
| Authentication, `Host` checks and resource protection. [D13](#d13-settings-page) has a limited exception for local voice and speech settings | Specification, [section 6](../specifications/milestone-03-inference.md#frontend-settings-and-persistence-direction); [Milestone 02 security concerns](../specifications/milestone-02-agent-harness.md#security-concerns) |
| Explicit cancellation of a run, before remote access | [Milestone 02 handoff](../handoffs/milestone02.md) |
| Authorized access to the Experiment Lab from workstations, with a permission of its own. Mandatory before the Lab is used on a deployed Raspberry Pi | [Experiment Lab](../specifications/experiment-lab.md#remote-access-from-workstations) |
| Usage of failed invocations, before paid providers | [ADR 0004](../adr/0004-inference-provider-contract.md) |

## D1. Observability and LangSmith

- **Reference:** stage 03.2B.5 in [section 6.4](../specifications/milestone-03-inference.md#64-checkpoint-032b--native-ollama-adapter), which absorbed checkpoint 03.2C; [section 7](../specifications/milestone-03-inference.md#observability-and-evaluation).
- **Capability:** local measurement of each invocation (first visible text, duration, usage, completion, failures), and optionally LangSmith as a destination for the same measurements.
- **Decided:**
  - There is one instrumentation, and it works without an external service.
  - LangSmith is optional and off by default. It was approved as checkpoint 03.2B.5C, and never gets text of conversations; see [ADR 0006](../adr/0006-optional-export-to-langsmith.md).
  - Raw prompts and secrets are not logged by default. Missing usage is unknown, not zero.
  - Local measurements stay separate from durations that the service reports.
- **Schedule:** on 2026-12-27, Kenneth rescheduled stage 03.2B.5 to directly after minimal integration (03.4). It is the next work after it, not optional later work.
- **Still mandatory:** local instrumentation, with its requirements unchanged. Section 8 requires it for acceptance of Milestone 03. LangSmith and richer tracing are enhancements.
- **Reason for rescheduling:** end-to-end integration comes first. An integrated run also shows which measurements matter.
- **Exists since 03.4A:** one log line for each model call, with the [measurements of section 6.5](../specifications/milestone-03-inference.md#measurements). It is a minimum and does not complete this item.
- **Resumed on 2026-12-28:** [checkpoint 03.2B.5A](../specifications/milestone-03-inference.md#66-checkpoint-032b5a--request-records) adds one record for each request. It is accepted, and closes the gaps about completion and acceptance, and about history. [Checkpoint 03.2B.5B](../specifications/milestone-03-inference.md#67-checkpoint-032b5b--stored-records) can store the records in a file. [Checkpoint 03.2B.5C](../specifications/milestone-03-inference.md#68-checkpoint-032b5c--export-to-langsmith) can send them to LangSmith, which displays them. Both are accepted.
- **Demonstrated live** by Kenneth on 2026-12-28: five requests, four of them overlapping, in the local file and in LangSmith. See the [evidence](../specifications/milestone-03-inference.md#evidence-for-032b5c).
- **Gaps closed by these checkpoints:** completion by the provider and acceptance by the run are recorded separately; so is how much history was sent and left out; records are collected and can be displayed.
- **Gaps that remain:**
  - Usage and service durations are unknown for calls that end without a terminal record.
  - Nothing compares records or evaluates them over time; see [D9](#d9-observability-dashboard-history-and-costs).
  - Nexus sees overlapping calls, but not whether the GPU computes them at the same time, nor Ollama's state. The follow-ups [F1 to F3](#follow-up-investigations) need this.
- **Dependencies:** minimal integration (03.4).
- **Reconsider:** complete with checkpoint 03.2B.5D, [Local Activity View](../specifications/milestone-03-inference.md#69-checkpoint-032b5d--local-activity-view). Nothing else is authorized; the rest is in [D9](#d9-observability-dashboard-history-and-costs).
- **Related:** [ADR 0004](../adr/0004-inference-provider-contract.md); [EXP-004](../learning/experiments/EXP-004-Live-Ollama-Adapter-and-Normalized-Inference-Performance.md); [Teachable Moment 04, section 10](../learning/Nexus-Teachable-Moment-04-Inference-Provider-Contract.md#10-observability-value-without-unnecessary-overhead).

## D2. Advanced context management

- **Reference:** checkpoint 03.3; [section 7, context and prompts](../specifications/milestone-03-inference.md#context-and-prompts). Persistent memory and retrieval are out of scope in [section 9](../specifications/milestone-03-inference.md#9-out-of-scope).
- **Capability:** choosing context by more than recency, for example with token-aware budgets, compaction or summaries, and later persistent memory or retrieval.
- **Decided:**
  - A request holds the current message, a small system prompt and a bounded, chronological selection of whole committed turns from the same conversation.
  - Unrelated conversations and partial failed answers are never sent.
  - The model's capacity, the context of a request and the output limit are three separate budgets.
- **Observed live** by Kenneth, reported on 2026-12-28: context is not always retained. During a long story, a corrected name was replaced by a wrong one. Afterwards, all facts about Kenneth and the donkey seemed to be missing. The cause is not established. Section 6.5 has the [observations](../specifications/milestone-03-inference.md#live-acceptance) and the [possible mechanisms](../specifications/milestone-03-inference.md#context).
- **To investigate:**
  - Which mechanism causes the losses in real conversations: turns not sent, turns never saved, a prompt shortened by Ollama, or the model itself.
  - What to do with a turn that is too long, which now removes itself and everything before it.
  - Whether the message of a truncated, failed or stopped answer should stay available to the model.
  - How a prompt that exceeds `num_ctx` is noticed, for languages with different numbers of tokens for each character.
  - Whether old answers of skills, such as an earlier time, should be sent.
  - Whether the user should see that earlier turns were left out.
- **Still mandatory:** that basic bounded selection, before inference is activated; implemented in 03.4A. How a prompt that does not fit is noticed is an open question of the specification, and must not be lost with this deferral.
- **Reason for deferral:** a simple bounded history is enough for a first conversation. Better selection needs real conversations to judge it by.
- **Dependencies:** basic context construction (03.3) and integration (03.4); persistent storage for memory, which needs a new design of the completion boundary.
- **Schedule:** postponed by Kenneth on 2026-12-28 until after voice interaction. It stays required for Milestone 03. Its scope is still to be specified.
- **Evidence available now:** each record holds `history_turns`, `history_turns_sent` and `history_characters_sent`. They show whether turns were left out, which is the first of the questions above. They do not show whether Ollama shortened the prompt.
- **Expected with voice:** spoken requests are short and often refer to earlier ones, so losses may be noticed sooner. This is an assumption.
- **Reconsider:** sooner, if real conversations lose needed information or exceed the context window.
- **Related:** [ADR 0002](../adr/0002-harness-execution-architecture.md); [EXP-001, section 9](../learning/experiments/EXP-001-Local-Model-Comparison.md#9-implications-for-nexus); [Teachable Moment 02](../learning/Nexus-Teachable-Moment-02-Raw-Inference.md).

## D3. Evaluation harness

- **Reference:** checkpoint 03.6; [section 7, observability and evaluation](../specifications/milestone-03-inference.md#observability-and-evaluation); the reserved `evals/` directory.
- **Capability:** repeatable comparison of models, prompts and routing by accuracy, multilingual quality, context recall, latency and cost. This includes classifying the intent of a request, compared with the present phrase router.
- **Decided:**
  - Software tests, performance measurements and evaluations of model behaviour stay distinct.
  - Evaluations with real providers are opt-in and separate from CI. Paid services need explicit authorization.
  - The probe and experiments of 03.2B.4 are not an evaluation framework, and must not grow into one.
- **Still mandatory:** the small reproducible evaluation set with documented results, before Milestone 03 is accepted. A general framework and automated scoring are enhancements.
- **Reason for deferral:** the behaviour worth evaluating is that of the integrated assistant, which exists only since 03.4A. Its live acceptance was not an evaluation.
- **Schedule:** postponed by Kenneth on 2026-12-28 until after voice interaction. The small set stays required for Milestone 03.
- **Planned on 2026-12-30:** evaluations of models begin with the [translation skill](#d21-translation-skill). The small set for Milestone 03 stays required.
- **Resumed in part on 2026-12-30** by Kenneth, for prompts, translation and the investigation of tool calling, with the [evaluation of Milestone 06](../specifications/milestone-06-prompt-architecture.md#8-evaluation). **Delivered on 2026-12-31** for routing and translation: a [runner, datasets and a first result](../../evals/README.md), without an approved baseline. Conversations and context recall are not included, so this alone does not meet what Milestone 03 demands.
- **Not a substitute:** records and traces hold no text, so they cannot show whether an answer was good. An evaluation needs prompts written for it.
- **Dependencies:** integration (03.4), basic context (03.3), and local measurements (D1).
- **Reconsider:** the small set, once conversations work end to end. The framework, when a choice between models, prompts or routes depends on it.
- **Related:** [EXP-001](../learning/experiments/EXP-001-Local-Model-Comparison.md); [EXP-002](../learning/experiments/EXP-002-Local-Inference-Concurrency-and-Mixed-Workloads.md); [Teachable Moment 02](../learning/Nexus-Teachable-Moment-02-Raw-Inference.md).

## D4. Provider discovery and settings

- **Reference:** [section 6, frontend settings](../specifications/milestone-03-inference.md#frontend-settings-and-persistence-direction); deferred in [section 9](../specifications/milestone-03-inference.md#9-out-of-scope).
- **Capability:** listing known providers, configured profiles and available models, testing a connection, and choosing among them in the frontend.
- **Decided:**
  - Describing a provider is separate from running one, and needs neither an active client nor a credential.
  - The backend validates and persists non-secret changes. It never returns keys, only whether one is available.
  - Until then, there is no provider registry, model catalog, settings API or hot reload.
- **Reason for deferral:** one configured profile is enough for integration, and the API is not protected yet.
- **Dependencies:** the security blockers above; rules for persistence, precedence, concurrency and safe activation.
- **Reconsider:** once the API is protected, and editing the configuration file has become a real obstacle or a second provider exists.
- **Related:** [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md); [Teachable Moment 04, section 6](../learning/Nexus-Teachable-Moment-04-Inference-Provider-Contract.md#6-provider-discovery-is-not-inference-execution).

## D5. Model routing

- **Reference:** sections [3](../specifications/milestone-03-inference.md#3-architectural-direction) and [9](../specifications/milestone-03-inference.md#9-out-of-scope), which exclude model-based routing and automatic cloud fallback.
- **Capability:** choosing a provider by device, user, conversation or task.
- **Decided:**
  - Deterministic routing always comes first. Its failure is no reason to fall back to a model.
  - A model belongs to its provider, so choosing a model means choosing a provider.
  - Milestone 03 uses one selected profile, without automatic fallback.
- **Reason for deferral:** there is no evidence yet that several models would serve users better than one.
- **Dependencies:** evaluation results (D3), measurements (D1), several active profiles, and shared admission for profiles that use one server.
- **Reconsider:** when evaluations show a clear benefit for a kind of request that justifies the cost of loading another model.
- **Related:** [ADR 0004](../adr/0004-inference-provider-contract.md); [EXP-001](../learning/experiments/EXP-001-Local-Model-Comparison.md); [EXP-002, section 7](../learning/experiments/EXP-002-Local-Inference-Concurrency-and-Mixed-Workloads.md#7-engineering-consequences-for-nexus); [Teachable Moment 04, section 5](../learning/Nexus-Teachable-Moment-04-Inference-Provider-Contract.md#future-model-routing).

## D6. Additional adapters

- **Reference:** section 3 and the [configuration schema](../specifications/milestone-03-inference.md#configuration-schema), which already accepts `openai_compatible` and `anthropic_native`.
- **Capability:** using OpenAI-compatible services such as OpenRouter, and Anthropic's native API.
- **Decided:**
  - Native Ollama comes first. A valid profile does not imply that its adapter exists.
  - Every adapter satisfies the same contract, honours the profile's limits, defines and tests its redirects and proxies, and never logs request headers.
  - Compatibility between services is tested, not assumed.
  - New provider SDKs need approval.
- **Reason for deferral:** one local provider is enough to prove the integration.
- **Dependencies:** an approved way to pass credentials to an adapter; for paid services, the blockers above, including usage of failed invocations and explicit authorization.
- **Reconsider:** after integration works with Ollama, when a specific service is needed.
- **Related:** [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md); [ADR 0004](../adr/0004-inference-provider-contract.md); [Teachable Moment 03](../learning/Nexus-Teachable-Moment-03-Streaming-Inference.md); [Teachable Moment 05](../learning/Nexus-Teachable-Moment-05-Ollama-Adapter.md).

## D7. Voice-controlled thinking

- **Reference:** none before this register. Kenneth asked for the proposal to be recorded on 2026-12-27. **Its behaviour is not specified**, and needs a specification before any design. Voice integration is out of scope for Milestone 03 ([section 9](../specifications/milestone-03-inference.md#9-out-of-scope)).
- **Capability:** letting a user turn the model's thinking on or off by voice.
- **Decided** (about thinking in general, not about voice):
  - `think` is an option of an Ollama profile, the same for every invocation of its provider.
  - Thinking output is dropped and never shown. If it uses up the output limit, the answer is truncated and must not be committed.
  - Named thinking levels are not supported.
- **Open:** the scope of a spoken choice (request, conversation or device); whether it selects another profile or becomes a neutral request option, which would change the contract; and what a user hears during a long silence.
- **Reason for deferral:** there is no voice pipeline, and thinking has not been measured live.
- **Dependencies:** the voice pipeline; the thinking experiment of 03.2B.4; possibly routing between profiles (D5).
- **Reconsider:** when spoken conversations work and the experiment shows what thinking costs in waiting time.
- **Related:** [section 6.4](../specifications/milestone-03-inference.md#stage-032b1--adapter-foundations); [ADR 0004](../adr/0004-inference-provider-contract.md); [EXP-001](../learning/experiments/EXP-001-Local-Model-Comparison.md); [Teachable Moment 05](../learning/Nexus-Teachable-Moment-05-Ollama-Adapter.md).

## D8. Inference beyond this computer

- **Reference:** [ADR 0005](../adr/0005-delivery-deadlines-and-connection-isolation.md), decision 4; [section 6.5](../specifications/milestone-03-inference.md#activation).
- **Capability:** using a model on another computer, such as Nexus on a Raspberry Pi with Ollama on a MacBook, and using inference while Nexus is reachable from the network.
- **Decided:** the restriction to loopback is temporary. It belongs to the first integration, not to the architecture.
- **Mandatory, decided by Kenneth on 2026-12-28:** the heavyweight services, which are Ollama, Whisper and TTS, stay on the MacBook. Nexus therefore cannot be deployed on the Raspberry Pi before this is resolved. It does not block the local voice checkpoints of [Milestone 04](../specifications/milestone-04-voice.md).
- **Reason for deferral:** the API has no authentication, and plain HTTP exposes conversations to the network.
- **Dependencies:** for access from the network, the security blockers above. For a remote service only, a decision about trusted networks and TLS, and measurements of `send_timeout` and new connections there.
- **Reconsider:** before Nexus moves to the Raspberry Pi. The speech services will have the same restriction, and are included.
- **Related:** [ADR 0003](../adr/0003-inference-configuration-and-secret-management.md); [EXP-008](../learning/experiments/EXP-008-HTTP-Backpressure-and-Stalled-Consumers.md).

## D9. Observability: dashboard, history and costs

- **Delivered and accepted on 2026-12-28:** a minimal view of recent requests, as checkpoint 03.2B.5D, [Local Activity View](../specifications/milestone-03-inference.md#69-checkpoint-032b5d--local-activity-view): totals, filters, a timeline of overlapping requests, and details of each. It reads the retained files, within limits.
- **Still deferred:**
  - history beyond the retained files, and a database such as SQLite;
  - trends, percentiles, comparisons between periods or models, and alerts;
  - cost projections;
  - queries to LangSmith;
  - requests that are still running, and access from other computers;
  - stages for speech and devices, which need records first.
- **Reference:** out of scope of [checkpoints A to C](../specifications/milestone-03-inference.md#68-checkpoint-032b5c--export-to-langsmith), by Kenneth's decision.
- **Capability:** three separate things, which need not come together:
  - a view of requests and consumption in the Nexus frontend, of which the minimal part is delivered;
  - analysis over longer periods, with records in a database such as SQLite;
  - projections of what the recorded token use would cost with paid models.
- **Decided:**
  - The [request records](../specifications/milestone-03-inference.md#66-checkpoint-032b5a--request-records) are the only source. There is no second instrumentation.
  - Text of conversations stays out. Unverified usage is never added up unnoticed.
  - A projection is an estimate: other models count tokens differently, and prices change.
- **Reason for deferral** of the other two: the file and LangSmith answer today's questions. There is no paid provider yet.
- **Dependencies:** the security blockers above before access from the network. For costs, a maintained source of prices.
- **Approved on 2026-12-31, delivered with Milestone 09:** usage and costs for models, skills and tools as an [extension of Milestone 08](../specifications/milestone-08-agentic-execution.md#extension-1-resource-usage-and-costs). It takes the costs out of this entry, except projections. **Built as R4 to R7 of [Milestone 09](../handoffs/milestone09.md),** with a reduced scope for tools.
- **Reconsider:** when a question about longer periods comes up that the file cannot answer, or before a paid provider is activated.
- **Related:** [ADR 0006](../adr/0006-optional-export-to-langsmith.md); [Teachable Moment 07](../learning/Nexus-Teachable-Moment-07-Observability.md#11-what-the-second-session-teaches).

## D10. Second speech detector and comparison

- **Reference:** [Milestone 04 specification](../specifications/milestone-04-voice.md#follow-up-silero-and-the-comparison).
- **Capability:** Silero VAD as a second adapter behind the detector contract, and a comparison with WebRTC VAD: with prepared clips, on the Donkey, and on the Raspberry Pi 5.
- **Decided:** WebRTC VAD comes first, but is not the final choice. Silero is planned and not abandoned. Both adapters stay, one is selected by configuration, and there is no automatic fallback.
- **Reason for deferral:** `pysilero-vad` 3.4.1 could not be built on an Intel Mac, and must not delay the first spoken conversation.
- **Dependencies:** checkpoint 04.3; the comparison becomes a part of the [Experiment Lab](#d11-experiment-lab).
- **Reconsider:** when 04.3 is accepted; sooner if tests on the Donkey show unacceptable recognition or endpointing under normal household conditions.
- **Related:** [EXP-009](../learning/experiments/EXP-009-Voice-Design-Measurements.md#3-speech-detection), whose synthetic results favour Silero.

## D11. Experiment Lab

- **Status:** **resumed on 2026-12-28** as a permanent part of the frontend, within Milestone 04; see its [specification](../specifications/experiment-lab.md). Kenneth had first recorded it as a separate proposal.
- **Delivered and accepted on 2026-12-28:** experiments with a device (checkpoint 04.1). Speech services (04.2), the voice pipeline (04.3) and the comparison of detectors (D10) add their own sections to the specification.
- **Still deferred:** benchmarks of inference, evaluation of routing, experiments with context management, and evaluation of agents. No work on them is authorized.
- **Not a replacement** for the evaluation harness (D3): an experiment shows how something behaves, and an evaluation judges it repeatedly.

## D12. Faster voice replies

- **Reference:** none before this register. Kenneth asked on 2026-12-28 whether Whisper supports streaming.
- **Found:** it does not. `mlx_whisper_fastapi.py` takes a complete recording and returns a complete transcript, and `mlx-whisper` 0.4.3 has no interface for partial results. Whisper works on windows of 30 s. TTS does stream, but Nexus collects the whole reply before playing it.
- **Capability:** a shorter time from the end of speech to the first sound.
- **Priorities, decided by Kenneth on 2026-12-28:**

  | Optimization | Priority | Benefit and risk |
  | --- | --- | --- |
  | Buffered voice pipeline from end to end | **Now,** as checkpoint 04.3. Not deferred | The basis for everything below |
  | Measuring the waiting time in real conversations | **Now,** with the voice turn records of 04.3. Not deferred | Shows where the time goes |
  | Tuning speech detection and endpointing | After physical testing | A shorter silence saves time in every turn, but may cut people off |
  | **Streaming synthesized audio to the Donkey** | **High-priority follow-up** | Saves most for long replies. May cause gaps while the GPU is busy, and synthesis may fail in the middle of a sentence |
  | Speculative early transcription | Experimental | Begins after a short silence, and is discarded if speech goes on. Whisper cannot be cancelled, so a wrong guess delays the next request |
  | Native streaming STT providers | Future investigation | Need an extended contract, an adapter, and measurements in three languages |

- **Decided:** no implementation, dependency or experiment for the deferred rows now. TTS can stream already, and recognition is fast enough: its median was below 1 s on an idle computer, also for 18 s of speech.
- **Reason for deferral:** it is not known yet where the time goes in real conversations.
- **Dependencies:** checkpoint 04.3 with its records. The contract of `TextToSpeech` yields pieces already, so streaming to the Donkey changes the pipeline and the playback of a device, and not the adapter.
- **Reconsider:** when 04.3 is accepted, beginning with streaming to the Donkey; sooner if the records show that replies commonly need more than 3 s of synthesis.
- **Related:** [Milestone 04, section 3](../specifications/milestone-04-voice.md#3-decision-speech-synthesis); [EXP-011](../learning/experiments/EXP-011-Speech-Services.md#3-results).

## D13. Settings page

- **Reference:** the [proposal](../specifications/settings-page.md), requested by Kenneth on 2026-12-28.
- **Capability:** the configuration in groups, with saved and running values; saving to the active file; and an explicit reload of the settings for speech detection and endpointing, without a restart.
- **Decided:** `nexus.toml` stays the only persistent source, and the existing models validate it. Keys are never shown or entered.
- **Implemented** on 2026-12-28 for voice and speech settings (S1 and S2), and accepted by Kenneth on 2026-12-29. The remaining trials on the Donkey are part of [D18](#d18-remaining-physical-validation).
- **Limited exception** to the blocker that demands authentication before browser-controlled settings: during initial development, the voice and speech settings may be changed from the computer that runs Nexus, with the protections of the Lab. Remote administration stays unauthorized, and the blocker applies to everything else. **A second one, approved on 2026-12-31 and not implemented:** MCP servers, by [ADR 0015](../adr/0015-mcp-server-configuration-and-credential-boundaries.md).
- **Related:** [D4](#d4-provider-discovery-and-settings), whose choice of providers and models would become a later step of this page.

## D14. Conversations for further channels

- **Reference:** [execution flow, section 6](../learning/nexus-execution-flow.md#6-are-both-pipelines-identifiable).
- **Capability:** keeping a conversation for a chat on the server: create it, begin a new one after a pause, and replace one that was discarded.
- **Today:** the browser keeps its own conversation ID. For the Donkey, `VoicePipeline._ask()` does this.
- **Decided by Kenneth on 2026-12-29:** nothing is extracted now, and there is no `TextPipeline` class only for symmetry.
- **Reason for deferral:** one user of this logic does not show what a second one needs.
- **Reconsider:** with the first further channel on the server, such as Telegram.

## D15. Shared access to the model

- **Reference:** [execution flow, section 5.4](../learning/nexus-execution-flow.md#54-browser-and-donkey-at-the-same-time); `max_concurrent_generations` of the active profile.
- **Known limitation:** the browser chat and all devices share one provider. When its limit is reached, a further request fails at once with `model_busy`. The browser shows a failed run, and the Donkey says that the model is busy. Nothing waits, and nobody has priority. Requests that a skill answers are not affected.
- **Decided:** the behavior stays as it is. Refusing at once is simple and bounded.
- **To investigate:** how often it happens in real use; whether a short, bounded wait is better than a refusal, within the deadline of 25 s of a voice turn; whether voice should come first; and what several generations at once cost, since synthesis is about three times slower while Ollama generates.
- **Reconsider:** when refusals are noticed in daily use, with a second device, or with tasks that run in the background.
- **Related:** [F1](#follow-up-investigations); [EXP-006](../learning/experiments/EXP-006-Admission-Control-and-Concurrent-Generation.md); [EXP-011](../learning/experiments/EXP-011-Speech-Services.md).

## D16. Voice turns in the standard records

- **Reference:** step D of the [voice diagnostics](../specifications/voice-diagnostics.md#10-steps).
- **Capability:** `voice_turn` in `data/requests.jsonl`, so that Activity lists turns without persistent diagnostics; "never finished" for a turn that Nexus did not survive; a decision whether language probabilities belong there; the experiment `speaking` in the Lab.
- **Decided by Kenneth on 2026-12-29:** not part of Milestone 04. The criteria of 04.3 and 04.4 were changed.
- **What is missing meanwhile:** without persistent diagnostics, a turn is only in the log and, for a short time, in the event history of its device.
- **Moves here:** a turn in the standard file changes neither the number of requests nor the token totals, and never reaches LangSmith.
- **Reconsider:** when diagnostics are turned off in normal operation, for example before the Raspberry Pi.

## D17. Recognition and choice of language

- **Reference:** [EXP-014](../learning/experiments/EXP-014-Household-Languages.md).
- **Known limitation:** Whisper sometimes finds the wrong language or is unsure. Nexus then refuses a real request before the harness sees it, or accepts it and answers in the wrong language. EXP-014 has both, and shows that no single limit corrects them, nor does comparing the configured languages only.
- **To investigate:** a language for each device or speaker; keeping the language of the conversation; another recognition model; and the pause that ends listening, together with [D10](#d10-second-speech-detector-and-comparison) and [D12](#d12-faster-voice-replies).
- **Decided by Kenneth on 2026-12-29:** accepted with this limitation. The rule stays as it is. 0.60 is a local setting for the physical tests, and the default stays 0.85: ten silent wake words would not justify another one.
- **Added on 2026-12-31, for the written chat:** for a translation, the model often names the target as the language of the request. [What that affects](../specifications/milestone-06-llm-router-design.md#known-limitation-the-language-of-a-request-in-the-written-chat). Kenneth decided not to correct it in Milestone 06.
- **Reconsider:** when the diagnostics hold more real turns with probabilities, including wake words without a request.

## D18. Remaining physical validation

- **Reference:** the [session with the Donkey](../specifications/milestone-04-validation.md#6-the-session-with-the-donkey), nine steps of about 25 minutes [estimate].
- **Compared on 2026-12-30** with what Milestone 05 has recorded. Kenneth used the Donkey for it repeatedly, but only the first row was the subject of a recorded result:

| Trial, on the real Donkey in a conversation | Evidence since Milestone 04 | State |
| --- | --- | --- |
| *Reload* and *Save and Reload* | Kenneth confirmed on 2026-12-30 that they work for voices and volumes, and accepted them for the policies of skills. The [specified trials](../specifications/settings-page.md#11-order-and-acceptance) with the end silence and the revision were not recorded. Changing a voice needs no restart any more, so that part has no object | **Partly shown** |
| Interrupting an answer | None | Open |
| Each stopped service | None. Automated tests only | Open |
| Nexus killed during an answer | None | Open |
| Ten wake words without a request, at the limit of 0.60 | None | Open |
| A follow-up across languages | None. Policies change the language of an answer, which is not the same | Open |
| A search for spoken words outside the diagnostic store | None after real use. Automated tests only | Open |

- **Not recorded with the real speech services,** from [04.2](../specifications/milestone-04-speech-services.md#with-the-real-services-synthetic-speech-only), and without a Donkey: the Lab experiments `recognition` and `synthesis` from the terminal in all three languages; each service stopped, so that its experiment ends with `unavailable` while the other one still passes. The nine steps do not contain these two. The second fits steps 6 and 7, which stop the services. **Both are still open.**
- **Decided by Kenneth on 2026-12-29:** deferred to the next development phase, and no condition for closing Milestone 04. The physical validation already made is the accepted baseline. The two trials of 04.2 were added on the same day, with the acceptance of the milestone.
- **Decided by Kenneth on 2026-12-30:** no condition for closing Milestone 05 either. **No open row counts as passed.**
- **Added with the closure of Milestone 06: three of the six directions of translation.** The records of 2026-12-31 show English to Italian, English to Spanish and Italian to English on the Donkey. **Not shown: Italian to Spanish, Spanish to English, Spanish to Italian.** The [evaluation](../../evals/README.md) had all six, but as written text. Kenneth deferred them, and they are no condition for the closure.
- **Risk meanwhile:** these paths are tested with simulations only. A wake word alone may lead to a tone at 0.60, as in turn 6 of [EXP-014](../learning/experiments/EXP-014-Household-Languages.md).
- **Reconsider:** early in the next phase; sooner if the Donkey does not recover, or an answer comes without a request.
- **Added with the closure of Milestone 07, pending:** one request each from the browser and the real Donkey, looked at in *Diagnostics*, *Execution* and *Performance*. Kenneth does this on `main`. Until then, these views were tested with invented records only. **No result is recorded up to the closure of Milestone 08.**
- **Added with the closure of Milestone 08, open:** [web search by voice](../specifications/milestone-08-agentic-execution.md#web-search-for-the-voice) on the real Donkey: the notice, the answer, *stop* during the search, and a wake word during it. And a live chat with tools after the changes of EXP-023 and EXP-024. **Both contact Tavily, so Kenneth decides when.**

## D19. A fourth language

- **Reference:** step 7 of [Milestone 05](../specifications/milestone-05-multilingual-conversation.md#2-steps); what a language needs is listed for [skills](../specifications/milestone-05-spoken-datetime.md#later) and for the [panel](../specifications/milestone-05-multilingual-conversation.md#the-panel-of-languages-and-voices).
- **Capability:** one more spoken language, as the test that Nexus can be extended without a redesign.
- **Included:** a property of each skill with the languages that it supports. Today, a policy may name any language that is turned on. `datetime` has all three, so nothing is wrong yet.
- **Decided by Kenneth on 2026-12-30:** both deferred. The property waits until this test or another concrete requirement shows that it is needed.
- **Known:** Portuguese of Portugal was examined in [EXP-016](../learning/experiments/EXP-016-Spoken-Dates-and-Times.md#portuguese). It needs a speaker from Portugal. The language is not decided.
- **Reconsider:** when a further language is wanted, or with the first skill that does not have all languages.

## D20. Better voices

- **Reference:** [EXP-015](../learning/experiments/EXP-015-Reference-Voices.md); [boundaries of Milestone 05](../specifications/milestone-05-multilingual-conversation.md#5-boundaries).
- **Decided by Kenneth on 2026-12-29:** the voices made with macOS are poor, but good enough for now. Better ones are needed later.
- **Until 2027-01-01, this said:** replace `en-donkey` before the repository is made public or shared, because it is derived from a film character and nobody gave permission. **Decided by Kenneth on 2027-01-01:** the voice stays in the public repository, as a synthetic voice that Kenneth created for this project. It is [not under the MIT License](../../THIRD_PARTY_NOTICES.md#the-donkey-voice). What its source means for the publication was [deferred, and not examined further](#d33-publication-considerations).
- **Known limitation, not decided:** a volume belongs to a language and not to each recording. In a random choice, a voice that is nowhere a default voice speaks at 0 dB, and so may be quieter or louder than the others.
- **Reconsider:** when a source with a licence or consent is found, or when the differences in volume disturb.

## D21. Translation skill

- **State:** **delivered.** Resumed by Kenneth on 2026-12-30 as the [first model-assisted skill of Milestone 06](../specifications/milestone-06-prompt-architecture.md#6-translation-the-first-model-assisted-skill). Its direction is accepted. The skill was registered, tested live and accepted by Kenneth on 2026-12-31. It was not part of Milestone 05.
- **Capability:** Nexus translates what somebody asks for.
- **Model evaluations begin with it,** because its answers come from a model and exact comparisons cannot judge them. They may contribute to [D3](#d3-evaluation-harness), but do not replace what Milestone 03 demands.
- **What had to be settled,** and is, in its specification: how a skill uses a model, which none did before; how it is requested, because exact phrases cannot contain any text; which languages it has, see [D19](#d19-a-fourth-language); and the language that is spoken. The language to translate to is an argument of the skill, and not the same as `RunContext.response_language`; see the [decision](../specifications/milestone-05-multilingual-conversation.md#decisions-about-the-harness).

## D22. Agentic tool execution

- **State:** planned by Kenneth as **Milestone 08, Tools, Tool Registry and Agentic Execution Loop.** Until 2026-12-31 it was Milestone 07. The [specification](../specifications/milestone-08-agentic-execution.md) says what is built. **The [first version](../specifications/milestone-08-agentic-execution.md#the-first-version-in-the-chat), MCP tools in the browser chat, was accepted on 2026-12-31.**
- **Scope frozen on 2027-01-01** by Kenneth. [What was delivered](../specifications/milestone-08-agentic-execution.md#state-at-the-closure), and [what moves to Milestone 09](../roadmap.md#requirements-transferred-from-milestone-08): Activity and LangSmith for runs with tools, usage and costs, the evaluation, and [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14).
- **Stays here, without a milestone:** a tool for *when* questions (idea of Kenneth, 2026-12-31), asking *which one?* with a list if a name such as *Alvarez* fits several people (idea of Kenneth, 2026-12-31), and the days between two dates.
- **Capability:** the model can call tools within a run: permanent tool execution, a tool registry, the agentic loop, and date and time as the first tool.
- **Added by Kenneth on 2026-12-31:** [workspace isolation and sandboxing](../roadmap.md#workspace-isolation-and-sandboxing), because of [issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14). It is investigated before any tool for files or commands. No solution is approved.
- **Proposed by Kenneth on 2026-12-31:** the [scope](../roadmap.md#proposed-scope) also has an MCP client, web search as the first external tool, and evaluation and observability of tools. Tavily MCP is the first experiment, and not an approved provider.
- **Order, decided by Kenneth on 2026-12-31:** MCP first. Managing servers in the frontend and calling their tools in the Lab come before the loop, and need no model.
- **Reference:** [what was considered before the move](../specifications/milestone-06-prompt-architecture.md#11-moved-to-milestone-08), and gaps G7 to G10 in the same document.
- **Reason for deferral:** the prompts have to be in order first, because they tell the model what it can do.
- **Dependencies:** the results of [EXP-019](../learning/experiments/EXP-019-Tool-Calling.md): without thinking, the present model called a needed tool in only 33 of 60 runs. [EXP-023](../learning/experiments/EXP-023-Prompts-for-Tool-Calls.md) showed that this was mostly the prompt; the prompt architecture; **requests whose routing was `uncertain` or `ambiguous` must not reach a model with tools** ([ADR 0010](../adr/0010-composable-routing.md#4-uncertain-requests-may-be-talked-about-and-never-acted-upon)); changes of [ADR 0002](../adr/0002-harness-execution-architecture.md) and [ADR 0004](../adr/0004-inference-provider-contract.md).
- **Milestone 09** has delivered what Activity shows, usage and costs, and the solution of issue #14. The rest is deferred: [D30](#d30-evaluation-of-tools-and-search) and [D36](#d36-the-rest-of-the-agentic-loop).

## D23. Distorted and slower speech

- **State:** reported by Kenneth on 2026-12-30, and **deferred as an investigation.** Until then, no further workarounds for speech synthesis.
- **Reported:** the voice sometimes sounds distorted, and answers seem to take longer than before. **Neither is reproduced or explained.** When the distortion occurs, and with which voice and volume, is not recorded yet.
- **What the stored voice turns of 2026-12-30 show,** five date or time answers of 18 to 33 characters:

| Turn | Recognition | Routing and skill | **Synthesis** | From the end of speech to the answer |
|---|---:|---:|---:|---:|
| 08:53 | 2.85 s | 0.01 s | 4.03 s | 7.7 s |
| 08:53 | 1.65 s | 0.00 s | 4.17 s | 6.6 s |
| 08:54 | 1.52 s | 0.00 s | 3.86 s | 6.2 s |
| 08:54 | 1.60 s | 0.00 s | 5.00 s | 7.4 s |
| 15:06, with composable routing | 1.63 s | 0.00 s | **6.83 s** | 9.2 s |

- **Compared with before:** in [EXP-014](../learning/experiments/EXP-014-Household-Languages.md#waiting-time), a skill answered after 2.1 s. **So the waiting is real for these five, and almost all of it is recognition and synthesis.** The harness took at most 0.01 s, so composable routing is not the cause.
- **Not a fair comparison:** model experiments used the same GPU on this day, the voices have changed since EXP-014, and five turns are few.
- **To investigate:** the same sentences with an idle and with a busy computer; each voice, with and without its volume, which [limits loud samples](../specifications/milestone-05-multilingual-conversation.md); the first request after a pause; the sound as the service returns it against the sound that the Donkey plays.
- **Reconsider:** when it disturbs daily use. *Milestone 06 was accepted without this investigation.*

## D24. Height of the request table

- **State:** found on 2026-12-30 while the routing details were checked, and deferred by Kenneth. **Corrected on 2026-12-31** with the inspection of model calls, which needs the panel beside the table. Table and details keep at least 28 rem, and the page scrolls.
- **Finding:** on the Activity page, voice turns, summary and timeline keep their full height, and the table of requests gets what is left. With five voice turns and a window of 1500 by 900 pixels, this was **0 pixels.** The table cannot be seen, and a row cannot be clicked.
- **Workaround:** a higher window, or a filter that lists fewer voice turns. The keyboard reaches the rows.
- **Probable cause:** `.requests` and `.workspace` in `frontend/css/activity.css` may shrink to nothing (`min-height: 0`).
- **To do:** give the table a smallest height, so that the page scrolls instead, with a browser test that has several voice turns.
- **Reconsider:** with the next change to the Activity page.

## D25. Repeat skill

- **State:** deferred by Kenneth on 2026-12-31. No specification, and nothing is authorized or built.
- **Capability:** *Say that again* repeats the last answer of Nexus, without asking a model.
- **Scope, set by Kenneth:** only the current device and the current conversation. Never an answer that another device or another conversation got.
- **It must not depend on diagnostic retention.** [Stored model calls](../adr/0013-inference-observability-and-diagnostics.md) are off by default, expire, and are there to explain a run. Repeating has to work without them, and must not be a reason to keep more.
- **To settle in its specification:** where the last answer comes from. A skill sees the earlier turns of its conversation in `RunContext.history`, but only as written text. Language, voice and the separate spoken wording are not in it. Also: what to repeat after an interrupted or failed answer, and whether *repeat it slower* or *in Italian* belongs to it.
- **Reconsider:** after Milestone 06.

## D26. Copying many requests at once

- **State:** known limitation, measured on 2026-12-31 after the [independent code review](../specifications/milestone-06-code-review.md#4-copying-many-requests). Kenneth decided to change nothing now.
- **Finding:** *Copy the listed requests as JSONL with stored model calls* asks for each request by itself, and each answer reads the whole history. 200 requests took 4.8 s with the default limit of 10 MB, and 23 s with the largest of 50 MB.
- **Possible improvement:** one endpoint that takes the identifiers of the listed runs and finds all of them in a single pass. One pass over 50 MB took 0.10 to 0.15 s in the same measurement. No index and no other storage are needed. It must have the same rules of access as `GET /api/inference/runs/{run_id}`, and a limit for the size of its answer.
- **Not known:** whether every browser still accepts a copy to the clipboard after 23 s. 7 s was tried and worked in all three.
- **Reconsider:** when somebody waits for a copy, or raises the limit of the history.

## D27. Exceptions of the translation evaluation

- **State:** accepted for now by Kenneth on 2026-12-31, and deferred until after Milestone 06 as [issue #11](https://github.com/kjpou1/hic_svnt_nexus/issues/11), which has the requirements. The [result](../../evals/benchmarks/translation/README.md) is preserved as a historical snapshot. **There is no approved regression baseline.** Nothing is authorized: no new run, no other scoring, and no change to prompts or routing.
- **Known limitations of Nexus:**
  - If the router is not sure, the conversation may translate all the same. Of 12 such answers, 7 had a language that the dataset forbids: **1 explicit exclusion that was violated, and 6 undecided choices** that were answered with both languages.
  - **Seen again on 2027-01-01,** in 4 of 9 answers, among them an excluded language once. [Compared with the earlier runs](../../evals/benchmarks/translation/README.md#the-answers-of-the-conversation-compared-with-157be9d), it is this limitation, and no regression.
  - The language of a request in the written chat is recorded wrongly in 15 of 42 requests, and 19 on 2027-01-01 ([D17](#d17-recognition-and-choice-of-language)), and so a Spanish request was refused in Italian.
- **To do in the evaluation:**
  - Score what the user gets in the end, also if the conversation answers. Today only the decision of the router counts there.
  - Decide what is right for an **undecided** request, such as *into English or Italian*: both languages, a question, or no translation. Keep it apart from an **explicit exclusion**, where the excluded language is wrong in any case.
  - ~~Record that the runner turned `LLMRouter` on.~~ Done with checkpoint 07.3 of [Milestone 07](../specifications/milestone-07-execution-architecture.md#c2-recorded-configuration-of-an-evaluation-g1-g2).
  - Then run it again, and decide about a first baseline.
- **Order:** the expectations and the scoring first, and only then corrections of Nexus. Otherwise nobody can show that they help.
- **Part of R8,** by decision of Kenneth on 2027-01-01, and deferred with it on 2027-01-02: [D30](#d30-evaluation-of-tools-and-search).
- **Reconsider:** with the next work on evaluation, or before a skill that acts, because a request that was declined must not act through another way ([ADR 0010](../adr/0010-composable-routing.md#4-uncertain-requests-may-be-talked-about-and-never-acted-upon)).

## D28. Judging the quality of translations

- **State:** deferred by Kenneth on 2026-12-31.
- **Open:** the judgments of Kenneth and Irene on [EXP-018](../learning/experiments/EXP-018-Translation.md), without knowing the variant, and on the translations of the first evaluation. **Until then, nobody may say that the translations are good.** Programs checked only their form and language.
- **Waits for it:** Teachable Moment 13, *Is the new prompt better?*, and any comparison of the translation prompt with a shorter one.
- **Reconsider:** when both judges have time, and before the translation prompt is changed.

## D29. Execution pipelines and entry points

- **State:** planned by Kenneth on 2026-12-31 as **Milestone 07, Execution Architecture and Reusable Entry Points,** and **resumed** on the same day: see the [specification](../specifications/milestone-07-execution-architecture.md). It is [issue #10](https://github.com/kjpou1/hic_svnt_nexus/issues/10). The issue has the requirements.
- **Capability:** make visible and reusable how chat, Donkey, programs and evaluations enter the same harness, and which configuration applies. This is about how requests enter the harness. [D27](#d27-exceptions-of-the-translation-evaluation) is about how we measure whether it achieves the intended result.
- **Decided by Kenneth on 2026-12-31:** no formal pipeline abstraction.
- **Delivered on 2026-12-31:** see the [handoff](../handoffs/milestone07.md). Milestone and issue were closed on the same day. The live validation of the new views is [pending](#d18-remaining-physical-validation).

## D30. Evaluation of tools and search

- **State:** asked for by Kenneth on 2027-01-01, as R8 of [Milestone 09](../roadmap.md#requirements-transferred-from-milestone-08). **Deferred by Kenneth on 2027-01-02: not begun, and not specified further there.** Everything in this entry stays as it was.
- **Context:** what it requires about conversations with several turns, above all the [conversation about tennis](#a-conversation-about-tennis), is considered when Milestone 10, *Conversation & Context Management*, is defined. Nothing is decided about it yet.
- **Requirement, in the words of the roadmap:** evaluation of agent runs in Nexus, with a threshold that is set before, and replay of stored results.
- **Acceptance criteria:**
  - **The threshold is set before the run.** Proposed as [B13](../specifications/milestone-08-agentic-execution.md#can-wait-until-the-agentic-phase), and never decided: at least 9 of 10 needed calls, and at most 1 of 20 unneeded ones.
  - **Routing:** no request goes to an incorrect skill. [Not met](../../evals/benchmarks/routing/README.md) at the closure of Milestone 08, with 10 of 162 runs.
  - **Replay** by the [rules of extension 2](../specifications/milestone-08-agentic-execution.md#extension-2-fixtures-from-the-experiment-lab): without a matching file, it is an error and never a real call. Saving exists, and replay does not.
- **Capability:** a repeatable check of agentic behaviour, which shows when a change to a prompt, model or tool makes it worse. It covers the choice of a tool, its arguments, the use of its result, follow-ups, failed tools, hidden instructions, private details, sources, and spoken answers.
- **Why:** the [evaluation](../../evals/README.md) covers only routing and translation. Tools and web search were tested in [experiments](../learning/prompt-experiment-method.md), which nobody repeats after a change.
- **What exists:** 109 questions and 8 special cases of [EXP-023](../learning/experiments/EXP-023/part-2-scripts.txt), 31 questions about [recorded searches](../learning/experiments/EXP-022/page/), and their scoring rules.
- **To do:**
  - Turn questions and recorded answers into versioned datasets in `evals/datasets/`, with a fixed date.
  - **Write new held-out questions, and run them only for a final version.** Those of EXP-023 were seen before the final version was chosen.
  - Let somebody other than the author check the expected answers and the scoring. Until now, Claude wrote both.
  - Decide how many *different* questions are needed. Repeated runs of one question are hardly independent.
  - **Turn the one run of [routing with a fake search](../../evals/benchmarks/routing/README.md) into a maintained evaluation,** which scores the route, the answer and the source separately. Today one rule mixes them, and its count differs from the right answers.
  - **Decide what is right for today's date:** `date_calculation` with 0 days gives the right answer, and is not the expected skill.
  - **Examine why two search answers named no source,** and why three requests are routed in another way than in EXP-021.
  - Reuse what the present runner does well: commit, configuration, fingerprints and hashes in every result.
- **Found at the closure of Milestone 08,** and accepted for transfer: [see below](#what-the-closure-of-milestone-08-found).
- **Found with the Donkey in Milestone 09,** and transferred: [searches that were not made](#searches-that-were-not-made-by-voice).
- **Not now:** no general framework, and no restructuring of the present evaluation. No live calls of a paid service: recorded answers are enough.
- **Dependencies:** the scoring of answers of the conversation ([D27](#d27-exceptions-of-the-translation-evaluation)). The storage of content of tools waited for R1 of Milestone 09, which is done. It serves part of [D3](#d3-evaluation-harness), and does not replace what Milestone 03 demands.
- **Reconsider:** before the next change of the model or of the prompts for tools, or when a second tool server is added.

### What the closure of Milestone 08 found

**Accepted by Kenneth on 2027-01-01 for transfer, although the criterion for routing was not met.** Nothing was corrected. Evidence: [routing](../../evals/benchmarks/routing/README.md) and [translation](../../evals/benchmarks/translation/README.md#2027-01-01-third-run-for-the-closure-of-milestone-08).

- **Demonstrated** means: the same request and evaluation, and a worse result in every run.
- **Probable** means: worse than earlier, but the cause, the setup or chance is not excluded.
- **Pre-existing** means: seen in an earlier run too.

| Subject | What was found | Kind |
|---|---|---|
| **Incorrect request language metadata** | Four Italian requests are now recorded with the language of the target, 3 of 3 runs each, and were right in `157be9d`. 19 of 42 requests instead of 15 | **Demonstrated regression.** The other 15: pre-existing |
| **Missing source attribution** | Two questions, 4 of 12 searches. Before, all 12 had a source. The instruction was rewritten in between | **Probable regression.** Cause not proven |
| **Incorrect skill selection, additional requests** | *Oggi quanti ne abbiamo del mese?* to `date_calculation`, and *buen viaje en otro idioma* to `translation`. A third request became uncertain. All 2 of 2, and right in EXP-021 | **Probable regression.** EXP-021 had fewer skills and no tools |
| **Skill overlap of `datetime` and `date_calculation`** | Today's date in EXP-023: 6 runs, and 5 before. The date is right | **Pre-existing.** One run more is no evidence |
| **Translation fallback behaviour** | An excluded language, or one that the conversation chose by itself: 4 of 9 answers ([D27](#d27-exceptions-of-the-translation-evaluation)) | **Pre-existing,** with normal variability. No evidence of a regression |
| **Incorrect factual answers missed by automated scoring** | The days between Christmas and New Year's Eve: wrong in both runs, and counted as right | **Pre-existing** |
| **Limitations of the evaluation criteria** | One rule mixes skill, fact and source. Answers of the conversation, the language metadata and the quality of translations are not scored. Few different questions, written by Claude. No pass mark for translation | **Pre-existing** |

**The strict count fell from 103 to 98 of 108.** Four of the five are the missing sources, and one is another run of the known overlap.

### Searches that were not made, by voice

**Transferred to R8 by Kenneth on 2027-01-02,** from the [validation of 09.2d](../specifications/milestone-09-calls-in-activity.md#validation-of-092d). Three spoken requests to the same running Nexus, each with one tool offered, the web search by Tavily:

| Request | Searched |
|---|---|
| News about Luxembourg | Yes |
| **News about Italy** | **No** |
| **Developments in AI** | **No** |

- **Seen once each.** So nobody knows how often it happens, or why. The tool was offered, and its preparation was short in both cases, so a missing tool is not the reason.
- **For the evaluation:** questions about news, by voice, where a search is expected; whether one was made; and whether an answer without one claims to be current.
- **No prompt is changed now.**

### A conversation about tennis

**Recorded for R8 on 2027-01-02, as reported by Kenneth.** The requests, their number and their records are not written down here, so this cannot be repeated from this entry alone.

| Finding | What is known about it |
|---|---|
| **The router had no history** | **By design:** [LLMRouter does not see earlier turns](../components/routing.md). So a request that only makes sense after an earlier one is judged without it |
| **A request was wrongly classified as `unsupported_action`** | The [design](../specifications/milestone-06-llm-router-design.md#1-in-short) answers it with a fixed sentence and without another model call |
| **A tool was not called where it was needed** | If this was the same request, it follows from the classification: the conversation model, which alone can call tools, was never asked. If not, it belongs to the [searches that were not made](#searches-that-were-not-made-by-voice) |

- **Not established:** whether the missing history caused the classification, and how often this happens.
- **For the evaluation:** conversations with several turns, whose later requests depend on the earlier ones. For each: the decision of the router, whether a tool was called, and the answer. The same later request with its context written out would show what the history changes.
- **Nothing is changed now,** neither prompts nor routing. Whether the router gets history is a decision of its own: it costs time in every request, and may change decisions that are right today.

## D31. Execution sandboxing

- **State:** recorded on 2027-01-01 with the closure of Milestone 08. **Not part of Milestone 09 unless Kenneth decides so.** No solution is approved.
- **Capability:** limits that the operating system or a container enforces on what executed code can do: files, network, processes, memory and time.
- **Why it can wait:** Nexus executes no foreign code. Its only tools belong to servers over HTTP.
- **Blocks:** tools for files or commands, and MCP servers over stdio, which are foreign code with all rights of the user.
- **Not the same as [R1](../roadmap.md#requirements-transferred-from-milestone-08):** ownership prevents accidents between runtimes. It stops no code that ignores the rule.
- **Reference:** [the three things that must not be mixed](../roadmap.md#workspace-isolation-and-sandboxing), and [what the platforms offer](../specifications/milestone-08-agentic-execution.md#security-sandboxing).
- **Dependencies:** R1, and a test on the Mac and the Raspberry Pi.
- **Reconsider:** before the first tool that uses files or commands.

## D32. Open questions about MCP and search

- **State:** left by Milestone 08, and not proposed for Milestone 09.
- **The evaluation EXP-022:** its [nine questions](../learning/experiments/EXP-022-MCP-Tavily.md#6-what-is-still-open) are answered in part. Deferred by Kenneth on 2026-12-31.
- **The choice of a search service** (B11): Tavily is in use, and was never chosen against the [alternatives](../specifications/milestone-08-agentic-execution.md#c8-tavily-as-the-first-server).
- **Thinking for each request** (B2): one trial in EXP-023, no need shown. See also [D7](#d7-voice-controlled-thinking).
- **Agreeing to a single action by voice:** how, and who was it? Before the first tool that changes something.
- **Dependencies:** each contact with Tavily needs the permission of Kenneth.
- **Reconsider:** before a second search service, or when the free credits do not suffice.

## D33. Publication considerations

- **Reference:** [Publication](../publication.md).
- **Found on 2027-01-01** by the audit before the publication, as questions for Kenneth:
  1. The source of the Donkey voice ([D20](#d20-better-voices)), and what it means for sharing it.
  2. Whether complete results of a web search may be published again, by the terms of the search service and the rights of the pages ([EXP-022](../learning/experiments/EXP-022-MCP-Tavily.md)).
  3. Names and results of persons in the experiments.
- **Decided by Kenneth on the same day:** all three are deferred, and are no condition for the publication. **The voice, the artwork, the experimental evidence, the personal references and the Git history stay as they are.**
- **Not decided:** the questions themselves. Nothing here says that they were answered.
- **Risk meanwhile:** what is published can be copied, and cannot be taken back.
- **Reconsider:** if somebody objects, if the terms are examined, or if the voice is replaced.

## D34. Recording the attempts at a busy model

- **State:** found with checkpoint 09.2c on 2027-01-01. Deferred by Kenneth on the same day.
- **Limitation:** if the model is busy after a tool, the loop waits and asks again, for up to `busy_seconds`. Only the attempt with which it gives up is recorded. The waiting may appear as time that no step accounts for, which *Performance* calls *Other*.
- **Not to be concluded:** that there were no such attempts, because the records have none. They cannot show it.
- **Capability:** the run's record says how often the loop asked and how long it waited. *Execution* and *Performance* can show attempts already.
- **Would change:** the loop, and what its record calls a model call. Today, a refusal is none.
- **Reference:** [Execution](../specifications/milestone-09-calls-in-activity.md#execution).
- **Reconsider:** if time that is not accounted for makes a real problem hard to explain, or if several devices often want the model at once ([D15](#d15-shared-access-to-the-model)).

## D35. Complete diagnostic content

- **State:** R2b of Milestone 09. **Deferred by Kenneth on 2027-01-02.** Never begun, and without a specification.
- **Limitation:** for a request with tools, the diagnostics have only the content of routing and of the first model call for the answer. **The content of each tool, and of each later model call, is not stored,** on purpose. *Diagnostics* [says so](../specifications/milestone-09-calls-in-activity.md#why-content-is-missing).
- **Capability:** *Diagnostics* shows what was asked and answered in each step of a run.
- **Would change:** the loop, which never hands this content over, and `createInspection` on the page.
- **Conditions:** the requirements of R1 that concern it, which are met: one owner for each storage, and limits that nobody else can shorten. **The content is sensitive.** Until now, arguments and results of tools are in no record, no log and no export.
- **Dependencies:** [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md) and its rules for storing text: off by default, and deleted after a limited time.
- **Reason for deferral:** the metadata was enough to explain the runs so far.
- **Reconsider:** if a wrong answer after a tool cannot be explained without the content.

## D36. The rest of the agentic loop

- **State:** R9 of Milestone 09. **Conditional by decision of Kenneth, each part only after a real need was shown. Deferred on 2027-01-02,** because none was.
- **Parts,** from Milestone 08:

| Part | From | Decided before |
|---|---|---|
| A registry with native tools | 08.9, B4 | A `ToolRegistry` apart from skills was approved. Today `offer` takes its place, and date and time are skills |
| Effects of a tool: reads, sends outside, changes | B7 | Replaced by a permission of a person for each tool |
| Sources as a field of their own | B10 | Approved, from the result. Today the model writes them into the text, and [4 of 12 searches](#what-the-closure-of-milestone-08-found) had none |
| More than one tool after a result | | **The limit is a [rule of security](../specifications/milestone-08-agentic-execution.md#security-in-phase-2), and no gap.** A page could otherwise make the model send parts of the conversation |

- **Dependencies:** [D31](#d31-execution-sandboxing) before any tool that uses files or commands. For the last part, a solution for that risk.
- **Reconsider:** each part by itself, when a concrete request cannot be served without it.

## D37. Comparison of local and cloud models

- **State:** planned as new in Milestone 09. **Deferred by Kenneth on 2027-01-02.** Not begun.
- **Capability:** comparing models by quality, latency and cost.
- **Ready since Milestone 09:** tokens, cost and duration of each request, and [prices in a profile](../adr/0018-cost-of-model-calls.md).
- **Dependencies:**
  - [D30](#d30-evaluation-of-tools-and-search), because quality has to be measured.
  - An adapter for a paid service: [D6](#d6-additional-adapters).
  - The [blockers for paid inference](#blockers-that-are-not-deferred), among them the usage of failed calls.
- **Rules:** **each paid call needs an authorization,** and private text must not leave unnoticed.
- **Reconsider:** after D30, or before a paid provider is chosen.

## D38. Open validation of Milestone 09

**Accepted by Kenneth on 2027-01-02 as limitations of the closure. None of them counts as passed.**

- **Linux:** neither the deployment nor the lock of the [workspace](../specifications/milestone-09-workspaces.md#known-limits) was tried there, nor on a Raspberry Pi. **Check both before Nexus is deployed on one** ([D8](#d8-inference-beyond-this-computer)).
- **An unexplained failure in WebKit:** `test_distribution_is_the_whole_and_counts_nothing_twice[webkit-1600-cancelled conversation]` [failed once](../specifications/milestone-09-calls-in-activity.md#validation-of-092b) on 2027-01-01, and passed in every later run. Its message was lost, and its cause is unknown. **If it comes back, keep the message** before anything is repeated.

## Follow-up investigations

The live investigations of stage 03.2B.4 are concluded, but left three questions open. All concern [section 6.4](../specifications/milestone-03-inference.md#64-checkpoint-032b--native-ollama-adapter). They were postponed until telemetry could provide better evidence. It now exists, but the investigations stay deferred: no work on them is authorized. The demonstration of 03.2B.5C showed four overlapping runs without waiting, which explains neither F1 nor how the GPU divides its work. Integration does not depend on their answers. It does depend on the [blockers](#blockers-that-are-not-deferred), which stay unchanged.

| | F1. Intermittent serialization | F2. After a cancellation | F3. Recovery after a timeout |
| --- | --- | --- | --- |
| **Issue** | [issue #5](https://github.com/kjpou1/hic_svnt_nexus/issues/5) | [issue #6](https://github.com/kjpou1/hic_svnt_nexus/issues/6) | [issue #7](https://github.com/kjpou1/hic_svnt_nexus/issues/7) |
| **Evidence** | [EXP-006](../learning/experiments/EXP-006-Admission-Control-and-Concurrent-Generation.md) | [EXP-007](../learning/experiments/EXP-007-Cancellation-and-Timeout-Recovery.md) | [EXP-007](../learning/experiments/EXP-007-Cancellation-and-Timeout-Recovery.md) |
| **To find out** | Why admitted requests were once generated one after another | Whether Ollama stops computing, and how throughput recovers | Whether a client recovers after a timeout while the model loads |
| **Decided** | The limit of four stays, as an upper bound and not as a promise of parallel service | Nexus never claims that upstream work has stopped | `read_timeout` stays at 30 s by default; no automatic retries |
| **Not established** | The cause | Whether computation stops | Recovery on the same client, and whether loading starts again each time |
| **Depends on** | Text integration and telemetry (D1), and a way to reproduce it | Text integration and telemetry (D1), and direct evidence such as Ollama's log or GPU activity | Text integration and telemetry (D1), and a repetition on one client with a sufficient timeout |
| **Reconsider when** | Telemetry is available; sooner if it happens again | Telemetry is available; sooner if abandoned work slows down other requests | Telemetry is available; sooner if a client fails to recover. The blocker about exhausted connections is separate, and still applies **before activation** |
| **Related** | [EXP-002](../learning/experiments/EXP-002-Local-Inference-Concurrency-and-Mixed-Workloads.md) | [ADR 0004](../adr/0004-inference-provider-contract.md) | [Teachable Moment 05](../learning/Nexus-Teachable-Moment-05-Ollama-Adapter.md) |

## Test maintenance

| Item | T1. Unsupervised tasks in tests |
| --- | --- |
| **Source** | Independent review of [03.4A](../specifications/milestone-03-inference.md#closure-record-for-034a), 2026-12-28; not blocking |
| **Status** | The two tests named below use `running()` since checkpoint 03.2B.5A. **Still open:** older tests with the same pattern, found then: four in `tests/unit/test_engine.py`, about cancellation of the consuming task, and two in `tests/integration/test_conversations_api.py`, about a busy conversation and about shutdown |
| **Finding** | `test_conversation_is_busy_during_an_answer_and_others_are_not` in `tests/unit/test_generation.py` and `test_busy_model_affects_neither_skills_nor_devices` in `tests/integration/test_inference_api.py` call `asyncio.create_task` directly. If an assertion fails, the task may outlive its test |
| **To do** | Use `running()` from `tests/fixtures/tasks.py`, as other tests do |
| **Reconsider** | With the next change to these tests |

| Item | T2. Type error in a browser test |
| --- | --- |
| **Source** | Checks of composable routing, 2026-12-30. Exists since `b8a352b` |
| **Finding** | `uv run --group browser pyright -p tests/frontend` reports one error in `tests/frontend/test_settings.py`, line 396 on 2026-12-31: `post_data_json` may be `None`. The ordinary `uv run pyright` does not cover this folder. **The test itself passes** |
| **To do** | Check for `None` before the value is kept |
| **State** | **Corrected on 2026-12-31** with `1e0f176`. Playwright returns `None` for a request without a body. The test now requires one, which it did silently before. Pyright has no finding in this folder any more |

| Item | T3. Disabled filters in Firefox after a reload |
| --- | --- |
| **Source** | [Review by Claude for Milestone 07](../specifications/milestone-07-code-review.md#2-disabled-filters-in-firefox), 2026-12-31 |
| **Finding** | *Find run* disables the other filters, and Firefox might restore that after a reload. **Not reproduced** in three browsers, with a control |
| **Decision** | No change for something that nobody has seen |
| **Reconsider** | If filters are ever disabled while the field *Find run* is empty |

## Maintaining this register

- Add an entry when work is deliberately postponed, with the fields used above.
- Put the requirements in a specification or ADR first, and link to them.
- When work resumes, link to its specification and mark the entry as resumed. Do not delete it.
- Moving anything out of the blockers needs a change of its source, approved by Kenneth.
