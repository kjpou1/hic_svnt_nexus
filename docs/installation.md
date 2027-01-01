# Installation

How to install and run Nexus. Each part after the first run is optional. All settings are explained in [Configuration](configuration.md).

| You want | You need |
|---|---|
| The page, and answers about time and date | Git and [uv](https://docs.astral.sh/uv/) |
| Answers to everything else, and translations | [Ollama](https://ollama.com) with a model, on the same computer |
| Web search in the chat | A key of an MCP server. [Configuration](configuration.md#mcp-servers) |
| A voice terminal | A device that speaks the Wyoming protocol |
| **Spoken answers** | Two speech services on the same computer. **[Not reproducible from public sources yet](#voice)** |

**Tested on:** macOS with Apple Silicon. Linux and the Raspberry Pi are goals, and nobody has recorded a test there.

## First run

```bash
git clone https://github.com/kjpou1/hic_svnt_nexus.git
cd hic_svnt_nexus
cp config/nexus.example.toml config/nexus.toml
uv run nexus serve
```

Open <http://127.0.0.1:8000>, and ask *What time is it?* uv installs all packages into `.venv`, and downloads Python 3.12 into its own folder if it is missing. The Python of the system is not changed.

- **Run every command from the root of the repository.** Configuration, `.env`, `data/` and `assets/` are found relative to the folder in which Nexus was started.
- **No voice terminal?** Delete the section `[[devices]]` with `[devices.reconnect]` from `config/nexus.toml`. Otherwise, Nexus keeps trying to reach the example device `donkey-01`. That does no harm, and the page shows it as not connected.
- Set `timezone` under `[assistant]`.
- Another port: `uv run nexus serve --port 9000`.
- **One folder for each running Nexus.** A second one in the same folder can delete stored diagnostics of the first ([issue #14](https://github.com/kjpou1/hic_svnt_nexus/issues/14)).

The pages are *Chat*, *Overview* for the backend and devices, *Activity* for recent requests, *Lab* for [experiments](../src/hic_svnt_nexus/lab/README.md), and *Settings*. Chats are kept only until the page is reloaded.

To ask a question from the command line:

```bash
id=$(curl -s -X POST http://127.0.0.1:8000/api/conversations | python3 -c 'import json, sys; print(json.load(sys.stdin)["id"])')
curl -N --json '{"text": "What time is it?"}' "http://127.0.0.1:8000/api/conversations/$id/messages"
```

## Local inference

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

Three ways lead to an answer, and **only the first one never asks the model:**

| | What happens | Asks the model |
|---|---|---|
| **A phrase matches the whole request,** such as *What time is it?* | A deterministic skill answers | Never |
| **No phrase matches, and `[routing.llm]` is on** | The model chooses a skill with its arguments, or none. A deterministic skill, such as date and time, then calculates the answer itself. A model-assisted skill, such as translation, asks the model again | Once to choose, and once more for a model-assisted skill |
| **No skill is chosen** | The model answers in a conversation, with [permitted tools](configuration.md#mcp-servers) if there are any. In doubt about the skill, it gets no tools | Yes |

- Text appears muted while it arrives. Only a complete answer becomes part of the conversation.
- **For now, everything must stay on this computer.** Using a model elsewhere is [planned](roadmap/deferred-work.md#d8-inference-beyond-this-computer). Nexus refuses to start if Ollama is elsewhere, or with `--lan`. It also refuses requests under other host names than local ones.
- For each answer, the log has the durations and token counts, but no text of the conversation.
- Nexus can also store one record for each request, without that text. This is off by default; see `[observability.jsonl]` in `config/nexus.example.toml`. The Activity page needs it, and works only on the computer that runs Nexus. The same records can be sent to LangSmith, a cloud service; see [section 6.8](specifications/milestone-03-inference.md#68-checkpoint-032b5c--export-to-langsmith).

The evaluations of this project use `qwen3.5:9b`. Other models work if Ollama has them, but nobody has evaluated them with Nexus.

**Model-assisted routing is off by default.** To turn it on, set `enabled = true` under `[routing.llm]`. Translations need it, because no phrase leads to them. It costs one more request to the model for each message that matches no phrase.

## A voice terminal

Describe the device under `[[devices]]` in `config/nexus.toml`. Nexus connects to it by the [Wyoming protocol](https://github.com/OHF-Voice/wyoming). The first one is an Echo Dot of the second generation with [Echo Dot Assist](https://github.com/Gamer92000/echo-dot-assist). **How to change its firmware is not part of this repository.**

- **Echo Dot Assist serves one Wyoming client at a time,** so disconnect any other client, such as Home Assistant, first.
- Audio crosses the local network without encryption or authentication.

## Voice

**Spoken answers cannot be set up from public sources alone yet.** Nexus needs two services on the same computer, and was tested only with these, on Apple Silicon:

| Service | Program | What is public, checked on 2027-01-01 |
|---|---|---|
| Recognition, with Whisper | `mlx_whisper_fastapi.py` | **Missing** in the public [whisper-fastapi](https://github.com/kjpou1/whisper-fastapi) |
| Synthesis, with Qwen3-TTS | `server_qwen3TTS_mlx.py` | In [tts-serve](https://github.com/kjpou1/tts-serve), but **not the version that was tested.** It has no adjustable volume, and **listens on all network interfaces** unless `QWEN3TTS_MLX_HOST=127.0.0.1` is set |

Another service works if it offers the same [interface](specifications/milestone-04-speech-services.md#the-services-server). Such a service would receive everything that is said after a wake word. **The [privacy gate](specifications/milestone-04-voice.md#privacy) was confirmed only for the versions that are named there.** Repeat its checks for any other one.

### Set it up

Enter both services as `[voice.stt]` and `[voice.tts]`; the [example configuration](../config/nexus.example.toml) has both.

With `uv sync --extra vad-webrtc`, `[voice.vad]` and `voice.enabled = true`, a request after a wake word is answered aloud, in English, Italian or Spanish. **What is said then goes to these services,** so read the privacy gate in the [specification](specifications/milestone-04-voice.md#privacy) first. This works with a real Donkey; recognition still refuses some real requests, see the [known limitations](specifications/milestone-04-voice.md#13-known-limitations). As for inference, Nexus then refuses to start with `--lan`.

**The repository provides one voice,** the English `assets/en-donkey`, and the example configuration uses it. It also speaks Italian and Spanish. It is synthetic, and **not covered by the MIT License of this project;** see the [third-party notices](../THIRD_PARTY_NOTICES.md). **You have to create all other voices yourself.** A voice is a WAV file of at least 2 s and a text file with its exact words, named by `reference_audio` and `reference_text`. **Each language can have its own voice:** choose it on the Settings page under *Languages and Voices*, or name it in `[voice.tts.language_voices.it]`, and so on. The language of the answer selects it, and all others use the voice of `[voice.tts]`. This is recommended for Italian and Spanish, because the English voice is [hard to understand](learning/experiments/EXP-017-Spoken-Answers.md) there. After a change in the file, press *Reload* on the Settings page. **Each skill can also answer in a fixed or random language, with a fixed or random voice:** see *Skill Response Policies* there, and [the specification](specifications/milestone-05-multilingual-conversation.md#8-step-6-how-each-skill-answers).

**Voices differ in loudness,** because each speaks about as loud as its recording. Change the volume of one on the Settings page, and press **Play** beside it to hear the number before you save it. It is `volume_db` in the configuration, -20 to 12 decibels: 6 is clearly louder. The speech service applies it to the finished speech, and the recording is not changed. If a voice is loud already, much more volume distorts it. This needs a service that lists `output_gain_db` in its `/capabilities`; with an older one, Nexus says so, and only a volume of 0 works.

**The tool that generates voices works only on a Mac,** because it uses the speech synthesis of macOS:

```bash
uv run python scripts/macos_voice_reference.py list --language it --check   # which voices are really there
uv run python scripts/macos_voice_reference.py generate Alice               # into assets/voice-references/
```

On other systems, create the two files in another way, such as a recording of your own, or copy them from a Mac. Use only voices that you may use, and keep them out of Git, which ignores everything else in `/assets/`.

## Updating

```bash
git pull
uv sync --extra langsmith --extra vad-webrtc    # name every extra that you use; others are removed
```

Then restart Nexus. The [handoff](handoffs/milestone08.md#3-running-it) of a milestone says what else changes, such as permissions that have to be given again.
