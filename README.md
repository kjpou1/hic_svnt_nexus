# Hic Svnt Nexus

**Same body. New brain. My rules.**

Hic Svnt Nexus is a local-first, hardware-independent personal intelligence and orchestration platform.

The project started with a simple idea: **what if we gave our Amazon Echo Dots a lobotomy, removed their dependency on Alexa, and gave them a brain of our own?**

Reclaiming the hardware was only the beginning. Nexus aims to bring together artificial intelligence, deterministic skills, personal knowledge and household automation into a system that we control.

## The name

- **Hic Svnt** — inspired by the Latin phrase *Hic sunt dracones*, meaning *Here be dragons*. It represents exploration, experimentation and venturing into uncharted territory.
- **Nexus** — the connection point between people, intelligence, knowledge, devices and services.

## Guiding principles

- **Local-first, cloud-optional.** Keep processing and data local where practical, with explicitly configured cloud providers when they offer a meaningful advantage.
- **Intelligence on demand.** Use deterministic logic for predictable tasks, specialized decision models where beneficial, and general-purpose language models when reasoning is needed.
- **Hardware-independent.** Support voice terminals and other interfaces without tying the assistant to a particular device.
- **Provider-independent.** Keep speech recognition, synthesis and AI inference behind replaceable interfaces.
- **Multilingual by design.** Support interaction across languages, including English, Spanish, Portuguese, French and Italian.
- **Extensible.** Integrate new skills, devices, knowledge sources and services through well-defined interfaces.
- **Evaluation-driven.** Measure correctness, reliability, latency, resource utilization and inference costs to guide engineering decisions.
- **User-controlled.** No required Amazon account, Alexa cloud service or Home Assistant installation.

The central philosophy is to **use only as much intelligence as the task requires, while maintaining control over privacy, performance and cost.**

## Project vision

Nexus is intended to orchestrate several independent capabilities:

- Voice and text interaction.
- Speech-to-text, voice activity detection and text-to-speech.
- Deterministic skills for everyday requests, such as time, timers and device control.
- Intent routing and specialized decision models.
- Local AI inference with optional cloud fallback.
- Household automation through existing integrations such as [Frostfire IoT Hub](https://github.com/kjpou1/frostfire-iot-hub).
- Conversational context, personal knowledge and memory.
- A dedicated evaluation harness for comparing models, routing decisions and end-to-end behavior.

These are design goals, not a list of currently available features.

## Current status

**Early development — project foundation.**

Prior engineering experiments have demonstrated:

- A reclaimed second-generation Echo Dot operating as an independent Wyoming voice terminal.
- Bidirectional audio over the local network, without Home Assistant.
- On-device wake word detection and server-side voice activity detection.
- Speech recognition using MLX Whisper and speech synthesis using Qwen3-TTS on Apple Silicon.
- A complete spoken request and response cycle using a Raspberry Pi 5 and a deterministic time skill, without invoking an LLM.

Nexus starts as a clean software project built on these findings. The hardware liberation procedure, firmware, and experimental scripts are outside this repository's scope. An Echo Dot is one possible voice terminal, not a required component.

The first development milestone is to establish a maintainable, testable assistant core and reproduce the validated voice pipeline reliably.

## Running Nexus

Nexus currently connects to Wyoming voice terminals, keeps those connections alive and shows their status. It also has a browser chat that answers questions about the time and date, without an LLM. It does not yet process speech.

```bash
cp config/nexus.example.toml config/nexus.toml   # then describe your devices
uv run nexus serve
```

Open <http://127.0.0.1:8000> to chat; the Overview page shows the backend and your devices. The page keeps several chats side by side, but only until you reload it. Run the command from the repository root. Nexus listens on loopback only; `--lan` accepts connections from the network, without authentication.

To ask a question from the command line:

```bash
id=$(curl -s -X POST http://127.0.0.1:8000/api/conversations | python3 -c 'import json, sys; print(json.load(sys.stdin)["id"])')
curl -N --json '{"text": "What time is it?"}' "http://127.0.0.1:8000/api/conversations/$id/messages"
```

Echo Dot Assist serves one Wyoming client at a time, so disconnect any other client, such as Home Assistant, first.

## Development approach

Nexus follows a specification-driven, incremental engineering approach:

- Define requirements, interfaces and acceptance criteria before implementation.
- Build small, independently testable components.
- Separate conventional software tests from evaluations of AI behavior.
- Record significant architectural decisions.
- Measure real-world performance before introducing additional complexity.

The initial development environment uses Python 3.12, uv, a project-local virtual environment, pytest, Ruff and Pyright. The Raspberry Pi 5 is the initial orchestration target, with external inference services running independently.

## Testing

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

The browser tests are separate, because they need Playwright and its browsers. They use a simulated device and simulated faults, and no configuration, hardware or external service.

```bash
uv run --group browser playwright install chromium firefox webkit   # once per Playwright version
uv run --group browser pytest tests/frontend                        # add -k chromium for one browser
uv run --group browser pyright -p tests/frontend
```

On Linux, add `--with-deps` to the install command to include system libraries. Playwright's version is pinned in `pyproject.toml`, and each version requires its own browser builds.

## License

Hic Svnt Nexus is licensed under the [MIT License](LICENSE).
