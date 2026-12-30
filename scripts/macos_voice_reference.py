"""Creates reference voices for Qwen3-TTS with the speech synthesis of macOS.

A reference is a recording (.wav), its exact words (.txt), and how it was made (.json).
By default they go to assets/voice-references/, which Git ignores. Nothing is overwritten.

    uv run python scripts/macos_voice_reference.py list --language it --check
    uv run python scripts/macos_voice_reference.py preview Alice
    uv run python scripts/macos_voice_reference.py generate Alice
    uv run python scripts/macos_voice_reference.py generate Paulina --text "Hola a todos..."

macOS lists voices that it does not really have, and speaks with another one instead,
without an error. So a voice that sounds exactly like another one is refused.
"""

import argparse
import hashlib
import json
import platform
import re
import subprocess
import sys
import tempfile
import unicodedata
import wave
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from hic_svnt_nexus.core.audio import AudioFormat
from hic_svnt_nexus.inference.tts.qwen import (
    MAX_REFERENCE_AUDIO_BYTES,
    MAX_REFERENCE_TEXT_CHARACTERS,
)

OUTPUT_FOLDER = Path("assets/voice-references")

# What the model works with, so that the service converts nothing. The accepted voice
# donkey-reference-steady-1 has the same format.
REFERENCE_FORMAT = AudioFormat(rate=24_000, width=2, channels=1)
# The service refuses less; see "reference_audio" in its GET /capabilities.
MIN_REFERENCE_SECONDS = 2.0

# The words of donkey-reference-steady-1, in the languages that Qwen3-TTS can speak.
# Voices of all other languages can be used too, with --text.
DEFAULT_TEXTS = {
    "en": "Good morning. Everything is running normally, and there is nothing that needs your "
    "attention right now.",
    "it": "Buongiorno. Tutto funziona normalmente, e non c'è niente che richieda la tua "
    "attenzione in questo momento.",
    "es": "Buenos días. Todo funciona con normalidad, y no hay nada que requiera tu atención en "
    "este momento.",
    "fr": "Bonjour. Tout fonctionne normalement, et rien ne demande votre attention pour le "
    "moment.",
    "de": "Guten Morgen. Alles läuft normal, und es gibt gerade nichts, worum du dich kümmern "
    "musst.",
    "pt": "Bom dia. Tudo funciona normalmente, e não há nada que precise da sua atenção neste "
    "momento.",
    "ru": "Доброе утро. Всё работает нормально, и сейчас ничего не требует вашего внимания.",
    "zh": "早上好。一切运行正常，目前没有任何事情需要您处理。",
    "ja": "おはようございます。すべて正常に動いていて、今すぐ対応が必要なことは何もありません。",
    "ko": "좋은 아침입니다. 모든 것이 정상적으로 작동하고 있으며, 지금은 신경 쓰실 일이 없습니다.",
}

# The voices that `say` knows, with their identifiers, and the usual voice of each locale.
_DISCOVERY = """
ObjC.import('AppKit'); ObjC.import('AVFoundation');
const ids = $.NSSpeechSynthesizer.availableVoices, voices = [], defaults = {};
for (let i = 0; i < ids.count; i++) {
  const about = $.NSSpeechSynthesizer.attributesForVoice(ids.objectAtIndex(i));
  const get = key => ObjC.unwrap(about.objectForKey(key)) || '';
  const locale = get('VoiceLocaleIdentifier').replace(/_/g, '-');
  voices.push({name: get('VoiceName'), identifier: get('VoiceIdentifier'), locale: locale,
    gender: get('VoiceGender').replace('VoiceGender', '').toLowerCase(),
    demo: get('VoiceDemoText')});
  if (!(locale in defaults)) {
    const usual = $.AVSpeechSynthesisVoice.voiceWithLanguage(locale);
    defaults[locale] = usual.isNil() ? '' : ObjC.unwrap(usual.identifier);
  }
}
JSON.stringify({voices: voices, defaults: defaults,
  system: ObjC.unwrap($.NSSpeechSynthesizer.defaultVoice)})
"""


class VoiceError(Exception):
    """Something that the user can understand and correct."""


@dataclass(frozen=True, slots=True)
class Voice:
    name: str
    identifier: str
    locale: str
    """Such as ``it-IT``."""
    gender: str
    demo: str
    """What Apple lets this voice say to present itself."""

    @property
    def language(self) -> str:
        return self.locale.split("-", maxsplit=1)[0]


@dataclass(frozen=True, slots=True)
class Catalog:
    voices: tuple[Voice, ...]
    defaults: dict[str, str]
    """The identifier of the usual voice of each locale."""
    system: str
    """The identifier of the voice that macOS takes when it knows no better one."""

    def select(self, language: str | None) -> list[Voice]:
        """Return the voices of a language, such as ``it``, or of a locale, such as ``it-IT``."""
        if language is None:
            return list(self.voices)
        wanted = language.replace("_", "-").casefold()
        return [v for v in self.voices if wanted in (v.language.casefold(), v.locale.casefold())]

    def find(self, wanted: str) -> Voice:
        """Return the voice with this name or identifier."""
        key = _comparable(wanted)
        found = [v for v in self.voices if key in (_comparable(v.name), v.identifier.casefold())]
        if len(found) == 1:
            return found[0]
        if found:
            choices = "\n".join(f"  {v.identifier}" for v in found)
            raise VoiceError(f'Several voices are called "{wanted}". Use an identifier:\n{choices}')
        similar = [v.name for v in self.voices if _comparable(v.name).startswith(key)]
        hint = f" Similar: {', '.join(similar)}." if similar else ""
        raise VoiceError(
            f'No voice "{wanted}" is installed.{hint} "list" shows all of them. More can be '
            "downloaded in the system settings, under Accessibility > Read & Speak."
        )

    def is_default(self, voice: Voice) -> bool:
        # The quality within an identifier may differ between Apple's interfaces.
        usual = self.defaults.get(voice.locale, "")
        return voice.identifier.rpartition(".")[2] == usual.rpartition(".")[2]


def _comparable(name: str) -> str:
    # "ó" can be one character or two.
    return unicodedata.normalize("NFC", name).casefold()


# macOS


def _run(command: Sequence[str], text: str | None = None, timeout: float | None = 60) -> str:
    try:
        done = subprocess.run(
            command,
            input=text,
            capture_output=True,
            encoding="utf-8",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as err:
        raise VoiceError(f"{command[0]} is missing. This needs macOS") from err
    except subprocess.TimeoutExpired as err:
        raise VoiceError(f"{command[0]} did not finish within {timeout:g} s") from err
    if done.returncode != 0:
        raise VoiceError(f"{command[0]} failed: {done.stderr.strip() or done.returncode}")
    return done.stdout


def discover() -> Catalog:
    found = json.loads(_run(["osascript", "-l", "JavaScript", "-e", _DISCOVERY]))
    voices = sorted((Voice(**voice) for voice in found["voices"]), key=lambda v: (v.locale, v.name))
    if not voices:
        raise VoiceError("macOS reports no voices")
    return Catalog(tuple(voices), found["defaults"], found["system"])


def speak(voice: Voice, text: str) -> None:
    _run(["say", "-v", voice.identifier, "-f", "-"], text, timeout=None)


def render(identifier: str, text: str, path: Path) -> bytes:
    """Write ``text`` as a WAV file in ``REFERENCE_FORMAT``, and return its samples."""
    form = f"--data-format=LEI16@{REFERENCE_FORMAT.rate}"
    # By standard input, so that a text may begin with "-".
    _run(["say", "-v", identifier, "--file-format=WAVE", form, "-o", str(path), "-f", "-"], text)
    return read_reference(path)


def read_reference(path: Path) -> bytes:
    """Return the samples of a file. ``VoiceError`` unless it has ``REFERENCE_FORMAT``."""
    try:
        with wave.open(str(path), "rb") as file:
            actual = AudioFormat(file.getframerate(), file.getsampwidth(), file.getnchannels())
            pcm = file.readframes(file.getnframes())
    except (OSError, EOFError, wave.Error) as err:
        raise VoiceError(f"macOS created no usable WAV file: {err}") from err
    if actual != REFERENCE_FORMAT:
        raise VoiceError(f"macOS created another format than requested: {actual}")
    return pcm


def find_stand_ins(catalog: Catalog, locale: str) -> dict[str, list[str]]:
    """Return which voices of ``locale`` sound exactly like others: identifier to names.

    The usual voice of the locale counts as real, because the others are replaced by it.
    If two others are the same, it is unknown which one is real, and both are returned.
    The voice of the system is compared too, because it replaces what has no substitute.
    """
    voices = [voice for voice in catalog.voices if voice.locale == locale]
    compared = voices + [
        v for v in catalog.voices if v.identifier == catalog.system and v.locale != locale
    ]
    # All say the same. Any text will do if every voice can speak it.
    text = next((v.demo for v in voices if catalog.is_default(v)), voices[0].demo)
    text = text or DEFAULT_TEXTS["en"]
    sounds: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory() as folder:
        for voice in compared:
            pcm = render(voice.identifier, text, Path(folder) / "probe.wav")
            sounds[voice.identifier] = hashlib.sha256(pcm).digest()
    result: dict[str, list[str]] = {}
    for voice in voices:
        same = [
            other.name
            for other in compared
            if other.identifier != voice.identifier
            and sounds[other.identifier] == sounds[voice.identifier]
            and not (catalog.is_default(voice) and other.locale == locale)
        ]
        if same:
            result[voice.identifier] = same
    return result


# References


def prepare_text(text: str | None, voice: Voice) -> str:
    """Return what the voice will say, in one line, or raise ``VoiceError``."""
    if text is None:
        text = DEFAULT_TEXTS.get(voice.language)
        if text is None:
            raise VoiceError(f'There is no default sentence for "{voice.language}"; use --text')
    text = " ".join(text.split())
    if not text or len(text) > MAX_REFERENCE_TEXT_CHARACTERS:
        raise VoiceError(f"The text needs 1 to {MAX_REFERENCE_TEXT_CHARACTERS} characters")
    if "[[" in text:
        # They would be obeyed and not spoken, so the text would differ from the recording.
        raise VoiceError('The text contains "[[", which begins a command for macOS')
    return text


def default_name(voice: Voice) -> str:
    """Return a file name such as ``es-ES-monica``."""

    def simplify(value: str) -> str:
        plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
        return re.sub(r"[^a-z0-9]+", "-", plain.casefold()).strip("-")

    return f"{voice.locale}-{simplify(voice.name) or simplify(voice.identifier)}"


def generate(
    catalog: Catalog, voice: Voice, text: str, folder: Path, name: str, allow_identical: bool
) -> dict[str, object]:
    """Create the three files of a reference, and return its metadata."""
    if name in ("", ".", "..") or Path(name).name != name:
        raise VoiceError(f'"{name}" is no name for a file')
    paths = {kind: folder / f"{name}.{kind}" for kind in ("wav", "txt", "json")}
    for path in paths.values():
        if path.exists():
            raise VoiceError(f"{path} exists already. Choose another --name, or remove it")
    same = find_stand_ins(catalog, voice.locale).get(voice.identifier, [])
    if same and not allow_identical:
        raise VoiceError(
            f'"{voice.name}" sounds exactly like {", ".join(same)}, so macOS probably replaced '
            "it. Use that voice, or download this one in the system settings. "
            "--allow-identical creates the reference anyway"
        )
    with tempfile.TemporaryDirectory() as temporary:
        recording = Path(temporary) / "reference.wav"
        pcm = render(voice.identifier, text, recording)
        audio = recording.read_bytes()
    seconds = len(pcm) / REFERENCE_FORMAT.bytes_per_second
    if not any(pcm):
        raise VoiceError(f'"{voice.name}" said nothing. Can it speak the language of the text?')
    if seconds < MIN_REFERENCE_SECONDS:
        raise VoiceError(
            f"The recording has {seconds:.2f} s, and the service needs {MIN_REFERENCE_SECONDS:g} s."
            " Use a longer text"
        )
    if len(audio) > MAX_REFERENCE_AUDIO_BYTES:
        raise VoiceError(f"The recording has more than {MAX_REFERENCE_AUDIO_BYTES} bytes")
    metadata: dict[str, object] = {
        "source": "macOS speech synthesis",
        "voice": {key: value for key, value in asdict(voice).items() if key != "demo"},
        "sounds_exactly_like": same,
        "text": text,
        "audio": {"encoding": "PCM16", **asdict(REFERENCE_FORMAT), "seconds": round(seconds, 3)},
        "sha256": {
            "wav": hashlib.sha256(audio).hexdigest(),
            "txt": hashlib.sha256(_text_file(text)).hexdigest(),
        },
        "macos": {
            "version": platform.mac_ver()[0],
            "build": _run(["sw_vers", "-buildVersion"]).strip(),
        },
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    description = json.dumps(metadata, ensure_ascii=False, indent=2) + "\n"
    folder.mkdir(parents=True, exist_ok=True)
    _write_new(
        {
            paths["wav"]: audio,
            paths["txt"]: _text_file(text),
            paths["json"]: description.encode(),
        }
    )
    return metadata


def _text_file(text: str) -> bytes:
    # Nexus removes the line break when it reads the file.
    return f"{text}\n".encode()


def _write_new(files: dict[Path, bytes]) -> None:
    """Write all files, or none if one of them exists or cannot be written."""
    written: list[Path] = []
    try:
        for path, content in files.items():
            with path.open("xb") as file:
                written.append(path)
                file.write(content)
    except OSError as err:
        for path in written:
            path.unlink(missing_ok=True)
        raise VoiceError(f"The reference was not written: {err}") from err


# Commands


def show(catalog: Catalog, voices: Iterable[Voice], check: bool) -> None:
    voices = list(voices)
    stand_ins: dict[str, list[str]] = {}
    if check:
        for locale in sorted({voice.locale for voice in voices}):
            stand_ins |= find_stand_ins(catalog, locale)
    width = max(len(voice.name) for voice in voices)
    for voice in voices:
        line = f"{voice.locale:7} {voice.name:{width}}  {voice.gender:7} {voice.identifier}"
        if same := stand_ins.get(voice.identifier):
            line += f"  SOUNDS LIKE {', '.join(same)}"
        print(line)
    print(f"\n{len(voices)} voices", end="")
    print(f", {len(voices) - len(stand_ins)} with a sound of their own" if check else "")
    if not check:
        print("Not every voice in the list is really there; --check finds out.")


def parse_arguments(arguments: Sequence[str] | None = None) -> argparse.Namespace:
    description, _, details = (__doc__ or "").partition("\n\n")
    parser = argparse.ArgumentParser(
        description=description,
        epilog=details,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="show the installed voices")
    listing.add_argument("--language", metavar="CODE", help='such as "it" or "it-IT"')
    listing.add_argument(
        "--check",
        action="store_true",
        help="let each voice speak into a file, to find those that macOS replaces by others",
    )
    preview = commands.add_parser("preview", help="play a voice on this computer")
    creation = commands.add_parser("generate", help="create a reference")
    for command in (preview, creation):
        command.add_argument("voice", help="its name or identifier, as shown by list")
        source = command.add_mutually_exclusive_group()
        source.add_argument("--text", help="what it says; by default, a sentence in its language")
        source.add_argument("--text-file", type=Path, metavar="FILE", help="the same, from a file")
    creation.add_argument("--name", help="of the files, without extension; such as it-IT-alice")
    creation.add_argument("--output-dir", type=Path, default=OUTPUT_FOLDER, metavar="FOLDER")
    creation.add_argument(
        "--allow-identical",
        action="store_true",
        help="accept a voice that sounds exactly like another one",
    )
    return parser.parse_args(arguments)


def execute(arguments: argparse.Namespace) -> None:
    catalog = discover()
    if arguments.command == "list":
        voices = catalog.select(arguments.language)
        if not voices:
            raise VoiceError(f'No voice for "{arguments.language}" is installed')
        show(catalog, voices, arguments.check)
        return
    voice = catalog.find(arguments.voice)
    text = arguments.text
    if arguments.text_file is not None:
        try:
            text = arguments.text_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as err:
            raise VoiceError(f"{arguments.text_file} cannot be read as UTF-8 text: {err}") from err
    text = prepare_text(text, voice)
    if arguments.command == "preview":
        if same := find_stand_ins(catalog, voice.locale).get(voice.identifier):
            print(f"Warning: this sounds exactly like {', '.join(same)}", file=sys.stderr)
        print(f"{voice.name} ({voice.locale}): {text}")
        speak(voice, text)
        return
    name = default_name(voice) if arguments.name is None else arguments.name
    metadata = generate(catalog, voice, text, arguments.output_dir, name, arguments.allow_identical)
    print(json.dumps(metadata, ensure_ascii=False, indent=2))
    print(f"Created {arguments.output_dir / name} (.wav, .txt, .json)", file=sys.stderr)


def main() -> None:
    try:
        execute(parse_arguments())
    except VoiceError as err:
        sys.exit(f"Error: {err}")
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
