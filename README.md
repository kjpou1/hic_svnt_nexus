# Hic Svnt Nexus

**Same body. New brain. My rules.**

![Comic book cover, titled Alexa Lobotomy, It's alive! A laughing scientist raises both hands behind an opened Echo Dot with a glowing brain of circuits.](docs/images/alexa-lobotomy.webp)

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

## Architecture

A text pipeline for the browser and a voice pipeline for the devices feed one agent harness, which does all routing, skills and model calls. See [Architecture](docs/architecture.md).

## Running Nexus

Nexus currently connects to Wyoming voice terminals, keeps those connections alive and shows their status. It also has a browser chat that answers questions about the time and date without an LLM. With [local inference](#local-inference) enabled, a model on the same computer answers everything else. With [voice](#speech-services) enabled, it answers spoken requests aloud, in English, Italian and Spanish.

```bash
cp config/nexus.example.toml config/nexus.toml   # then describe your devices
uv run nexus serve
```

Open <http://127.0.0.1:8000> to chat; the Overview page shows the backend and your devices, the Activity page shows recent requests, and the [Lab page](src/hic_svnt_nexus/lab/README.md) runs experiments with a device, and the Settings page shows the configuration. The page keeps several chats side by side, but only until you reload it. Run the command from the repository root. Nexus listens on loopback only; `--lan` accepts connections from the network, without authentication.

To ask a question from the command line:

```bash
id=$(curl -s -X POST http://127.0.0.1:8000/api/conversations | python3 -c 'import json, sys; print(json.load(sys.stdin)["id"])')
curl -N --json '{"text": "What time is it?"}' "http://127.0.0.1:8000/api/conversations/$id/messages"
```

### Local inference

This needs [Ollama](https://ollama.com) with an installed model on the same computer. In `config/nexus.toml`:

```toml
[inference]
enabled = true
active_profile = "ollama"

[inference.profiles.ollama]
provider = "ollama"
adapter = "ollama_native"
base_url = "http://localhost:11434"
model = "your-model"    # a name from `ollama list`
```

- Questions that Nexus can answer itself never reach the model.
- Text appears muted while it arrives. Only a complete answer becomes part of the conversation.
- **For now, everything must stay on this computer:** Nexus refuses to start if Ollama is elsewhere, or with `--lan`. It also refuses requests under other host names than local ones.
- For each answer, the log has the durations and token counts, but no text of the conversation.
- Nexus can also store one record for each request, without that text. This is off by default; see `[observability.jsonl]` in `config/nexus.example.toml`. The Activity page needs it, and works only on the computer that runs Nexus. The same records can be sent to LangSmith, a cloud service; see [section 6.8](docs/specifications/milestone-03-inference.md#68-checkpoint-032b5c--export-to-langsmith).

### Speech services

Nexus can be connected to a Whisper and a Qwen3-TTS service on the same computer; see `[voice.stt]` and `[voice.tts]` in `config/nexus.example.toml`. With `uv sync --extra vad-webrtc`, `[voice.vad]` and `voice.enabled = true`, a request after a wake word is answered aloud, in English, Italian or Spanish. **What is said then goes to these services,** so read the privacy gate in the [specification](docs/specifications/milestone-04-voice.md#privacy) first. This works with a real Donkey; recognition still refuses some real requests, see the [known limitations](docs/specifications/milestone-04-voice.md#13-known-limitations). As for inference, Nexus then refuses to start with `--lan`.

**The repository provides one voice,** the English `assets/en-donkey`, and the example configuration uses it. It also speaks Italian and Spanish. It is synthetic, but derived from a film character, so it is for private use and not covered by the license of this project. **You have to create all other voices yourself.** A voice is a WAV file of at least 2 s and a text file with its exact words, named by `reference_audio` and `reference_text`. **Each language can have its own voice:** choose it on the Settings page under *Languages and Voices*, or name it in `[voice.tts.language_voices.it]`, and so on. The language of the answer selects it, and all others use the voice of `[voice.tts]`. This is recommended for Italian and Spanish, because the English voice is [hard to understand](docs/learning/experiments/EXP-017-Spoken-Answers.md) there. After a change in the file, press *Reload* on the Settings page. **Each skill can also answer in a fixed or random language, with a fixed or random voice:** see *Skill Response Policies* there, and [the specification](docs/specifications/milestone-05-multilingual-conversation.md#8-step-6-how-each-skill-answers).

**Voices differ in loudness,** because each speaks about as loud as its recording. Change the volume of one on the Settings page, and press **Play** beside it to hear the number before you save it. It is `volume_db` in the configuration, -20 to 12 decibels: 6 is clearly louder. The speech service applies it to the finished speech, and the recording is not changed. If a voice is loud already, much more volume distorts it. This needs a service that lists `output_gain_db` in its `/capabilities`; with an older one, Nexus says so, and only a volume of 0 works.

**The tool that generates voices works only on a Mac,** because it uses the speech synthesis of macOS:

```bash
uv run python scripts/macos_voice_reference.py list --language it --check   # which voices are really there
uv run python scripts/macos_voice_reference.py generate Alice               # into assets/voice-references/
```

On other systems, create the two files in another way, such as a recording of your own, or copy them from a Mac. Use only voices that you may use, and keep them out of Git, which ignores everything else in `/assets/`.

### Configuration

Nexus combines these sources; the first one that sets a value wins, field by field:

| Priority | Source | Settings | Provider keys |
| --- | --- | --- | --- |
| 1 | Explicit arguments, such as `--port` | Yes | No |
| 2 | Process environment | `NEXUS_*` | Variable named by `api_key_env` |
| 3 | `.env` in the working directory (optional) | `NEXUS_*` | Variable named by `api_key_env` |
| 4 | `config/nexus.toml` | Yes | Never |
| 5 | Defaults | Yes | No |

Nested settings use `__`, as in `NEXUS_BACKEND__PORT=9000`. Values in `.env` are literal: `${NAME}` is not expanded, and nothing is copied into the process environment. A key that is set but empty in the process environment counts as missing, even if `.env` has one.

**MCP servers** have a file of their own, `config/mcp.toml`, beside `nexus.toml`. Manage them on the Settings page, under *MCP Servers*: it creates the file and saves each change at once. ***Test and discover* asks an enabled server for its tools.** The Experiment Lab calls one of them by hand, with a form made from its schema, and without a model.

**The browser chat can use these tools by itself,** such as a web search. To allow it, enable the server and tick *Permit for agents* at the tool. **From then on, the model decides when to call it, without asking you, and each call may cost money at the service.** To stop that, withdraw the permission or disable the server; both apply at once.

- The chat shows which tool is called and with which arguments. The search text leaves your computer.
- `inference.system_prompt` replaces the text of the chat. In a run with tools, what they can do is still added to it.
- One message leads to at most three calls. After the first result, the model has to answer.
- Skills such as date, time and translation come first, and need no tool. A voice device can use only web search, and only if *Also for the voice* is ticked at the tool.

- Put the key into `.env`, and only the name of its variable into the page. The page never asks for a key or shows it. Only `.env` counts here, and not the process environment.
- `available in .env` means that there is a value, and not that the server accepts it.
- After you change the file in an editor, press *Activate* there. If an address, the access or a variable is new or different, the page shows it and asks, and the permissions of the server's tools are withdrawn.

[`config/mcp.example.toml`](config/mcp.example.toml) shows all settings; no `NEXUS_*` variable changes them. The rules are in [ADR 0015](docs/adr/0015-mcp-server-configuration-and-credential-boundaries.md).

**The Live Voice Trace** on the Activity page shows each voice turn while you test: what was heard, understood and answered, how long each stage took, and why a request got no answer. It is off until you start it, stays in memory, and is deleted when you stop it, after 30 minutes at the latest. If you spoke but get no answer, the device plays two falling notes.

**Persistent Voice Diagnostics** explain a failure hours later, without an open page. They are an engineering tool and off by default. When on, they store each voice turn **with what was said and answered, by everybody in the room**, as readable text in `data/voice-diagnostics`: for 24 hours (up to about an hour longer, because files are deleted by the hour) and at most 10 MiB. They never store audio, and never reach the log, the request records or LangSmith. Settings turns them on and off and has *Clear history*; Settings and Activity show while they are on. *Voice turns* on the Activity page finds stored turns by time, device, outcome, reason and configuration, shows each one stage by stage, compares configurations, and copies turns to the clipboard as text, JSON, JSONL or CSV; each button says whether that includes what was said.

**Inference diagnostics** store what each model call was really sent and what the model answered, before Nexus read it. They have their own switch, *Store model calls*, off by default. **They are private: they include chats in the browser with their earlier messages, and what is said to a device even if voice turns are not stored.** They use the same folder, time and size limit as voice diagnostics, and *Clear history* deletes both. Known keys are removed from what is stored, also from voice turns, but this is no guarantee: Nexus cannot recognize a password that somebody types. They never reach the log, the request records or LangSmith. *Inspect* in the Request details on the Activity page shows them for each call, and copies them as JSON. The buttons at the top of these details copy the whole request: as JSON with all its stored model calls, or as CSV without what was said. The buttons above the list of requests copy all that match the filters, at most the newest 200, as JSONL or CSV: without what was said, or with the stored model calls. Each button says which. A copy does not expire. `GET /api/inference/runs/<run_id>` returns the same, only on this computer.

**Exclude the folder from Time Machine before you turn them on,** because Nexus can't delete what a backup has copied:

```bash
mkdir -p -m 700 data/voice-diagnostics
tmutil addexclusion data/voice-diagnostics
tmutil isexcluded data/voice-diagnostics      # must say [Excluded]
```

See the [specification](docs/specifications/voice-diagnostics.md).

**The Settings page** shows all settings, and edits those of voice and the speech services. *Save* writes them to `config/nexus.toml` and keeps its comments; the previous version stays beside it as `nexus.toml.bak`. *Reload* activates changed settings of voice and its diagnostics without a restart, also if you edited the file yourself. The page says which other changes need a restart. It works only on the computer that runs Nexus. See the [specification](docs/specifications/settings-page.md).

Inference profiles are described under `[inference]`. Only the `ollama_native` adapter is implemented; other profiles are checked and otherwise unused. `config/nexus.example.toml` and `.env.example` show the format.

- **Keys** belong in the environment or in `.env`, which Git ignores but which is not encrypted. The configuration holds only the variable's name. Nexus parses the whole `.env` file, but resolves only the key of the profile being activated.
- **Names** starting with `NEXUS_` are reserved for settings, so `api_key_env` can't refer to one.
- **HTTPS** is required for any host that does not look local, whatever the profile's `provider` is called. Plain HTTP is accepted for loopback, private addresses, single-label names, `.local` and `.home.arpa`. That check reads the URL only and doesn't make the network trustworthy: with HTTP, anyone on the path can read conversations, so using it is your decision. A profile with a key may use HTTP only on loopback.
- **Configuration errors** give the location and the kind of error, but not the rejected value, and show names that Nexus doesn't define as `<name>`. This can't protect a secret put in a field meant to be displayed, such as a device name. Nexus refuses to load its configuration while `PYDANTIC_SETTINGS_DEBUG` has any value, because Pydantic would log raw settings.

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

**The full regression** is one command, to be run before each push. It runs the Python tests and the browser tests in Chromium, WebKit and Firefox at the same time, and takes about 6.5 minutes:

```bash
uv run --group browser playwright install chromium firefox webkit   # once per Playwright version
uv run --frozen --group browser python scripts/regression.py
```

It reports its progress every minute, retries nothing, and ends with one result: 0 if every test ran exactly once and none failed, 1 if a test failed, and 2 if the run is not complete. [EXP-025](docs/learning/experiments/EXP-025-Parallel-Regression.md) explains why.

The static checks are separate:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run --group browser pyright -p tests/frontend
```

While working, run only the tests that a change affects:

```bash
uv run pytest tests/unit/test_loop.py                                # one file
uv run pytest                                                        # all tests without a browser
uv run --group browser pytest tests/frontend/test_chat.py -k chromium
```

The browser tests need Playwright and its browsers. They use a simulated device and simulated faults, and no configuration, hardware or external service.

On Linux, add `--with-deps` to the install command to include system libraries. Playwright's version is pinned in `pyproject.toml`, and each version requires its own browser builds.

**Evaluations of the real model are separate,** and never part of these tests. For routing and translation, with the configured local model:

```bash
uv run --frozen python scripts/translation_evaluation.py run --runs 3
```

[evals/README.md](evals/README.md) explains what is needed, how it is scored, and how results are compared with a baseline.

## License

Hic Svnt Nexus is licensed under the [MIT License](LICENSE).
