# Third-party notices

The [MIT License](LICENSE) covers the code and the documentation of Hic Svnt Nexus. **It does not cover what is listed here.**

## The Donkey voice

`assets/en-donkey.wav` and `assets/en-donkey.txt` are a synthetic voice, created by Kenneth Pouncey for this project. They are included so that Nexus can speak, and are **not licensed under the MIT License.** No permission to use them elsewhere is given here. How the voice was made is described in the [specification](docs/specifications/milestone-05-multilingual-conversation.md#5-boundaries).

## Recorded web content

Some experiments keep what a web search returned, as evidence of what the model was given:

- [`EXP-022/page/`](docs/learning/experiments/EXP-022/page/), the files with a complete answer;
- parts of [EXP-023](docs/learning/experiments/EXP-023-Prompts-for-Tool-Calls.md) and [EXP-024](docs/learning/experiments/EXP-024-Faster-and-Better-Search-Answers.md).

**These texts belong to the owners of the pages,** whose addresses are in the files. They were retrieved with Tavily, and may be wrong or out of date. They are not licensed by this project.

## Trademarks

Amazon, Alexa, Echo and Echo Dot are trademarks of Amazon.com, Inc. or its affiliates. Claude, LangSmith, Ollama, Raspberry Pi, Tavily and other names belong to their owners. **Nexus is an independent project, and is neither connected with nor endorsed by any of them.** Screenshots show their products only to explain how Nexus was examined.

## Software

Nexus includes no source code of other projects. uv installs its dependencies separately, each under its own license; [`uv.lock`](uv.lock) lists them. On 2027-01-01, the installed packages had the licenses MIT, BSD, Apache 2.0, PSF and MPL 2.0.

Models, speech services and the firmware of a voice terminal are not part of this repository, and have licenses of their own.

## Study material

*Claude Code From Source* and the *Agent Harness Engineering* course influenced some decisions. No text or code was copied. What came from where is in the [references](docs/references.md) and the [study record](docs/learning/agent-harness-engineering.md).
