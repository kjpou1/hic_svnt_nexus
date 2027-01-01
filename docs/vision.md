# Vision

**Same body. New brain. My rules.**

What if we gave our Amazon Echo Dots a lobotomy, removed their dependency on Alexa, and gave them a brain of our own? Reclaiming the hardware was only the beginning. Nexus is meant to bring artificial intelligence, deterministic skills, personal knowledge and household automation into one system that its owner controls.

**This document describes goals, and not what exists.** What works today is in the [README](../README.md#current-capabilities), and the order of the work is in the [roadmap](roadmap.md).

## What Nexus is meant to orchestrate

| Goal | State on 2027-01-01 |
|---|---|
| Voice and text interaction | Exists |
| Speech recognition, voice activity detection and speech synthesis | Exists, in English, Italian and Spanish |
| Deterministic skills for everyday requests, such as time, timers and device control | Time and dates exist |
| Intent routing and specialized decision models | Phrases and a local model exist |
| Local inference, with an optional fallback in the cloud | Local inference exists. Nothing falls back to a cloud |
| External tools, under permissions that a person sets | A first version exists, over MCP |
| Conversational context, personal knowledge and memory | A conversation is remembered until it ends or Nexus stops |
| Household automation, such as with [Frostfire IoT Hub](https://github.com/kjpou1/frostfire-iot-hub) | Planned |
| Evaluation of models, routing decisions and whole requests | Exists for routing and translation |
| Nexus on a Raspberry Pi, with the heavy services on another computer | **Not possible yet:** [what is missing](roadmap/deferred-work.md#d8-inference-beyond-this-computer) |
| Further languages, such as Portuguese and French | Planned |

## What does not change

- **Use only as much intelligence as the task requires,** while keeping control of privacy, reliability, performance and cost.
- No Amazon account, Alexa cloud service or Home Assistant is required.
- A device is a terminal, and never a requirement. How to change the firmware of an Echo Dot is not part of this repository.

## Where it began

Experiments before this repository had shown:

- a reclaimed Echo Dot of the second generation as an independent Wyoming voice terminal;
- audio in both directions over the local network, without Home Assistant;
- detection of the wake word on the device, and of speech on the server;
- speech recognition with MLX Whisper and synthesis with Qwen3-TTS on Apple Silicon;
- a complete spoken request and answer with a Raspberry Pi 5 and a deterministic skill for the time, without a language model.

Nexus began as a clean software project on these findings. **The Raspberry Pi 5 ran those experiments, and not Nexus.** The procedure for the hardware, the firmware and the scripts of that time are outside this repository.
