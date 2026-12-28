"""Collects evidence for the privacy gate of the speech services; see
docs/specifications/milestone-04-speech-services.md, section 9.

It sends synthetic speech and defective requests to the configured services. Then it
searches for traces of them in the output of the services, in temporary folders and in
Nexus. It stops no service and deletes nothing. Only a person can confirm the gate.

    uv run python scripts/speech_privacy_check.py

The services must write their output to files, and run as the same user. Needs lsof and ps.
"""

import argparse
import array
import asyncio
import base64
import io
import logging
import re
import subprocess
import sys
import time
import wave
from collections.abc import Awaitable, Callable, Iterable
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx
from speech_lab import speech_services

from hic_svnt_nexus.core.audio import SPEECH_FORMAT
from hic_svnt_nexus.core.config import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_ENV_FILE,
    ConfigurationError,
    Settings,
    TextToSpeechConfig,
    is_loopback,
    load_settings,
)
from hic_svnt_nexus.core.speech import VoiceActivationError
from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.voice.speech import Speech, SpeechToText, TextToSpeech, collect_speech

PHRASE = "The crimson walrus plays the accordion in Reykjavik"
# Each alone is a trace, because a transcript may differ in the other words.
RARE_WORDS = ("walrus", "accordion", "reykjavik")
DEFAULT_OLLAMA = "http://127.0.0.1:11434"
_TRACE_BYTES = 24
# Larger files are named instead of searched.
_MAX_FILE_BYTES = 200_000_000


@dataclass
class Report:
    failed: bool = False

    def add(self, passed: bool, subject: str, detail: str) -> None:
        self.failed = self.failed or not passed
        print(f"{'ok    ' if passed else 'FAILED'}  {subject}: {detail}", flush=True)


@dataclass(frozen=True)
class Process:
    pid: int
    addresses: tuple[str, ...]
    started: float
    program: Path | None
    outputs: tuple[Path, ...]
    temporary: Path


@dataclass
class Traces:
    """What may not be found anywhere, under a name that may be printed."""

    texts: dict[str, str] = field(default_factory=dict)
    sequences: dict[str, list[bytes]] = field(default_factory=dict)

    def found_in(self, content: bytes) -> list[str]:
        lowered = content.lower()
        names = [name for name, text in self.texts.items() if text.lower().encode() in lowered]
        for name, sequences in self.sequences.items():
            if any(sequence in content for sequence in sequences):
                names.append(name)
        return names


def samples_of(data: bytes) -> list[bytes]:
    """Return distinctive sequences of ``data``, from its beginning, middle and end."""
    found: list[bytes] = []
    for part in (0.2, 0.5, 0.8):
        # Silence would also occur elsewhere.
        for start in range(int(len(data) * part), len(data) - _TRACE_BYTES, _TRACE_BYTES):
            sequence = data[start : start + _TRACE_BYTES]
            if len(set(sequence)) > _TRACE_BYTES // 2:
                found.append(sequence)
                break
    if not found:
        raise ValueError("nothing distinctive to search for")
    return found


def words_of(text: str, count: int = 4) -> str:
    """Return some words from the middle of ``text``."""
    words = text.split()
    middle = max(len(words) // 2 - count // 2, 0)
    return " ".join(words[middle : middle + count])


class Places:
    """Where traces are searched: what the outputs got since the start, and new files."""

    def __init__(self, outputs: Iterable[Path], folders: Iterable[Path]) -> None:
        self.outputs = {path: path.stat().st_size for path in outputs}
        self._read = dict(self.outputs)
        self._searched: set[tuple[Path, int]] = set()
        self.folders = sorted({folder.resolve() for folder in folders})
        self._began = time.time() - 1  # File systems may round.
        self.skipped: set[Path] = set()

    def search(self, traces: Traces) -> list[str]:
        """Search what is new since the last call, so that each case answers for itself."""
        findings: list[str] = []
        for path, offset in self._read.items():
            with path.open("rb") as file:
                file.seek(offset)
                content = file.read()
            # The last line may be incomplete, and is then searched again.
            self._read[path] = offset + content.rfind(b"\n") + 1
            findings += [f"{name} in {path}" for name in traces.found_in(content)]
        for path in self._new_files():
            try:
                version = (path, path.stat().st_mtime_ns)
                if version in self._searched:
                    continue
                self._searched.add(version)
                if path.stat().st_size > _MAX_FILE_BYTES:
                    self.skipped.add(path)
                    continue
                content = path.read_bytes()
            except FileNotFoundError:
                continue  # Deleted meanwhile, as it should be.
            except OSError:
                self.skipped.add(path)
                continue
            findings += [f"{name} in {path}" for name in traces.found_in(content)]
        return findings

    def _new_files(self) -> list[Path]:
        new: list[Path] = []
        for folder in self.folders:
            for parent, _, names in folder.walk(on_error=self._skip):
                for name in names:
                    path = parent / name
                    try:
                        recent = path.is_file() and path.stat().st_mtime >= self._began
                    except OSError:
                        self.skipped.add(path)
                        continue
                    if recent and not path.is_symlink() and path not in self.outputs:
                        new.append(path)
        return new

    def _skip(self, error: OSError) -> None:
        self.skipped.add(Path(str(error.filename)))


# The running services


def run(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True, check=False).stdout


def listening(port: int) -> dict[int, tuple[str, ...]]:
    """Return the addresses on which each process listens for ``port``."""
    return parse_listeners(run("lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fpn"))


def parse_listeners(output: str) -> dict[int, tuple[str, ...]]:
    found: dict[int, tuple[str, ...]] = {}
    pid = 0
    for line in output.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("n"):
            found[pid] = (*found.get(pid, ()), line[1:].rpartition(":")[0].strip("[]"))
    return found


def examine(pid: int, addresses: tuple[str, ...]) -> Process:
    def files(descriptors: str) -> list[Path]:
        output = run("lsof", "-a", "-p", str(pid), "-d", descriptors, "-Fn")
        return [Path(line[1:]) for line in output.splitlines() if line.startswith("n/")]

    folder = next(iter(files("cwd")), Path("/"))
    command = run("ps", "-ww", "-p", str(pid), "-o", "command=").strip()
    # A script if there is one, or else the program itself.
    script = re.search(r"(\S+\.py)(?=\s|$)", command)
    program = folder / script[1] if script else Path(command.partition(" ")[0])
    started = run("env", "LC_ALL=C", "ps", "-p", str(pid), "-o", "lstart=").strip()
    environment = run("ps", "-Eww", "-p", str(pid), "-o", "command=")
    temporary = re.search(r"\sTMPDIR=(\S+)", environment)
    return Process(
        pid,
        addresses,
        datetime.strptime(started, "%a %b %d %H:%M:%S %Y").timestamp(),
        program if program.is_file() else None,
        tuple(sorted({path for path in files("1,2") if path.is_file()})),
        Path(temporary[1]) if temporary else Path("/tmp"),
    )


def check_service(name: str, url: str, report: Report, needs_output: bool) -> list[Process]:
    port = httpx.URL(url).port or 80
    processes = [examine(pid, addresses) for pid, addresses in listening(port).items()]
    if not processes:
        report.add(False, name, f"nothing listens on port {port}")
    for process in processes:
        local = all(is_loopback(address) for address in process.addresses)
        report.add(local, f"{name} listens", ", ".join(process.addresses))
        if process.program is None:
            report.add(False, f"{name} runs", "the program of the process was not found")
        else:
            changed = process.program.stat().st_mtime
            current = process.started > changed
            detail = f"{process.program}, {'not ' if current else ''}changed since its start"
            report.add(current, f"{name} runs", detail)
        if needs_output:
            where = ", ".join(map(str, process.outputs)) or "not to a file, so nothing is proven"
            report.add(bool(process.outputs), f"{name} writes", where)
    return processes


# The requests


def to_recording(speech: Speech) -> bytes:
    """Convert a reply to the format of a recording, by linear interpolation."""
    source = array.array("h", speech.pcm)
    step = speech.audio_format.rate / SPEECH_FORMAT.rate
    result = array.array("h")
    for i in range(int((len(source) - 1) / step)):
        position = i * step
        left = int(position)
        share = position - left
        result.append(round(source[left] * (1 - share) + source[left + 1] * share))
    return result.tobytes()


def to_wav(pcm: bytes) -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as writer:
        writer.setparams((1, SPEECH_FORMAT.width, SPEECH_FORMAT.rate, 0, "NONE", ""))
        writer.writeframes(pcm)
    return file.getvalue()


class Requests:
    def __init__(
        self,
        client: httpx.AsyncClient,
        settings: Settings,
        stt: SpeechToText,
        tts: TextToSpeech,
        tts_config: TextToSpeechConfig,
        recording: bytes,
    ) -> None:
        assert settings.voice.stt is not None
        self._client = client
        self._stt, self._tts = stt, tts
        self._stt_url = f"{str(settings.voice.stt.base_url).rstrip('/')}/v1/audio/transcriptions"
        self._tts_url = f"{str(tts_config.base_url).rstrip('/')}/stream"
        self._recording = recording
        self._voice = tts_config.reference_audio.read_bytes()
        self._voice_text = tts_config.reference_text.read_text(encoding="utf-8").strip()

    def cases(self) -> dict[str, Callable[[], Awaitable[str | None]]]:
        """Return what is sent. Each returns why it proves nothing, or ``None``."""
        return {
            "success": self._success,
            "recognition, refused (422)": self._stt_refused,
            "recognition, damaged recording": self._stt_damaged,
            "recognition, abandoned": self._stt_abandoned,
            "synthesis, refused (422)": self._tts_refused,
            "synthesis, damaged reference voice": self._tts_damaged,
            "synthesis, abandoned before the answer": self._tts_abandoned_early,
            "synthesis, abandoned within the answer": self._tts_abandoned_late,
        }

    async def _success(self) -> str | None:
        await collect_speech(self._tts, PHRASE, "en")
        transcript = await self._stt.transcribe(self._recording)
        # Otherwise, a trace of the transcript could not be recognized.
        if not any(word in transcript.text.lower() for word in RARE_WORDS):
            return "the phrase was not understood"
        return None

    async def _stt_refused(self) -> str | None:
        answer = await self._client.post(self._stt_url, data={"prompt": PHRASE})
        return _unless(answer, answer.status_code == 422)

    async def _stt_damaged(self) -> str | None:
        damaged = b"RIFF" + self._recording
        files = {"file": ("speech.wav", damaged, "audio/wav")}
        answer = await self._client.post(self._stt_url, files=files, data={"prompt": PHRASE})
        return _unless(answer, answer.status_code >= 400)

    async def _stt_abandoned(self) -> str | None:
        return await _abandon(self._stt.transcribe(self._recording))

    async def _tts_refused(self) -> str | None:
        answer = await self._client.post(self._tts_url, json=self._reply() | {"unknown": PHRASE})
        return _unless(answer, answer.status_code == 422)

    async def _tts_damaged(self) -> str | None:
        # Without its header.
        voice = base64.b64encode(self._voice[100:]).decode()
        answer = await self._client.post(
            self._tts_url, json=self._reply() | {"audio_base64": voice}
        )
        return _unless(answer, answer.status_code >= 400)

    async def _tts_abandoned_early(self) -> str | None:
        return await _abandon(collect_speech(self._tts, PHRASE, "en"))

    async def _tts_abandoned_late(self) -> str | None:
        async with aclosing(self._tts.synthesize(f"{PHRASE}. " * 6, "en")) as pieces:
            await anext(pieces)
        return None

    def _reply(self) -> dict[str, object]:
        return {
            "text": PHRASE,
            "language": "en",
            "audio_base64": base64.b64encode(self._voice).decode(),
            "reference_text": self._voice_text,
        }


def _unless(answer: httpx.Response, expected: bool) -> str | None:
    return None if expected else f"unexpected status {answer.status_code}"


async def _abandon(exchange: Awaitable[object]) -> str | None:
    try:
        async with asyncio.timeout(0.2):
            await exchange
    except TimeoutError:
        return None
    return "the request was completed before it could be abandoned"


async def check(settings: Settings, settle: float) -> bool:
    report = Report()
    stt_config, tts_config = settings.voice.stt, settings.voice.tts
    if stt_config is None or tts_config is None:
        sys.exit("Both [voice.stt] and [voice.tts] must be configured")
    profile = settings.inference.profiles.get(settings.inference.active_profile or "")
    ollama = str(profile.base_url) if profile else DEFAULT_OLLAMA
    services = [
        *check_service("Speech recognition", str(stt_config.base_url), report, True),
        *check_service("Speech synthesis", str(tts_config.base_url), report, True),
    ]
    check_service("Inference", ollama, report, False)

    # Everything that Nexus and its libraries could log, at the most detailed level.
    own_log = io.StringIO()
    logging.basicConfig(level=logging.DEBUG, stream=own_log)
    folders = [Path("/tmp"), Path("data"), *(process.temporary for process in services)]
    outputs = {path for process in services for path in process.outputs}
    places = Places(outputs, [folder for folder in folders if folder.is_dir()])
    async with speech_services(settings) as (stt, tts), create_inference_client() as client:
        assert stt is not None
        assert tts is not None
        client.timeout = httpx.Timeout(60)
        recording = to_recording(await collect_speech(tts, f"{PHRASE}.", "en"))
        requests = Requests(client, settings, stt, tts, tts_config, recording)
        voice = tts_config.reference_audio.read_bytes()
        text = tts_config.reference_text.read_text(encoding="utf-8")
        traces = Traces(
            {
                **{f"the word {i + 1} of the phrase": w for i, w in enumerate(RARE_WORDS)},
                "the reference text": words_of(text),
            },
            {
                "the recording": samples_of(recording),
                "the recording in base64": samples_of(base64.b64encode(to_wav(recording))),
                "the reference voice": samples_of(voice),
                "the reference voice in base64": [
                    *samples_of(base64.b64encode(voice)),
                    *samples_of(base64.b64encode(voice[100:])),
                ],
            },
        )
        own_read = 0
        for case, send in requests.cases().items():
            if problem := await send():
                report.add(False, case, f"proves nothing: {problem}")
                continue
            # An abandoned request may still be computed.
            await asyncio.sleep(settle)
            findings = places.search(traces)
            logged = own_log.getvalue()[own_read:].encode()
            own_read += len(own_log.getvalue()[own_read:])
            findings += [f"{name} in Nexus" for name in traces.found_in(logged)]
            report.add(not findings, case, "; ".join(findings) or "no trace")

    for path, offset in places.outputs.items():
        grown = path.stat().st_size - offset
        report.add(grown > 0, "Searched", f"{grown} new bytes in {path}")
    for folder in places.folders:
        print(f"        Searched: new files in {folder}")
    for path in sorted(places.skipped):
        print(f"        NOT searched: {path}")
    print("Not covered: failures inside the models, memory, swap, backups, other computers.")
    return not report.failed


def main() -> None:
    parser = argparse.ArgumentParser(description="Collects evidence for the privacy gate.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_FILE, metavar="FILE")
    parser.add_argument(
        "--settle", type=float, default=4.0, help="seconds to wait before each search"
    )
    arguments = parser.parse_args()
    try:
        passed = asyncio.run(
            check(load_settings(arguments.config, DEFAULT_ENV_FILE), arguments.settle)
        )
    except (FileNotFoundError, ConfigurationError, VoiceActivationError) as err:
        parser.error(str(err))
    print("Every check passed." if passed else "At least one check FAILED.")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
