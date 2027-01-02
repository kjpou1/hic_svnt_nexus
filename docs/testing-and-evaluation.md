# Testing and evaluation

Two questions, which are kept apart:

| | Question | Needs |
|---|---|---|
| **Software tests** | Does the code do what it should? | No model, device, key or internet. Devices and services are simulated |
| **Model evaluations** | Does the real model behave well enough inside Nexus? | The configured local model |

**A green test run says nothing about the model,** and a good evaluation says nothing about the code. The rules for both are in [AGENTS.md](../AGENTS.md#testing-and-evaluation).

## Software tests

Run everything from the root of the repository.

**The full regression** is one command, to be run before each push, after the static checks. It runs the Python tests and the browser tests in Chromium, WebKit and Firefox at the same time, and takes about 6.5 minutes:

```bash
uv run --group browser playwright install chromium firefox webkit   # once per Playwright version
uv run --frozen --group browser python scripts/regression.py
```

It reports its progress every minute, and retries nothing. [EXP-025](learning/experiments/EXP-025-Parallel-Regression.md) explains why it is built like this.

| Exit code | Meaning |
|---|---|
| 0 | Every test ran exactly once, and none failed. **Only this is a success** |
| 1 | A test failed |
| 2 | The run is not complete |

**While working, run only the tests that a change affects.** They are below.

**Static checks:**

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run --group browser pyright -p tests/frontend
```

**Python tests,** without a browser:

```bash
uv run pytest                              # all of them. This is no full regression
uv run pytest tests/unit/test_loop.py      # only what a change affects
```

**Browser tests.** They need Playwright and its browsers. They use a simulated device and simulated faults, and no configuration, hardware or external service:

```bash
uv run --group browser pytest tests/frontend/test_chat.py -k chromium   # only what a change affects
uv run --group browser pytest tests/frontend -k chromium                # enough while working on a page
```

On Linux, add `--with-deps` to the install command to include system libraries. Playwright's version is pinned in `pyproject.toml`, and each version requires its own browser builds.

| Folder | Content |
|---|---|
| `tests/unit/` | Single parts, and the boundaries between modules |
| `tests/integration/` | The real backend with simulated devices, models and servers |
| `tests/frontend/` | The page in real browsers |
| `tests/fixtures/` | Simulated services, and recorded answers of Ollama |

**Trials with real hardware are done by hand,** and recorded in the [specifications](specifications/). [What is still open](roadmap/deferred-work.md#d18-remaining-physical-validation) is listed.

## Model evaluations

For routing and translation, with the configured local model:

```bash
uv run --frozen python scripts/translation_evaluation.py run --runs 3
```

[The guide](../evals/README.md) explains what is needed, how it is scored, and how results are compared. Recorded results are in [`evals/benchmarks/`](../evals/benchmarks/).

- **There is no approved baseline yet,** and tools and web search have no maintained evaluation ([D30](roadmap/deferred-work.md#d30-evaluation-of-tools-and-search)).
- At the end of Milestone 08, [one criterion for routing was not met](handoffs/milestone08.md#evaluation-before-the-merge).

## Experiments

An experiment answers one question, and is kept with its method, data and limits, also if it failed: [`docs/learning/experiments/`](learning/experiments/). [How we test prompts and tools](learning/prompt-experiment-method.md) describes the method.
