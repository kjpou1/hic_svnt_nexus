# Hic Svnt Nexus — Engineering Instructions

## Project identity

Hic Svnt Nexus is a local-first, hardware-independent personal
intelligence and orchestration platform.

Same body. New brain. My rules.

The project is under active development. Do not assume that scaffolded
modules or documented future capabilities are already implemented.

## Engineering principles

- Prefer simple, readable, maintainable solutions.
- Follow specification-driven, incremental development.
- Challenge assumptions and explain significant engineering decisions.
- Prefer deterministic execution over unnecessary AI inference.
- Preserve modularity without premature abstraction.
- Avoid speculative functionality outside the approved scope.
- Maintain backward compatibility where practical.
- Distinguish verified findings from assumptions.

## Technology stack

- Python 3.12
- uv for Python project and dependency management
- FastAPI and Uvicorn
- Vanilla HTML, CSS and JavaScript
- asyncio for concurrent execution
- Wyoming for voice terminal communication
- pytest and pytest-asyncio for testing
- Ruff for linting and formatting
- Pyright for static type checking

Do not introduce additional frameworks or dependencies without
explaining their necessity and obtaining approval.

## Project structure

- `frontend/` — independent browser-based user interface.
- `src/hic_svnt_nexus/backend/` — HTTP and WebSocket API.
- `src/hic_svnt_nexus/core/` — runtime and orchestration.
- `src/hic_svnt_nexus/devices/` — device interfaces and lifecycle.
- `src/hic_svnt_nexus/voice/` — audio processing pipeline.
- `src/hic_svnt_nexus/harness/` — reusable agent execution engine.
- `src/hic_svnt_nexus/inference/` — inference provider abstraction.
- `src/hic_svnt_nexus/skills/` — application-specific capabilities.
- `src/hic_svnt_nexus/memory/` — context and memory management.
- `src/hic_svnt_nexus/integrations/` — external service integrations.
- `src/hic_svnt_nexus/scheduler/` — scheduled and background work.
- `src/hic_svnt_nexus/persistence/` — durable storage.
- `src/hic_svnt_nexus/observability/` — logging, metrics and tracing.
- `src/hic_svnt_nexus/lab/` — experiments with single parts of Nexus.
- `tests/` — conventional software testing.
- `evals/` — intelligence evaluation and benchmarking.
- `docs/` — specifications and architectural documentation.
- `docker/` — deployment and sandbox infrastructure.

Respect subsystem ownership and dependency boundaries.

## Architecture

- Begin with a modular monolith.
- Keep the frontend independent of Python implementation details.
- Use defined REST and WebSocket contracts between frontend and backend.
- Treat FastAPI as an application interface, not the intelligence engine.
- Keep the agent harness independent of particular hardware, transport
  protocols, frontend technologies and inference providers.
- Preserve the possibility of extracting the harness as a reusable
  Python package.
- Keep heavyweight inference in external services where practical.
- Do not require Home Assistant or Amazon cloud services.

Consult `docs/architecture.md` before significant structural changes.

## Concurrency

- Prefer asynchronous orchestration using asyncio.
- Support multiple independent device sessions and agent executions.
- Use async generators as the proposed harness execution interface.
- Keep device, user, conversation and execution contexts distinct.
- Avoid mutable global execution state.
- Never block the main event loop with synchronous network or
  computationally expensive operations.
- Respect provider-specific concurrency constraints.
- Use bounded queues, timeouts and structured task supervision.
- Handle cancellation, cleanup, disconnection and reconnection.
- Isolate failures so one device cannot unnecessarily terminate others.
- Do not introduce threads or processes without a justified requirement.

## Dependency management

- Use the root pyproject.toml and uv.lock.
- Use a project-local .venv.
- Manage dependencies through uv.
- Never install project dependencies globally.
- Separate runtime and development dependencies.
- Do not modify the system Python installation.
- Commit dependency lockfile changes when dependencies change.
- Do not include heavyweight inference libraries merely to access
  external inference services.

## Python coding standards

- Prefer explicit type annotations.
- Use clear names and small, focused functions.
- Favor composition over unnecessary inheritance.
- Use protocols or interfaces when they provide meaningful abstraction.
- Avoid broad exception handlers that conceal failures.
- Preserve exception context.
- Use structured logging rather than diagnostic print statements
  in application services.
- Keep configuration separate from implementation.
- Avoid hardcoded credentials, service addresses and device identities.

## Configuration changes

Whenever a setting is added, removed, renamed or changed, also in its
default, limits or meaning, synchronize in the same change:

- `config/nexus.example.toml`, or `config/mcp.example.toml`: every setting,
  with its default, permitted values and what a path is relative to. Mark
  values that are no defaults as examples. No personal paths, no secrets.
- `docs/configuration.md`, and `.env.example` if a variable is concerned.
- The tests. `tests/unit/test_example_config.py` compares
  `nexus.example.toml` with the schema. Fix the file, not the test.
- The private `config/nexus.toml` and `config/mcp.toml` of the present
  checkout, if they exist: **ask first.** Keep every configured value,
  add or rename only what the change needs, and never print or commit
  values. Say which other checkouts need the same.

Validate `nexus.toml` files with `load_settings`, and `mcp.toml` files
against `McpConfig`. Report a setting whose old name or value is refused
now, because such a file keeps Nexus from starting.

## Frontend standards

- Use vanilla HTML, CSS and JavaScript.
- Do not introduce React, Vue, jQuery or a frontend build framework
  without approval.
- Keep presentation separate from application logic.
- Use modular JavaScript and reusable CSS.
- Communicate with the backend through documented APIs.
- Present actual runtime state rather than invented status information.
- Consider accessibility and responsive layouts.

## Testing and evaluation

- Add tests for new behavior and regression fixes.
- Prefer testing observable behavior over implementation details.
- Use deterministic fixtures and simulated devices where practical.
- Do not require physical hardware for ordinary unit tests.
- Clearly separate hardware integration tests from automated unit tests.
- Keep intelligence evaluation separate from conventional software tests.
- Measure accuracy, latency, reliability, resource consumption and cost
  where relevant.
- Never claim that a test passed unless it was actually executed.

Static checks:

    uv run ruff check .
    uv run ruff format --check .
    uv run pyright
    uv run --group browser pyright -p tests/frontend

Report failures, skipped checks and validation limitations explicitly.

### Full regression

There is one command for it. It runs Python, Chromium, WebKit and Firefox
at the same time, and takes about 6.5 minutes:

    uv run --frozen --group browser python scripts/regression.py

- "Full regression", "all tests" and "the complete suite" mean this
  command. Do not run the suites one after the other instead.
- Run it once before each push, after the static checks.
- Exit codes: 0 every test ran exactly once and none failed, 1 a test
  failed, 2 not complete. Only 0 is a success.
- It reports its progress every minute and retries nothing. Do not repeat
  it to get rid of a failure. Find the cause, and then run the affected
  tests. Say in the report if the full regression was not repeated.
- Give it at least 10 minutes, or run it in the background.
- To stop it, press Ctrl+C or send SIGTERM to the runner itself. Never
  send signals to its jobs, and never use SIGKILL: the runner could not
  end them any more.

### Targeted tests

While working, run only the tests that a change affects:

    uv run pytest tests/unit/test_loop.py
    uv run pytest tests/unit/test_loop.py -k cancel
    uv run --group browser pytest tests/frontend/test_chat.py -k chromium

`uv run pytest` runs all tests without a browser. It is no full regression.

### Model evaluations

Evaluations ask the real local model. They are not part of the full
regression, and are never called from pytest.

    uv run --frozen python scripts/translation_evaluation.py run --runs 3

- Read `evals/README.md` first. It has the prerequisites, datasets,
  scoring, output and comparison with a baseline.
- Run it when asked, or propose it after a change to prompts, routing,
  `TranslationSkill` or the model. It needs no interaction.
- Exit codes: 0 finished without a regression, 1 regression against the
  baseline, 2 not finished. 0 does not mean that every case was right.
- Report the model, the prompt fingerprints, each regression, each
  harmful result and what a person still has to judge.
- Never change prompts, datasets, expected answers, scoring or the
  baseline in response to a failure. Report it instead.

## Development workflow

Before implementation:

1. Inspect the existing code and relevant specifications.
2. Establish the intended behavior and acceptance criteria.
3. Identify affected components and architectural boundaries.
4. Explain the proposed implementation.
5. Obtain approval for significant decisions or scope changes.

During implementation:

- Keep changes focused on the assigned task.
- Avoid unrelated refactoring.
- Preserve existing user changes.
- Update the relevant specifications when behavior changes.
- Validate incrementally rather than waiting until the end.

After implementation:

- Run appropriate validation checks.
- Report what changed, test results and outstanding limitations.
- Explain any deviations from the approved specification.

## Git, worktrees and Docker

- Inspect the active branch and working tree before changing files.
- Never overwrite unrelated or uncommitted user changes.
- Use branches and worktrees when parallel or isolated development
  requires them.
- Use separate virtual environments for independent worktrees.
- Do not commit, push, merge or delete branches without authorization.
- Build Docker environments reproducibly from project configuration
  and locked dependencies.
- Treat deployment containers and agent-execution sandboxes as
  distinct security concerns.
- Do not assume that a container alone provides sufficient isolation.

## Security and privacy

- Never commit credentials, secrets or private runtime data.
- Keep .env files, runtime databases and recordings outside Git.
- Do not expose local services publicly without authorization.
- Apply least privilege to tools, devices and external integrations.
- Require explicit authorization for sensitive or destructive actions.
- Do not execute arbitrary model-generated commands without
  appropriate validation and isolation.
- Preserve local-first operation and explicitly configured cloud usage.

## Architecture and documentation changes

- Record significant architectural decisions using ADRs.
- Treat approved specifications as authoritative.
- Do not silently change public interfaces or architectural boundaries.
- Keep documentation consistent with implemented behavior.
- Mark proposed capabilities as proposals until validated.

## Collaboration

Act as an engineering collaborator, not simply a code generator.

Be precise, analytical and evidence-driven. Explain trade-offs,
identify risks, and recommend the simplest solution that satisfies
the requirements.

When requirements are ambiguous or a decision has significant
architectural consequences, discuss it before proceeding.
