# Contributing

Thank you for your interest. Nexus is a personal project that is developed in the open. **Kenneth Pouncey decides about its direction and about every change,** and there is no promise of an answer within a certain time.

## Report a problem

Open an [issue](https://github.com/kjpou1/hic_svnt_nexus/issues). Helpful are:

- what you did, what you expected and what happened;
- the commit (`git rev-parse --short HEAD`), the operating system, and the model if one was used;
- which optional parts were on, such as voice, MCP or diagnostics.

**Issues are public. Never attach:**

- `.env`, `config/nexus.toml` or `config/mcp.toml`;
- anything from `data/`, or copies from *Activity* with what was said. They can contain conversations of everybody in the room;
- recordings of people.

**Found a security problem? Do not open an issue.** See [SECURITY.md](SECURITY.md).

## Propose a change

**Please open an issue first,** before you write more than a small correction. Much is already decided, measured or postponed for a reason: see the [roadmap](docs/roadmap.md), the [register](docs/roadmap/deferred-work.md) and the [ADRs](docs/adr/).

For a pull request:

1. [Install Nexus](docs/installation.md), and read [AGENTS.md](AGENTS.md). Its rules apply to people and to coding agents.
2. Keep the change to one topic, and add tests for new behavior.
3. Run the static checks and the affected tests: [Testing and evaluation](docs/testing-and-evaluation.md). Say what you ran, and what not.
4. Update the documents that describe what you changed.

- **New dependencies need an agreement first,** and so do frameworks for the frontend.
- AI assistance is welcome. Say so, and submit only what you have read, understood and tested.
- Do not copy text or code without a compatible license. Neither *Claude Code From Source* nor the Agent Harness Engineering course has a license that we could find, so they are sources of ideas only: [References](docs/references.md).
- Changed a prompt, the routing or a model setting? Tests cannot judge that. Say so, so that an [evaluation](evals/README.md) can be run.

Your contribution is licensed under the [MIT License](LICENSE) of this project.
