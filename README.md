# Hic Svnt Nexus

**Same body. New brain. My rules.**

![Comic book cover, titled Alexa Lobotomy, It's alive! A laughing scientist raises both hands behind an opened Echo Dot with a glowing brain of circuits.](docs/images/alexa-lobotomy.webp)

## Introduction

Hic Svnt Nexus is an open-source, local-first personal intelligence platform and a real-world project for learning agent harness engineering, developed using **agentic engineering**.

The project started with a simple idea: **what if we gave our Amazon Echo Dots a lobotomy, removed their dependency on Alexa, and gave them a brain of our own?**

Reclaiming the hardware was only the beginning.

Nexus is designed to bring together artificial intelligence, deterministic programming, skills, external tools, personal knowledge and household automation within an independent, extensible intelligence and orchestration platform.

Beyond building a personal assistant intended for everyday use, the project provides a practical environment for understanding how modern agent harnesses are designed, implemented, tested and evaluated.

Rather than learning these concepts through isolated examples, we explore them through the engineering challenges of a real, evolving software system.

**Read the companion book:** [Building Hic Svnt Nexus — A Practical Journey into Agent Harness Engineering](docs/book/README.md)

## The name

- **Hic Svnt** — inspired by the Latin phrase *Hic sunt dracones*, meaning *Here be dragons*. It represents exploration, experimentation and venturing into uncharted territory.
- **Nexus** — the connection point between people, intelligence, knowledge, devices and services.

## Enter Donkey

*An open-source personal assistant with absolutely no affiliation with Alexa, and an unfortunate tendency to talk.*

> Alexa had the hardware. Donkey has the personality.

What began as an experiment to liberate an Amazon Echo Dot from its cloud dependencies evolved into a broader exploration of independent AI assistants.

Three identities emerged along the way:

- **Alexa Lobotomy** — liberating the hardware.
- **Hic Svnt Nexus** — the intelligence and agent harness.
- **Donkey** — the personality and voice companion.

**Nexus is the brain. Donkey is the mouth.**

Named after Shrek's talkative, loyal and endlessly curious companion, Donkey is learning to converse in multiple languages, starting with English, Italian and Spanish, with French and Portuguese to follow.

Our reclaimed second-generation Echo Dot is the first voice terminal of the project, connected to Nexus through the Wyoming protocol. It is not a hardware requirement.

One hardware liberation, one independent intelligence, and one very multilingual donkey.

**Because intelligence doesn't have to take itself too seriously.**

## The four pillars

### Real-world application

Build a useful, private and extensible personal intelligence platform intended for everyday use. Real requirements drive the architectural decisions and engineering challenges of the project.

### Agent harness engineering

Learn how agent harnesses work by designing and implementing one from the ground up.

The project draws inspiration from [Claude Code From Source](https://claude-code-from-source.com/), the [Agent Harness Engineering course](https://github.com/coderonfleek/harness-course-build) and other engineering resources.

We study existing approaches, consider their applicability to Nexus, adapt them to our requirements and develop independent solutions where appropriate.

### Agentic engineering

Nexus is developed using agentic engineering, a human-led approach in which AI agents carry out engineering work under disciplined software engineering practices. This is how we develop Nexus, while agent harness engineering is the discipline we study and apply.

AI agents participate throughout the engineering lifecycle, including research, architecture, design, implementation, testing, code reviews and documentation.

The human retains ownership of the project's direction, requirements, priorities, architectural decisions, engineering standards, validation and final acceptance.

The objective is not merely to accelerate software development with AI, but to explore how human judgment and artificial intelligence can work together to engineer complex, reliable software systems.

### Evidence-driven engineering

Architectural decisions should be informed by evidence rather than assumptions.

Nexus uses controlled experiments, automated testing, model evaluations, performance measurements and real-world validation to investigate engineering questions and guide its development.

Successful approaches, failed experiments, unexpected results and known limitations are all considered valuable learning outcomes.

## Guiding principles

- **Intelligence on demand.** Use deterministic logic for predictable tasks, specialized decision models where beneficial, and general-purpose language models when reasoning is needed.
- **Local-first, cloud-optional.** Keep processing and data local where practical, while allowing explicitly configured external services when they provide a meaningful advantage.
- **Hardware-independent.** Support voice terminals and other interfaces without tying the assistant to particular hardware.
- **Provider-independent.** Keep speech recognition, speech synthesis, AI inference and external service integrations behind replaceable interfaces.
- **Multilingual by design.** Treat language and voice selection as architectural concerns rather than application-specific additions.
- **Observable by design.** Make execution paths, routing decisions, model interactions, tool calls, failures and performance inspectable.
- **Explicit execution boundaries.** The harness controls which capabilities are available, what actions are permitted and how they are executed.
- **Extensible.** Integrate new skills, tools, devices, models, knowledge sources and services through well-defined interfaces.
- **Evaluation-driven.** Measure correctness, reliability, latency, resource utilization and inference costs to guide engineering decisions.
- **User-controlled.** Maintain human ownership of configuration, permissions, data and external service access, without requiring an Amazon account, Alexa cloud service or Home Assistant installation.

The central philosophy is to **use only as much intelligence as the task requires, while maintaining control over privacy, reliability, performance and cost.**

## Intelligence on demand

Not every request requires a language model, and not every problem requires agentic execution.

Nexus is designed to support different levels of intelligence depending on the nature of the task.

| Execution approach | Example |
|---|---|
| Deterministic execution | Current time, date and date calculations |
| Model-assisted routing | Identifying a suitable skill and its arguments |
| Model-assisted skills | Translation |
| Conversational inference | General questions and conversation |
| Agentic execution | Retrieving information through authorized external tools |

The objective is to select an appropriate execution approach rather than use the most powerful or complex one by default.

This allows us to investigate the trade-offs between deterministic programming, specialized decision models, local inference and cloud-based intelligence.

## Architecture

Nexus separates user-facing interfaces from the intelligence and execution capabilities of the system.

Browser interaction, voice terminals, evaluation runners and Python programs access a common execution architecture.

The harness coordinates routing, skills, conversation state, inference, tool execution and observability, while keeping speech processing, device communication and external integrations behind their respective interfaces.

```mermaid
flowchart TD
    Browser[Browser Chat]
    Voice[Voice Terminals]
    Eval[Evaluation Runners]
    API[Python Programs]

    Browser --> Runtime
    Voice --> Runtime
    Eval --> Runtime
    API --> Runtime

    Runtime[Nexus Runtime] --> Harness[Agent Harness]

    Harness --> Routing[Routing]
    Harness --> Context[Conversation Context]
    Harness --> Observation[Observability]

    Routing --> Skills[Skills]
    Routing --> Inference[Model Inference]
    Routing --> Agent[Bounded Agentic Execution]

    Skills --> Deterministic[Deterministic Skills]
    Skills --> Assisted[Model-Assisted Skills]
    Assisted --> Inference

    Agent --> Inference
    Agent --> Tools[Authorized Tools]
    Tools --> MCP[MCP Servers]

    Observation --> Diagnostics[Diagnostics]
    Observation --> Execution[Execution]
    Observation --> Performance[Performance]
```

This diagram provides a conceptual overview. The detailed [architecture documentation](docs/architecture.md) describes the actual components, runtime ownership, execution contracts and entry points.

## Current capabilities

Nexus is under active development. The following reflects the capabilities delivered through Milestone 08.

| Capability | Status |
|---|---|
| Shared agent harness and execution architecture | Implemented |
| Browser-based conversational interface | Implemented |
| Wyoming voice terminal integration | Implemented |
| Local inference through Ollama | Implemented |
| Deterministic phrase routing | Implemented |
| Model-assisted routing | Implemented |
| Date, time and date calculation skills | Implemented |
| Model-assisted translation | Implemented |
| English, Italian and Spanish voice interaction | Implemented. [Cannot be reproduced from public sources yet](docs/installation.md#voice) |
| Configurable language and voice policies | Implemented |
| MCP server registration and discovery | Implemented |
| Per-tool agent and voice permissions | Implemented |
| Manual MCP execution through the Experiment Lab | Implemented |
| Bounded agentic tool execution | Initial implementation |
| Execution diagnostics and performance visualization | Implemented. Content of tools and later model calls [is not stored](docs/roadmap/deferred-work.md#d35-complete-diagnostic-content) |
| Token usage, estimated model cost and configured tool credits | Implemented |
| Model and routing evaluation | Partial implementation |
| Advanced context management | Planned |
| Persistent memory and personal knowledge | Planned |
| Runtime and storage isolation | Implemented. Not validated on Linux |
| Enforced execution sandboxing | Planned |
| Inference and speech services on another computer | Planned |
| Cloud inference adapters | Planned |
| Household automation | Planned |
| Subagents and coordination | Future exploration |

Implemented capabilities remain subject to their documented limitations. In particular, agentic tool execution is currently bounded, routing reliability remains an active engineering concern, and some physical voice validation is outstanding.

**Milestone 09, Agent Runtime & Observability, is complete** since 2027-01-02. For the detailed development status, see the [roadmap](docs/roadmap.md) and [Milestone 09 handoff](docs/handoffs/milestone09.md).

## The engineering interface

The Nexus frontend serves both as a personal assistant interface and as an environment for inspecting, configuring and experimenting with the system.

| Area | Purpose |
|---|---|
| Chat | Conversational interaction |
| Overview | System and connected device status |
| Activity | Inspection of recorded requests and voice turns |
| Diagnostics | Investigation of system behavior and failures |
| Execution | Visualization of execution paths and routing decisions |
| Performance | Analysis of latency and processing stages |
| Experiment Lab | Controlled experiments with devices and external tools |
| Settings | Configuration of system capabilities and policies |

These interfaces are an integral part of our engineering approach.

Understanding how and why a request was processed is as important as receiving its final answer.

## Learning Agent Harness Engineering

Nexus is a practical companion to our study of agent harness engineering.

The project investigates concepts found in modern agent systems, including:

- Conversation loops and asynchronous execution.
- System prompts and prompt construction.
- Inference provider abstraction.
- Context and state management.
- Intent routing and decision models.
- Skills and tools.
- Agentic execution loops.
- Model Context Protocol.
- Permissions and execution boundaries.
- Concurrency and resource ownership.
- Observability and diagnostics.
- Evaluation engineering.
- Memory, sandboxing and subagent architectures.

Not all these concepts have been implemented. They represent both areas already explored and directions for future study.

Our learning process follows an iterative cycle:

1. Identify a real-world engineering requirement.
2. Study relevant concepts, architectures and existing approaches.
3. Consider alternatives and define acceptance criteria.
4. Design and implement a solution appropriate for Nexus.
5. Experiment, test, measure and evaluate.
6. Review the implementation and its architectural implications.
7. Document the decisions, evidence and lessons learned.

The project maintains a growing collection of Teachable Moments, controlled experiments, architectural decision records and engineering findings.

Our intention is to consolidate this material into a [companion engineering book](docs/book/README.md) that connects theory with the practical experience of building Nexus.

The [Agent Harness Engineering study record](docs/learning/agent-harness-engineering.md) documents how our implementation relates to the material we study.

## Development methodology

Nexus follows a specification-driven, incremental engineering approach.

- Requirements, interfaces and acceptance criteria are defined before implementation.
- Development is organized into independently reviewable milestones and checkpoints.
- Components are designed to be independently testable.
- Architectural decisions and their rationale are recorded.
- Conventional software testing is kept separate from evaluations of probabilistic AI behavior.
- Experiments are designed to investigate specific engineering questions.
- Independent reviews challenge assumptions and identify defects.
- Regression testing and mutation testing help validate implementation quality.
- Known limitations and deferred requirements remain explicitly documented.

AI-assisted development does not replace engineering discipline.

It makes that discipline even more important.

## Technology

| Area | Current technology |
|---|---|
| Core language | Python 3.12 |
| Backend | FastAPI |
| Frontend | HTML, CSS and JavaScript |
| Voice terminal protocol | Wyoming |
| Speech recognition | Whisper MLX via an independent speech service |
| Speech synthesis | Qwen3-TTS via an independent speech service |
| Voice activity detection | WebRTC VAD |
| Local model inference | Ollama |
| External tool integration | MCP over Streamable HTTP |
| Package and environment management | uv |
| Software testing | pytest |
| Browser testing | Playwright |
| Static analysis | Ruff and Pyright |

These technologies represent the current implementation rather than permanent architectural requirements.

**Today, Nexus, Ollama and the speech services have to run on the same computer.** Nexus refuses to start with a model or a speech service elsewhere. It is developed and tested on a Mac with Apple Silicon.

**The intended deployment is distributed:** Nexus on a Raspberry Pi 5, with the computationally intensive services on another computer. The services are separate programs behind replaceable interfaces already, but [secure access between computers is still missing](docs/roadmap/deferred-work.md#d8-inference-beyond-this-computer).

## Getting started

Nexus can be run without a voice terminal or a language model. Optional capabilities are enabled through configuration.

With [uv](https://docs.astral.sh/uv/) installed:

```bash
git clone https://github.com/kjpou1/hic_svnt_nexus.git
cd hic_svnt_nexus
cp config/nexus.example.toml config/nexus.toml
uv run nexus serve
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000), and ask *What time is it?*

Everything else is optional:

| Next step | Guide |
|---|---|
| A local model, a voice terminal and spoken answers | [Installation](docs/installation.md) |
| Settings, keys, MCP servers and their permissions, diagnostics | [Configuration](docs/configuration.md) |

Before you turn on more:

- **Nexus has no authentication.** It listens on this computer only. The `--lan` option opens the chat to the whole network. See [Security](SECURITY.md).
- **External tools must be explicitly permitted.** After that, the model decides when to use them, and what it searches for leaves your computer.
- **Diagnostics are off by default, and store private conversations as readable text.** [Exclude their folder from backups first](docs/configuration.md#exclude-the-folder-from-backups-first).

## Testing and evaluation

Conventional software checks:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

Browser tests use Playwright and simulated devices and services, and are [run separately](docs/testing-and-evaluation.md#software-tests).

Model evaluations are separate from conventional software tests and examine behavior such as routing correctness, translation, tool selection and response quality.

A successful software regression does not, by itself, establish that a language model behaves reliably.

See [Testing and Evaluation](docs/testing-and-evaluation.md) and the [evaluation framework](evals/README.md).

## Documentation

The documentation records both the resulting system and the engineering journey behind it.

| Documentation | Purpose |
|---|---|
| [Installation](docs/installation.md) | First run, local model, voice terminal and voice |
| [Configuration](docs/configuration.md) | Settings, keys, MCP servers, diagnostics and network access |
| [Vision](docs/vision.md) | What Nexus is meant to become |
| [Architecture](docs/architecture.md) | Components, execution paths and ownership |
| [Companion book](docs/book/README.md) | *Building Hic Svnt Nexus*, a living engineering book. It begins with the [introduction](docs/book/00-introduction.md) |
| [Agent Harness Engineering](docs/learning/agent-harness-engineering.md) | Connecting theory and study material with Nexus |
| [Teachable Moments](docs/learning/) | Focused engineering lessons |
| [Experiments](docs/learning/experiments/) | Experimental methods, evidence and findings |
| [Architectural Decision Records](docs/adr/) | Architectural decisions and rationale |
| [Specifications](docs/specifications/) | Requirements, design and acceptance criteria |
| [Development Workflow](docs/development-workflow.md) | Engineering and collaboration practices |
| [Testing and Evaluation](docs/testing-and-evaluation.md) | Verification and evaluation methodology |
| [Milestone Handoffs](docs/handoffs/) | Development outcomes and known limitations |
| [Roadmap](docs/roadmap.md) | Current development direction |
| [Deferred Work](docs/roadmap/deferred-work.md) | Outstanding requirements and engineering questions |
| [References](docs/references.md) | External learning and engineering resources |

## A continuing engineering journey

Hic Svnt Nexus is not intended to demonstrate a finished or definitive agent harness architecture.

It is a real-world system that evolves as we learn, experiment, encounter new requirements and reconsider previous decisions.

We aim to understand not only how to build an intelligent system, but why particular architectural approaches work, where they fail and what trade-offs they introduce.

**We are learning agent harness engineering by building a real one.**

## Contributing

Problems and ideas are welcome as [issues](https://github.com/kjpou1/hic_svnt_nexus/issues). Please read [Contributing](CONTRIBUTING.md) first, and report vulnerabilities as described in [Security](SECURITY.md).

## License

Hic Svnt Nexus is licensed under the [MIT License](LICENSE).

**The Donkey voice and recorded web content are not covered by it.** See the [third-party notices](THIRD_PARTY_NOTICES.md).
