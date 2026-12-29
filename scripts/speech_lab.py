"""Runs an experiment with a speech service from the terminal, without the backend.

Works also while Nexus runs, but does not share its place at the service then, and may
have to wait there. Prints one JSON object per line, as the Lab page receives them.

    uv run python scripts/speech_lab.py recognition en-short --repeat 10
    uv run python scripts/speech_lab.py synthesis it-short --output reply.wav
"""

import argparse
import asyncio
import json
import logging
import sys
import wave
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing, asynccontextmanager
from dataclasses import asdict
from functools import partial
from pathlib import Path

from hic_svnt_nexus.core.config import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_ENV_FILE,
    ConfigurationError,
    Settings,
    load_settings,
)
from hic_svnt_nexus.core.speech import (
    VoiceActivationError,
    check_voice,
    create_speech_services,
)
from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.lab import speech as lab
from hic_svnt_nexus.lab.events import ExperimentEvent, ExperimentFinished
from hic_svnt_nexus.voice.speech import Speech, SpeechToText, TextToSpeech

type Experiment = Callable[[], AsyncGenerator[ExperimentEvent]]


@asynccontextmanager
async def speech_services(
    settings: Settings,
) -> AsyncGenerator[tuple[SpeechToText | None, TextToSpeech | None]]:
    """Provide the configured speech services, with the checks of Nexus itself."""
    voices = check_voice(settings)
    async with create_inference_client() as client:
        yield create_speech_services(client, settings, voices)


async def run(experiment: Experiment, repeat: int = 1) -> bool:
    """Print the events of ``experiment``, and return whether it passed each time."""
    passed = True
    for _ in range(repeat):
        async with aclosing(experiment()) as events:
            async for event in events:
                print(json.dumps(asdict(event), ensure_ascii=False), flush=True)
                if isinstance(event, ExperimentFinished):
                    passed = passed and event.outcome == "passed"
    return passed


def write_wav(speech: Speech, path: Path) -> None:
    """Write a reply to a new file. ``FileExistsError`` if there is one."""
    with path.open("xb") as file, wave.open(file, "wb") as writer:
        writer.setframerate(speech.audio_format.rate)
        writer.setsampwidth(speech.audio_format.width)
        writer.setnchannels(speech.audio_format.channels)
        writer.writeframes(speech.pcm)


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    experiments = parser.add_subparsers(dest="experiment", required=True)
    recognition = experiments.add_parser("recognition", help="transcribe a sample")
    recognition.add_argument("choice", choices=lab.SAMPLES, metavar="SAMPLE")
    synthesis = experiments.add_parser("synthesis", help="synthesize a sentence")
    synthesis.add_argument("choice", choices=lab.SENTENCES, metavar="SENTENCE")
    synthesis.add_argument("--output", type=Path, metavar="FILE", help="a new WAV file")
    for experiment, choices in ((recognition, lab.SAMPLES), (synthesis, lab.SENTENCES)):
        experiment.epilog = f"One of: {', '.join(choices)}"
        experiment.add_argument("--repeat", type=int, default=1)
        experiment.add_argument("--config", type=Path, default=DEFAULT_CONFIG_FILE, metavar="FILE")
    arguments = parser.parse_args()
    output: Path | None = getattr(arguments, "output", None)
    if output is not None and arguments.repeat != 1:
        parser.error("--output keeps one reply, so it cannot be combined with --repeat")
    if output is not None and output.exists():
        parser.error(f"{output} exists already")
    try:
        settings = load_settings(arguments.config, DEFAULT_ENV_FILE)
    except (FileNotFoundError, ConfigurationError) as err:
        parser.error(str(err))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    async def conduct() -> bool:
        keep = None if output is None else partial(write_wav, path=output)
        async with speech_services(settings) as (stt, tts):
            if arguments.experiment == "recognition":
                if stt is None:
                    parser.error("[voice.stt] is not configured")
                languages = settings.voice.languages
                return await run(
                    lambda: lab.recognition(stt, arguments.choice, languages), arguments.repeat
                )
            if tts is None:
                parser.error("[voice.tts] is not configured")
            return await run(lambda: lab.synthesis(tts, arguments.choice, keep), arguments.repeat)

    try:
        passed = asyncio.run(conduct())
    except VoiceActivationError as err:
        parser.error(str(err))
    if not passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
