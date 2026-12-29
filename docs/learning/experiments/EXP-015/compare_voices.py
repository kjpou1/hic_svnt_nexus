"""EXP-015: the same sentences with several reference voices, for listening.

Start Qwen3-TTS yourself, on loopback. Run from the root of the repository, with a
configuration that has [voice.tts]. Its voice is the control and always comes first; its
service, time limit and seed apply to all voices. Do not talk to the Donkey meanwhile.

    uv run --frozen python docs/learning/experiments/EXP-015/compare_voices.py it \
        assets/voice-references/it-IT-alice.wav --output assets/voice-experiments/it-1

Each reference is a WAV file with its exact words beside it, as .txt. The output folder must
be new. It gets the replies, results.jsonl, and listening.csv for the assessments.
"""

import argparse
import asyncio
import csv
import hashlib
import io
import json
import sys
import time
import wave
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

sys.path.append("scripts")

from speech_lab import write_wav

from hic_svnt_nexus.core.config import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_ENV_FILE,
    ConfigurationError,
    load_settings,
)
from hic_svnt_nexus.core.speech import (
    VoiceActivationError,
    check_voice,
    create_speech_services,
)
from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.inference.tts.qwen import ReferenceVoice, Voices
from hic_svnt_nexus.lab.speech import SENTENCES
from hic_svnt_nexus.voice.speech import SpeechError, collect_speech

# "digits" is what the datetime skill answers today, and "words" what a person might say.
TEXTS = {
    "en": {
        "digits": "It is 14:35.",
        "words": "It is twenty-five to three in the afternoon, on Tuesday the twenty-ninth of "
        "December.",
        "medium": SENTENCES["en-medium"],
        "long": SENTENCES["en-long"],
    },
    "it": {
        "digits": "Sono le 14:35.",
        "words": "Sono le tre meno venticinque del pomeriggio di martedì ventinove dicembre.",
        "medium": SENTENCES["it-medium"],
        "long": SENTENCES["it-long"],
    },
    "es": {
        "digits": "Son las 14:35.",
        "words": "Son las tres menos veinticinco de la tarde del martes veintinueve de diciembre.",
        "medium": SENTENCES["es-medium"],
        "long": SENTENCES["es-long"],
    },
}
# Not measured: the service has to process each new reference once.
WARM_UP = {"en": SENTENCES["en-short"], "it": SENTENCES["it-short"], "es": SENTENCES["es-short"]}

LISTENERS = ("Kenneth", "Irene")
CRITERIA = ("pronunciation", "accent", "consistency", "naturalness")


def describe(path: Path, voice: ReferenceVoice) -> dict[str, Any]:
    """Return what is known about a reference. The source is known only for generated ones."""
    try:
        with wave.open(io.BytesIO(voice.audio)) as file:
            audio = {
                "seconds": round(file.getnframes() / file.getframerate(), 3),
                "rate": file.getframerate(),
                "channels": file.getnchannels(),
                "bits": 8 * file.getsampwidth(),
            }
    except (wave.Error, EOFError):
        audio = None  # The service may understand it nevertheless.
    try:
        origin = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        origin = {}
    return {
        "reference": path.stem,
        "source": origin.get("source"),
        "source_voice": origin.get("voice"),
        "text": voice.text,
        "audio": audio,
        "sha256": hashlib.sha256(voice.audio).hexdigest(),
    }


async def compare(language: str, paths: list[Path], config: Path, output: Path) -> bool:
    settings = load_settings(config, DEFAULT_ENV_FILE)
    configured, tts = check_voice(settings), settings.voice.tts
    if configured is None or tts is None:
        raise VoiceActivationError("[voice.tts] is not configured")
    voices = {tts.reference_audio: configured.default}
    for path in paths:
        text = path.with_suffix(".txt").read_text(encoding="utf-8").strip()
        voices[path] = ReferenceVoice(path.read_bytes(), text)
    if len({path.stem for path in voices}) != len(paths) + 1:
        raise ValueError("each reference needs a name of its own, also different from the control")

    passed = True
    async with create_inference_client() as client:
        response = await client.get(f"{str(tts.base_url).rstrip('/')}/capabilities")
        service = response.raise_for_status().json()
        # Only now, so that nothing is left if the service is stopped. Nothing else runs here.
        output.mkdir(parents=True)  # noqa: ASYNC240
        with (output / "results.jsonl").open("x", encoding="utf-8") as results:

            def record(kind: str, **values: object) -> None:
                line = json.dumps({"kind": kind} | values, ensure_ascii=False)
                print(line, file=results, flush=True)

            record(
                "synthesis",
                started=datetime.now(UTC).isoformat(timespec="seconds"),
                language=language,
                engine=service.get("engine"),
                model=service.get("model"),
                seed=tts.seed,
                texts=TEXTS[language],
            )
            for number, (path, voice) in enumerate(voices.items()):
                record("reference", control=number == 0, **describe(path, voice))
                synthesizer = create_speech_services(client, settings, Voices(voice))[1]
                assert synthesizer is not None  # [voice.tts] is there.
                for name, text in {"warm-up": WARM_UP[language], **TEXTS[language]}.items():
                    values: dict[str, object] = {"reference": path.stem, "sentence": name}
                    began = time.monotonic()
                    try:
                        speech = await collect_speech(synthesizer, text, language)
                    except SpeechError as err:
                        passed = False
                        record("reply", **values, error=err.code)
                        print(f"{path.stem:32} {name:8} FAILED: {err.code}")
                        continue
                    elapsed = time.monotonic() - began
                    seconds = len(speech.pcm) / speech.audio_format.bytes_per_second
                    record(
                        "reply",
                        **values,
                        synthesis_seconds=round(elapsed, 3),
                        speech_seconds=round(seconds, 3),
                    )
                    if name != "warm-up":
                        write_wav(speech, output / f"{path.stem}--{name}.wav")
                    print(f"{path.stem:32} {name:8} {elapsed:5.2f} s for {seconds:5.2f} s")
    # With a mark, so that spreadsheets recognize UTF-8.
    with (output / "listening.csv").open("x", encoding="utf-8-sig", newline="") as file:
        sheet = csv.writer(file)
        sheet.writerow(["language", "reference", "listener", *CRITERIA, "notes"])
        for listener in LISTENERS:
            for path in voices:
                sheet.writerow([language, path.stem, listener, *[""] * len(CRITERIA), ""])
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("language", choices=TEXTS)
    parser.add_argument("references", nargs="*", type=Path, metavar="WAV")
    parser.add_argument("--output", type=Path, required=True, metavar="FOLDER")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_FILE, metavar="FILE")
    arguments = parser.parse_args()
    if arguments.output.exists():
        parser.error(f"{arguments.output} exists already")
    try:
        passed = asyncio.run(
            compare(arguments.language, arguments.references, arguments.config, arguments.output)
        )
    except (OSError, ValueError, ConfigurationError, VoiceActivationError, httpx.HTTPError) as err:
        parser.error(f"{type(err).__name__}: {err}")
    if not passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
