# ADR 0006: optional export of request records to LangSmith

Status: accepted by Kenneth Pouncey, 2026-12-28, for checkpoint 03.2B.5C. It is implemented, and Kenneth demonstrated it live on the same day. ChatGPT's independent static source-code review found the architecture sound; its [findings](../specifications/milestone-03-inference.md#independent-review-of-032b5b-and-032b5c) are corrected.

**Amended by [ADR 0008](0008-local-diagnostic-content.md):** what was said in voice turns may be stored on this computer, apart from these records, if somebody turns that on. For the records, the log and LangSmith, decision 1 stays unchanged.

## Context

Nexus records each request once ([section 6.6](../specifications/milestone-03-inference.md#66-checkpoint-032b5a--request-records)) and can store the records in a file (section 6.7). Overlapping requests are hard to understand from lines of text. LangSmith displays them as traces, but it is a cloud service, and its SDK is a new dependency.

## Decisions

1. **Observability preserves privacy by design: Nexus records how a request was processed, never what was said.** Messages, answers, reasoning and prompts have no place in a record, so nothing has to be filtered out before the export. Inputs and outputs in LangSmith stay empty, and no setting changes that. What is sent is operational metadata; [below](#content-and-metadata) is what it can still reveal.
2. **LangSmith is a second destination, not a second instrumentation.** The exporter gets the same checked JSON lines as the file, through the same kind of bounded queue and thread. It can therefore send nothing that the file could not hold.
3. **The destination is fixed in the code:** `https://eu.api.smith.langchain.com`. A setting could send records to another region by mistake. For the same reason, proxies named by the environment are ignored.
4. **Only tracing-only keys are accepted**, recognized by their documented prefix `lsv2_tr_`. A stolen key can then submit traces, but read nothing.
5. **The SDK sends, but does not queue.** Its background processing has its own threads, reads limits from the environment and has no time limit that we control. Nexus calls its blocking `multipart_ingest` from the thread that already exists.
6. **The SDK is an optional extra**, `langsmith`, imported only when the export is enabled. Developers get it for the tests.
7. **A missing key or package does not stop Nexus.** The log says why nothing is sent. This differs from inference, where a wrong configuration prevents the start, because nobody depends on the export for answers.

## Content and metadata

| | Conversation content | Operational metadata |
|---|---|---|
| What | Messages, answers, reasoning, system prompt | Times, durations, token counts, outcomes, names of model and skill, identifiers |
| Recorded | Never | Yes |
| Sent to LangSmith | Never | Only if the export is enabled |

**Metadata is pseudonymous, not anonymous.** The conversation's identifier is random and says nothing about a person or topic. But it is sent as `thread_id` with every request of the conversation, so:

- LangSmith can put these requests together, and show when and how much somebody used that conversation;
- the same identifier is in the local file and in the addresses of the API, so whoever has both sides can connect them. The run's identifier also connects a trace to the log;
- no identifier connects different conversations, but times and habits may, above all in a household with few users.

This is accepted, because a conversation could not be followed without it. The export is off by default for the same reason.

## Alternatives

- **The SDK's `@traceable` or `RunTree` in the engine:** a second instrumentation, which would record inputs and outputs unless told otherwise, and make the harness depend on LangSmith.
- **Recording text and masking it before the export:** one overlooked case would send a conversation. It would also put text into the local file.
- **Leaving out the conversation's identifier, or replacing it for the export:** less linkable, but the requests of a conversation could not be followed, or not be compared with the local file. This remains possible if the export is used more widely.
- **Plain HTTP requests with HTTPX:** no new dependency, but the format of the service would be ours to maintain. The SDK was required.
- **OpenTelemetry:** more dependencies, and nothing else needs it yet.

## Evidence

- **Live:** five successful requests, four of them overlapping, appeared as five traces. The one shown in detail has its children, model, latency and tokens, and no inputs and outputs. See [section 6.8](../specifications/milestone-03-inference.md#evidence-for-032b5c).
- **Automated only:** everything that goes wrong, and the content of all other parts of a trace.
- **Not verified:** how LangSmith stores, processes or deletes the data.

## Consequences

- The extra installs 14 packages, among them further HTTP libraries, such as `requests`.
- The version is limited to `0.18.x`, because the exporter relies on the SDK reporting failures only through a callback.
- Metadata leaves this computer once the export is enabled: when somebody used Nexus, for how long, and with which model.
- To use another region, a self-hosted service or a proxy, the code has to change.
