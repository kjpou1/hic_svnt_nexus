"""The reference voice utility, with a simulated macOS. It plays and synthesizes nothing."""

import hashlib
import json
import subprocess
import wave
from pathlib import Path
from typing import Any

import macos_voice_reference as tool
import pytest

ALICE = "com.apple.voice.compact.it-IT.Alice"
EDDY = "com.apple.eloquence.it-IT.Eddy"
MONICA = "com.apple.voice.compact.es-ES.Monica"
SAMANTHA = "com.apple.voice.compact.en-US.Samantha"
FRED = "com.apple.speech.synthesis.voice.Fred"
AMAN = "com.apple.voice.Aman"
KANYA = "com.apple.voice.compact.th-TH.Kanya"


def entry(name: str, identifier: str, locale: str) -> dict[str, str]:
    voice = {"name": name, "identifier": identifier, "locale": locale}
    return voice | {"gender": "female", "demo": f"I am {name}."}


class MacOS:
    """Answers the commands of the utility. Voices in ``replaced`` sound like others."""

    def __init__(self) -> None:
        self.voices = [
            entry("Alice", ALICE, "it-IT"),
            entry("Eddy (Italian (Italy))", EDDY, "it-IT"),
            entry("Mónica", MONICA, "es-ES"),
            entry("Samantha", SAMANTHA, "en-US"),
            entry("Fred", FRED, "en-US"),
            entry("Aman", AMAN, "en-IN"),
            entry("Aman", f"{AMAN}.premium", "en-IN"),
            entry("Kanya", KANYA, "th-TH"),
        ]
        self.replaced = {EDDY: ALICE}
        self.seconds = 3.0
        self.rate = 24_000
        self.silent = False
        self.failure = ""
        self.played: list[tuple[str, str]] = []

    def run(self, command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        output = ""
        match command[0]:
            case "osascript":
                # Its quality differs from the list, as on a real Mac.
                usual = {"it-IT": ALICE.replace("compact", "super-compact"), "es-ES": MONICA}
                usual |= {"en-US": SAMANTHA, "en-IN": "", "th-TH": KANYA}
                output = json.dumps({"voices": self.voices, "defaults": usual, "system": SAMANTHA})
            case "sw_vers":
                output = "25G83\n"
            case "say":
                if self.failure:
                    return subprocess.CompletedProcess(command, 1, "", self.failure)
                voice, text = command[command.index("-v") + 1], options["input"]
                if "-o" in command:
                    self.render(voice, text, Path(command[command.index("-o") + 1]))
                else:
                    self.played.append((voice, text))
            case _:
                raise AssertionError(command)
        return subprocess.CompletedProcess(command, 0, output, "")

    def render(self, voice: str, text: str, path: Path) -> None:
        voice = self.replaced.get(voice, voice)
        sample = hashlib.sha256(f"{voice}{text}".encode()).digest()[:2]
        with wave.open(str(path), "wb") as file:
            file.setparams((1, 2, self.rate, 0, "NONE", ""))
            frames = int(self.seconds * self.rate)
            file.writeframes((b"\0\0" if self.silent else sample) * frames)


@pytest.fixture
def macos(monkeypatch: pytest.MonkeyPatch) -> MacOS:
    system = MacOS()
    monkeypatch.setattr(tool.subprocess, "run", system.run)
    return system


def call(*arguments: str) -> None:
    tool.execute(tool.parse_arguments(arguments))


def create(folder: Path, *arguments: str) -> None:
    call("generate", *arguments, "--output-dir", str(folder))


# Finding voices


@pytest.mark.parametrize(
    ("wanted", "names"),
    [
        ("it", ["Alice", "Eddy (Italian (Italy))"]),
        ("IT_it", ["Alice", "Eddy (Italian (Italy))"]),
        ("th", ["Kanya"]),
        ("es-MX", []),
        ("i", []),
    ],
)
def test_voices_are_selected_by_language_or_locale(
    macos: MacOS, wanted: str, names: list[str]
) -> None:
    assert [voice.name for voice in tool.discover().select(wanted)] == names


@pytest.mark.parametrize("wanted", ["Mónica", "mo\u0301nica", MONICA])
def test_a_voice_is_found_by_name_or_identifier(macos: MacOS, wanted: str) -> None:
    assert tool.discover().find(wanted).identifier == MONICA


def test_a_missing_voice_is_an_error_and_never_replaced(macos: MacOS, tmp_path: Path) -> None:
    with pytest.raises(tool.VoiceError, match='No voice "Federica" is installed'):
        create(tmp_path, "Federica")
    with pytest.raises(tool.VoiceError, match="Similar: Eddy"):
        create(tmp_path, "Eddy")
    assert not list(tmp_path.iterdir())


def test_a_shared_name_needs_an_identifier(macos: MacOS) -> None:
    with pytest.raises(tool.VoiceError, match=f"{AMAN}.premium"):
        tool.discover().find("Aman")
    assert tool.discover().find(f"{AMAN}.premium").identifier == f"{AMAN}.premium"


def test_a_missing_language_is_an_error(macos: MacOS) -> None:
    with pytest.raises(tool.VoiceError, match='No voice for "xx"'):
        call("list", "--language", "xx")


# Voices that macOS replaces


def test_the_usual_voice_is_real_and_its_double_is_not(macos: MacOS) -> None:
    catalog = tool.discover()
    assert tool.find_stand_ins(catalog, "it-IT") == {EDDY: ["Alice"]}
    assert tool.find_stand_ins(catalog, "en-US") == {}


def test_two_equal_voices_are_both_reported_if_neither_is_usual(macos: MacOS) -> None:
    macos.replaced = {AMAN: "other", f"{AMAN}.premium": "other"}
    assert set(tool.find_stand_ins(tool.discover(), "en-IN")) == {AMAN, f"{AMAN}.premium"}


def test_even_a_usual_voice_can_be_replaced_by_that_of_the_system(macos: MacOS) -> None:
    macos.replaced = {KANYA: SAMANTHA}
    assert tool.find_stand_ins(tool.discover(), "th-TH") == {KANYA: ["Samantha"]}


def test_a_replaced_voice_is_refused_unless_allowed(macos: MacOS, tmp_path: Path) -> None:
    with pytest.raises(tool.VoiceError, match="sounds exactly like Alice"):
        create(tmp_path, EDDY)
    assert not list(tmp_path.iterdir())
    create(tmp_path, EDDY, "--allow-identical", "--name", "eddy")
    assert json.loads((tmp_path / "eddy.json").read_text())["sounds_exactly_like"] == ["Alice"]


def test_the_list_marks_replaced_voices(macos: MacOS, capsys: pytest.CaptureFixture[str]) -> None:
    call("list", "--language", "it", "--check")
    output = capsys.readouterr().out
    assert output.count("SOUNDS LIKE Alice") == 1
    assert "2 voices, 1 with a sound of their own" in output


# References


def test_a_reference_has_recording_words_and_metadata(macos: MacOS, tmp_path: Path) -> None:
    create(tmp_path / "new", "Mónica", "--text", "  ¡Hola\n a todos! ")
    folder = tmp_path / "new"
    assert {path.name for path in folder.iterdir()} == {
        "es-ES-monica.wav",
        "es-ES-monica.txt",
        "es-ES-monica.json",
    }
    assert (folder / "es-ES-monica.txt").read_text(encoding="utf-8") == "¡Hola a todos!\n"
    with wave.open(str(folder / "es-ES-monica.wav")) as file:
        assert file.getparams()[:4] == (1, 2, 24_000, 72_000)
    metadata = json.loads((folder / "es-ES-monica.json").read_text(encoding="utf-8"))
    assert metadata["voice"]["identifier"] == MONICA
    assert metadata["voice"]["locale"] == "es-ES"
    assert metadata["text"] == "¡Hola a todos!"
    assert metadata["audio"]["seconds"] == 3.0
    for kind in ("wav", "txt"):
        content = (folder / f"es-ES-monica.{kind}").read_bytes()
        assert metadata["sha256"][kind] == hashlib.sha256(content).hexdigest()


@pytest.mark.parametrize("kind", ["wav", "txt", "json"])
def test_nothing_is_overwritten(macos: MacOS, tmp_path: Path, kind: str) -> None:
    existing = tmp_path / f"it-IT-alice.{kind}"
    existing.write_text("mine")
    with pytest.raises(tool.VoiceError, match="exists already"):
        create(tmp_path, "Alice")
    assert list(tmp_path.iterdir()) == [existing]
    assert existing.read_text() == "mine"


def test_a_file_that_appears_meanwhile_is_kept_and_nothing_else_is_left(tmp_path: Path) -> None:
    (tmp_path / "b").write_text("mine")
    with pytest.raises(tool.VoiceError, match="not written"):
        tool._write_new({tmp_path / "a": b"1", tmp_path / "b": b"2"})
    assert [path.name for path in tmp_path.iterdir()] == ["b"]
    assert (tmp_path / "b").read_text() == "mine"


@pytest.mark.parametrize("name", ["", "..", "a/b", "/a"])
def test_a_name_stays_in_the_folder(macos: MacOS, tmp_path: Path, name: str) -> None:
    with pytest.raises(tool.VoiceError, match="no name for a file"):
        create(tmp_path, "Alice", "--name", name)


def test_other_languages_need_a_text(macos: MacOS, tmp_path: Path) -> None:
    with pytest.raises(tool.VoiceError, match="use --text"):
        create(tmp_path, "Kanya")
    create(tmp_path, "Kanya", "--text", "สวัสดี")
    assert (tmp_path / "th-TH-kanya.txt").read_text(encoding="utf-8") == "สวัสดี\n"


def test_a_text_can_come_from_a_file(macos: MacOS, tmp_path: Path) -> None:
    source = tmp_path / "words"
    source.write_text("- Ciao a tutti\n", encoding="utf-8")
    create(tmp_path / "new", "Alice", "--text-file", str(source))
    assert (tmp_path / "new/it-IT-alice.txt").read_text() == "- Ciao a tutti\n"
    source.write_bytes(b"\xff")
    with pytest.raises(tool.VoiceError, match="UTF-8"):
        create(tmp_path / "other", "Alice", "--text-file", str(source))


@pytest.mark.parametrize("text", [" ", "a" * 1001, "Ciao [[slnc 500]] a tutti"])
def test_unusable_texts_are_refused(macos: MacOS, tmp_path: Path, text: str) -> None:
    with pytest.raises(tool.VoiceError, match="text"):
        create(tmp_path, "Alice", "--text", text)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"seconds": 1.9}, "the service needs 2 s"),
        ({"silent": True, "replaced": {}}, "sounds exactly like|said nothing"),
        ({"rate": 22_050}, "another format"),
        ({"failure": "Opening output file failed"}, "say failed: Opening output file failed"),
    ],
)
def test_an_unusable_recording_leaves_no_files(
    macos: MacOS, tmp_path: Path, change: dict[str, Any], problem: str
) -> None:
    for name, value in change.items():
        setattr(macos, name, value)
    with pytest.raises(tool.VoiceError, match=problem):
        create(tmp_path, "Alice")
    assert not list(tmp_path.iterdir())


def test_a_preview_plays_and_writes_nothing(macos: MacOS) -> None:
    call("preview", "Alice", "--text", "Ciao")
    assert macos.played == [(ALICE, "Ciao")]


def test_without_macos_the_message_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*_: object, **__: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(tool.subprocess, "run", missing)
    with pytest.raises(tool.VoiceError, match="needs macOS"):
        tool.discover()
