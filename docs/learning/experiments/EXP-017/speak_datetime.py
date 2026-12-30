"""EXP-017: real answers about time and date, spoken by Qwen3-TTS, for listening.

Start Qwen3-TTS and the recognition yourself. Run from the root of the repository. The voice,
the services and the seed come from the configuration. Do not talk to the Donkey meanwhile.

    uv run --frozen python docs/learning/experiments/EXP-017/speak_datetime.py \
        --output assets/voice-experiments/datetime-1

With --reference, another voice speaks, whose exact words are beside it as .txt.

The folder must be new. It gets the replies, results.jsonl with what the recognition
understood, and listening.csv for the assessments, which only listeners can give.
"""

import argparse
import asyncio
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.append("scripts")

from speech_lab import write_wav
from speech_privacy_check import to_recording

from hic_svnt_nexus.core.config import DEFAULT_CONFIG_FILE, DEFAULT_ENV_FILE, load_settings
from hic_svnt_nexus.core.speech import check_voice, create_speech_services
from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.inference.tts.qwen import ReferenceVoice, Voices
from hic_svnt_nexus.skills.datetime.spoken import spoken
from hic_svnt_nexus.skills.datetime.spoken.convention import Convention
from hic_svnt_nexus.skills.datetime.written import WRITTEN
from hic_svnt_nexus.voice.speech import SpeechError, collect_speech

PROPOSED, EXACT = spoken(), spoken(Convention(count_back=False))
ANSWERS = [
    ("1200", PROPOSED, "time", "2026-12-29T12:00"),
    ("1230", PROPOSED, "time", "2026-12-29T12:30"),
    ("1300", PROPOSED, "time", "2026-12-29T13:00"),
    ("1435-a-counted-back", PROPOSED, "time", "2026-12-29T14:35"),
    ("1435-b-exact", EXACT, "time", "2026-12-29T14:35"),
    ("1435-c-digits", WRITTEN, "time", "2026-12-29T14:35"),
    ("1437", PROPOSED, "time", "2026-12-29T14:37"),
    ("1445", PROPOSED, "time", "2026-12-29T14:45"),
    ("date", PROPOSED, "date", "2026-12-29"),
    ("date-first", PROPOSED, "date", "2027-01-01"),
]


async def speak(config: Path, output: Path, languages: list[str], reference: Path | None) -> bool:
    settings = load_settings(config, DEFAULT_ENV_FILE)
    voices, passed, rows = check_voice(settings), True, []
    if reference is not None:
        words = reference.with_suffix(".txt").read_text(encoding="utf-8").strip()
        voices = Voices(ReferenceVoice(reference.read_bytes(), words, reference.stem))  # noqa: ASYNC240
    async with create_inference_client() as client:
        recognition, synthesis = create_speech_services(client, settings, voices)
        if recognition is None or synthesis is None:
            raise ValueError("[voice.stt] and [voice.tts] are both needed")
        output.mkdir(parents=True)  # noqa: ASYNC240  Nothing else runs here.
        with (output / "results.jsonl").open("x", encoding="utf-8") as results:
            for language in languages:
                for name, wording, query, moment in ANSWERS:
                    text = wording.answer(query, language, datetime.fromisoformat(moment))
                    file = f"{language}-{name}.wav"
                    result = {"file": file, "text": text, "voice": synthesis.voice_for(language)}
                    try:
                        speech = await collect_speech(synthesis, text, language)
                        write_wav(speech, output / file)
                        heard = await recognition.transcribe(to_recording(speech))
                        result |= {"understood": heard.text, "language": heard.language}
                    except SpeechError as err:
                        passed = False
                        result["error"] = err.code
                    print(json.dumps(result, ensure_ascii=False), file=results, flush=True)
                    print(" | ".join(str(value) for value in result.values()))
                    rows.append([file, text])
    # With a mark, so that spreadsheets recognize UTF-8.
    with (output / "listening.csv").open("x", encoding="utf-8-sig", newline="") as sheet:
        writer = csv.writer(sheet)
        writer.writerow(["file", "text", "listener", "natural wording", "clear speech", "notes"])
        for listener in ("Kenneth", "Irene"):
            writer.writerows([*row, listener, "", "", ""] for row in rows)
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--output", type=Path, required=True, metavar="FOLDER")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_FILE, metavar="FILE")
    parser.add_argument("--language", nargs="+", default=["en", "it", "es"])
    parser.add_argument("--reference", type=Path, metavar="WAV", help="another voice")
    arguments = parser.parse_args()
    if arguments.output.exists():
        parser.error(f"{arguments.output} exists already")
    if not asyncio.run(
        speak(arguments.config, arguments.output, arguments.language, arguments.reference)
    ):
        sys.exit(1)


if __name__ == "__main__":
    main()
