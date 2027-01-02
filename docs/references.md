# References

External sources that Nexus learned from or depends on, and what was taken from each. Links and licenses were checked on 2026-12-27, except those under [Model inference](#model-inference).

These are engineering references, not specifications. Nexus adopts a pattern when it solves a Nexus problem. The authoritative design is in `docs/specifications/` and `docs/adr/`.

## Agent harness design

Consulted for [Milestone 02](specifications/milestone-02-agent-harness.md).

### Claude Code From Source

- Book: <https://claude-code-from-source.com/>
- Repository: <https://github.com/alejandrobalderas/claude-code-from-source>
- **What it is:** a third-party, reverse-engineered account of Claude Code. It is not Anthropic documentation, and its code blocks are illustrative pseudocode, so treat its details as unverified.
- **Read so far:** chapters on [state](https://claude-code-from-source.com/ch03-state/), the [agent loop](https://claude-code-from-source.com/ch05-agent-loop/), [tools](https://claude-code-from-source.com/ch06-tools/) and [concurrency](https://claude-code-from-source.com/ch07-concurrency/). Not read: chapters 1, 2, 4, and 8 onward. Their titles and one-line summaries were checked in the public table of contents on 2026-12-28, for the [study progress](learning/agent-harness-engineering.md).
- **Read on 2026-12-29,** at `a6d5e45`, in parts: chapters 1, 4, 11, 12 and 17, and chapter 5 again. How each compares with Nexus is in the [study record](learning/agent-harness-engineering.md).
- **Read on 2026-12-30,** at the same commit, for [Milestone 06](specifications/milestone-06-prompt-architecture.md#5-prompt-architecture): chapter 4 from *System Prompt Construction* to the end, chapter 9, and of chapter 8 only the passages about prompts, found by searching. Chapters 5 and 6 again and completely, for the [routing design](specifications/milestone-06-routing-design.md).
- **Searched on 2026-12-31,** in the copy from the day before, for [ADR 0013](adr/0013-inference-observability-and-diagnostics.md): chapters 4, 5 and 6, for tracing, correlation and validation. Matching passages were read again, after the design.
- **Read on 2026-12-31,** at the same commit, for the draft of [Milestone 08](specifications/milestone-08-agentic-execution.md#learning-material): chapters 6 and 15 completely, and chapter 5 in parts. Twelve chapters were searched for sandboxes. What chapter 15 says about sessions is out of date since MCP 2026-07-28.
- **License:** GitHub detects none. Use it for ideas; do not copy its text or code.

How its description compares with Nexus:

| Topic | Claude Code, according to the book | Nexus, Milestone 02 |
|---|---|---|
| Execution | An async generator that loops between model and tools | An async generator that makes one pass and executes at most one skill |
| Result | The generator's return value | The last event, because Python async generators cannot return a value |
| State | Loop state for each query | Local variables and an immutable `RunContext` for each run |
| Tools | Some run concurrently, decided per call | One skill, so no concurrency within a run |
| Cancellation | A hierarchy of abort controllers | Cancellation of the consuming `asyncio` task |

Async generators were already proposed in `AGENTS.md`; the book supported that choice rather than being its only source.

### Agent Harness Engineering course

- Repository: <https://github.com/coderonfleek/harness-course-build>
- **What it is:** the project repository of a course that builds an agent harness from scratch. The course is study material for the [learning notes](learning/Nexus-Teachable-Moment-01-Async-Harness.md).
- **Read for Milestone 02:** the README only, which does not describe the loop. The course code did not inform the engine.
- **Used for the learning notes:** the course curriculum. [Teachable Moment 01](learning/Nexus-Teachable-Moment-01-Async-Harness.md) names sections 2, 3, 5 and 10. [Teachable Moment 02](learning/Nexus-Teachable-Moment-02-Raw-Inference.md) relates to section 3, lessons 15, 17 and 18. Those lessons were identified from the curriculum that Kenneth supplied; the full lectures were not independently inspected for the note.
- **Checked on 2026-12-28:** the README and the names of the files, for the [study progress](learning/agent-harness-engineering.md). The repository has no list of lessons. Its README speaks of nine chapters, while the notes name a section 10, so its numbers may not be those of the curriculum.
- **Read on 2026-12-29,** at `0a71804`, in parts: the loop, configuration, tools, compaction, memory, subagents and sandbox in `harness/`, and the notes of lessons 2.4 and 9.4. The lectures were not seen. Its numbers of lessons seem to be one lower than the sections of the curriculum [assumption]. See the [study record](learning/agent-harness-engineering.md).
- **Read on 2026-12-30,** at the same commit, for Milestone 06: the note of lesson 2.4 again, the prompts `system.txt`, `subagent.txt` and `compaction.txt`, and how `agent.py`, `subagents.py` and `compactor.py` load them.
- **Read on 2026-12-31,** at the same commit, for [workspaces and isolation](learning/agent-harness-engineering.md#14-workspaces-and-isolation): `tools/filesystem.py`, `tools/bash.py`, `sandbox/` and `config.py` in `harness/`, and the notes of lessons 2.4, 3.3, 3.5 and 4.3. Other files were only searched for the words. The lectures were not seen, and nothing was executed.
- **License:** GitHub detects none. Do not copy its code.

### OpenClaw

- Documentation: <https://docs.openclaw.ai/tools/mcp>, <https://docs.openclaw.ai/cli/mcp/registry>
- Repository: <https://github.com/openclaw/openclaw>
- **What it is:** a personal agent platform that can use MCP servers. Its documentation describes its current state, and not a standard.
- **Read on 2026-12-31,** at `f3ac06b`, for the draft of [Milestone 08](specifications/milestone-08-agentic-execution.md#c9-openclaw-as-a-reference): both pages, `src/config/mcp-config.ts` and `src/cli/mcp-cli-probe.ts`. The code of its connections was not read, and nothing was executed.
- **Taken from it, as a proposal:** saved is not reachable, a test uses the production parts, and a disabled server stays saved. **Not taken:** all tools offered by default, stdio, lasting connections and commands. The comparison is in the specification.
- **License:** MIT. No code was copied.

## Model inference

For [Milestone 03](specifications/milestone-03-inference.md), checkpoint 03.1B. The experiments are recorded in [Teachable Moment 02](learning/Nexus-Teachable-Moment-02-Raw-Inference.md). A supplementary comparison is in [EXP-001](learning/experiments/EXP-001-Local-Model-Comparison.md). "Consulted" means that the relevant part was used, not that the source was read in full. No licenses were checked for these sources.

**Consulted**

| Source | Part used | When |
|---|---|---|
| [Ollama: chat API](https://docs.ollama.com/api/chat) | Documentation of the endpoint used in every experiment | During the experiments |
| [Ollama: generate API](https://docs.ollama.com/api/generate) | Retrieved excerpts; the endpoint itself was not used | During the experiments |
| [Ollama: Modelfile](https://docs.ollama.com/modelfile) | Sampling parameters | During the experiments |
| [Ollama: CLI](https://docs.ollama.com/cli) | `ollama ps` and `ollama stop`, checked by ChatGPT | Final review of the note |
| Source code of the installed HTTPX 0.29.0 | What `trust_env` and `follow_redirects` do | Documentation review of the note |

**Consulted for EXP-001**

| Source | Part used |
|---|---|
| [Qwen3.5 in the Ollama catalog](https://ollama.com/library/qwen3.5) and its [4B page](https://ollama.com/library/qwen3.5:4b) | Information about the model that was tested |
| [Ollama issue #18125](https://github.com/ollama/ollama/issues/18125) | The discussion of the context length reported by the MLX runner while a model stays loaded. It is a third-party report; it does not establish whether the installed version enforces a context limit. |

**Consulted for checkpoint 03.1C**

The experiments are recorded in [Teachable Moment 03](learning/Nexus-Teachable-Moment-03-Streaming-Inference.md). That note reports that the Ollama pages, or excerpts of them, were consulted during the study. The documentation review did not open them, so their links and content were not checked again.

| Source | Part used |
|---|---|
| [Ollama: streaming](https://docs.ollama.com/capabilities/streaming) | Background on streamed responses |
| [Ollama: OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility) | Background on the compatible API |
| [Ollama: OpenAI-compatible chat completions](https://docs.ollama.com/api/openai-chat-completions) | Background on the endpoint used in the SSE experiments |
| [Ollama: thinking](https://docs.ollama.com/capabilities/thinking) | Background on the options that disable thinking |
| Source code of the installed HTTPX 0.29.0 | How `aiter_lines()` splits lines; read and tested during the documentation review |

**Cited for checkpoint 03.2A**

[Teachable Moment 04](learning/Nexus-Teachable-Moment-04-Inference-Provider-Contract.md) reports that relevant passages were consulted while the provider contract was discussed. The design review did not open these pages, so their links and content were not checked again. No cloud service was called.

| Source | Part used |
|---|---|
| [OpenRouter: API overview](https://openrouter.ai/docs/api_reference/overview) and [usage accounting](https://openrouter.ai/docs/cookbook/administration/usage-accounting) | Token counts and reported cost |
| [OpenAI: Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) | Usage in a separate chunk at the end of a stream |
| [Anthropic: streaming](https://platform.claude.com/docs/en/build-with-claude/streaming) and [prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) | Cumulative usage, and separate counts for cached input |

## Voice terminal

Consulted for [Milestone 01](specifications/milestone-01-validation.md). How both work together, from the firmware's source files to Nexus, is in [Wyoming and the voice execution flow](learning/donkey-wyoming-voice-flow.md).

| Source | Used for | License |
|---|---|---|
| [Echo Dot Assist](https://github.com/Gamer92000/echo-dot-assist) | Firmware of `donkey-01`. Its behavior is the model for the simulated satellite in `tests/fixtures/satellite.py`. | MIT |
| [Wyoming](https://github.com/OHF-Voice/wyoming) | Protocol between Nexus and voice terminals, and the `wyoming` package Nexus depends on. | MIT |

## Leases

Cited in [Teachable Moment 08](learning/Nexus-Teachable-Moment-08-Borrowing-and-Leasing.md), 2026-12-28. **Only search results and excerpts were seen; neither text was read.** They place our design among known patterns, and did not inform it.

| Source | Cited for |
|---|---|
| [Gray and Cheriton: Leases, SOSP 1989](https://dblp1.uni-trier.de/rec/conf/sosp/GrayC89.html) | The lease as access with a time limit |
| [Kleppmann: How to do distributed locking, 2016](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html) | A paused client whose lease has expired, and fencing |

## Prompts and routing

Read on 2026-12-30 for [Milestone 06](specifications/milestone-06-prompt-architecture.md). No code was copied.

| Source | Read | Used for | License |
|---|---|---|---|
| [Ollama, renderer for `qwen3.5`](https://github.com/ollama/ollama/blob/v0.40.21/model/renderers/qwen35.go), tag `v0.40.21` | `Render`, and how `renderer.go` selects it | The order of tools and system prompt, in [Teachable Moment 11](learning/Nexus-Teachable-Moment-11-A-Prompt-Is-Built.md) | MIT |
| [semantic-router](https://github.com/aurelio-labs/semantic-router), at `4520e93` | Most of the README, not the documentation or the code | An explanation in [Teachable Moment 14](learning/Nexus-Teachable-Moment-14-From-Utterance-to-Skill.md). Not used, and not tried | MIT |
| [semantic-router, website](https://www.aurelio.ai/semantic-router) | The page, showing version 0.1.16 | Same. Named by Kenneth | MIT |
| [Routed](https://github.com/bshea-1/Routed), at `ffc9b00` | The first part of the README: architecture, tuning, evaluation | Same. Named by Kenneth. Not used, and not tried | MIT |

Further research on routing belongs to the separate project `decision-routing-lab`.

## Development methodology

For the term *agentic engineering*, which Kenneth chose on 2027-01-02 in place of *vibe engineering*. Both were named by Kenneth and read on the same day. They describe how software is developed with AI agents, and did not inform the harness. No licenses were checked, and nothing was copied.

| Source | Read | Used for |
|---|---|---|
| [Simon Willison: Vibe engineering](https://simonwillison.net/2025/Oct/7/vibe-engineering/), 2025-10-07 | The article | The origin of our earlier term. Its update of 2026-02-23 says that *agentic engineering* seems to prevail |
| [IBM: What is agentic engineering?](https://www.ibm.com/think/topics/agentic-engineering), 2026-02-27 | The definition, the comparison with vibe coding and the workflow, not the whole page | The meaning: agents do much of the work, and people direct, review and validate it |

## Background reading

Documentation for the mechanisms the harness and API rely on. These links are for study; they are not a record of what was read during implementation.

| Source | Relevant to |
|---|---|
| [Python: coroutines and tasks](https://docs.python.org/3.12/library/asyncio-task.html) | `asyncio.timeout`, cancellation, `Task.cancelling()` and `Task.uncancel()` |
| [Python: contextlib](https://docs.python.org/3.12/library/contextlib.html) | `aclosing` and `asynccontextmanager` in `harness/engine.py` |
| [PEP 525: asynchronous generators](https://peps.python.org/pep-0525/) | Why they cannot return a value, and how they are finalized |
| [FastAPI: dependencies with yield](https://fastapi.tiangolo.com/tutorial/dependencies/dependencies-with-yield/) | Claiming a conversation before the response starts ([ADR 0001](adr/0001-http-streaming-for-conversations.md)) |
| [NDJSON](https://github.com/ndjson/ndjson-spec) | The format of the event stream |

## Adding a reference

Record what the source is, which parts were read, what Nexus took from it, and its license. Say so when a source was considered but not used.
