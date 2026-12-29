"""EXP-009, part A: WebRTC VAD and Silero VAD under the same rules for start and end.

Needs macOS (``say`` and its system sounds) and FFmpeg. Run from the repository root:

    uv run --frozen --with pysilero-vad==3.4.1 --with webrtcvad-wheels==2.0.14.post1 \
        python docs/learning/experiments/EXP-009/speech_detection.py

The rules are those of Kenneth's earlier loopback experiment with the Donkey. All audio
is generated: nothing is recorded, and the files are removed at the end. ``--keep DIR``
keeps them.
"""

import argparse
import array
import hashlib
import math
import random
import statistics
import subprocess
import tempfile
import time
import wave
import zlib
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import webrtcvad
from pysilero_vad import SileroVoiceActivityDetector

RATE = 16_000
SENTENCES = (
    ("Daniel", "What time is it?"),
    ("Daniel", "Tell me something interesting about donkeys and why people call them stubborn."),
    ("Samantha", "What day is it today?"),
    ("Samantha", "Could you explain how the tides work?"),
    ("Alice", "Che ore sono?"),
    ("Alice", "Raccontami qualcosa di interessante sulla luna."),
    ("Mónica", "¿Qué hora es?"),
    ("Mónica", "Cuéntame algo interesante sobre los burros."),
)
LEVELS = (-60, -50, -40, -30)
# Name, level of speech, kind and level of noise; all in dBFS.
CONDITIONS = (
    ("clean", -25, "white", -70),
    ("quiet voice", -42, "pink", -65),
    ("pink, 15 dB below", -30, "pink", -45),
    ("pink, 5 dB below", -30, "pink", -35),
    ("hum, 5 dB below", -30, "hum", -35),
    ("keyboard, 5 dB below", -30, "keyboard", -35),
    ("music, 10 dB below", -30, "music", -40),
)
Samples = list[float]


@dataclass(frozen=True)
class Detector:
    frame_ms: int
    needed: int
    window: int
    is_speech: Callable[[bytes], bool]


def webrtc(mode: int) -> Detector:
    vad = webrtcvad.Vad(mode)
    return Detector(20, 3, 5, lambda frame: vad.is_speech(frame, RATE))


def silero(threshold: float) -> Detector:
    vad = SileroVoiceActivityDetector()
    return Detector(32, 2, 3, lambda frame: vad(frame) >= threshold)


DETECTORS: dict[str, Callable[[], Detector]] = {
    "WebRTC mode 1": lambda: webrtc(1),
    "WebRTC mode 2": lambda: webrtc(2),
    "WebRTC mode 3": lambda: webrtc(3),
    "Silero 0.3": lambda: silero(0.3),
    "Silero 0.5": lambda: silero(0.5),
    "Silero 0.7": lambda: silero(0.7),
}


def find_speech(pcm: bytes, detector: Detector) -> tuple[str, int]:
    """Return why listening ended, and after how many milliseconds."""
    size = detector.frame_ms * RATE * 2 // 1000
    recent: deque[bool] = deque(maxlen=detector.window)
    started = False
    quiet = elapsed = 0
    for start in range(0, len(pcm) - size + 1, size):
        elapsed += detector.frame_ms
        voiced = detector.is_speech(pcm[start : start + size])
        if not started:
            recent.append(voiced)
            started = sum(recent) >= detector.needed
            if not started and elapsed >= 5_000:
                return "no speech", elapsed
        else:
            quiet = 0 if voiced else quiet + detector.frame_ms
            if quiet >= 800:
                return "silence", elapsed
        if elapsed >= 20_000:
            break
    return "not ended", elapsed


# Audio


def noise(kind: str, count: int, seed: str, sounds: list[Samples]) -> Samples:
    # The same for every detector and every run; hash() would differ between runs.
    rnd = random.Random(zlib.crc32(seed.encode()))
    match kind:
        case "white":
            return [rnd.gauss(0, 1) for _ in range(count)]
        case "pink":
            a = b = c = 0.0
            pink = []
            for _ in range(count):
                w = rnd.gauss(0, 1)
                a, b, c = (
                    0.99765 * a + w * 0.099046,
                    0.963 * b + w * 0.2965164,
                    0.57 * c + w * 1.0526913,
                )
                pink.append(a + b + c + w * 0.1848)
            return pink
        case "hum":
            return [
                sum(math.sin(math.tau * 50 * k * i / RATE) / k for k in (1, 2, 3, 4, 6))
                + rnd.gauss(0, 0.15)
                for i in range(count)
            ]
        case "keyboard":
            clicks = [rnd.gauss(0, 0.01) for _ in range(count)]
            position = 0
            while position < count:
                for i in range(min(400, count - position)):
                    clicks[position + i] += rnd.gauss(0, 1) * math.exp(-i / 70)
                position += int(RATE * rnd.uniform(0.09, 0.3))
            return clicks
        case "music":
            chords = ((220, 277, 330), (196, 247, 294), (262, 330, 392), (175, 220, 262))
            return [
                math.exp(-(i % 8000) / 6000)
                * sum(
                    math.sin(math.tau * tone * k * i / RATE) / k
                    for tone in chords[(i // 8000) % 4]
                    for k in (1, 2, 3)
                )
                for i in range(count)
            ]
        case "system sounds":
            joined: Samples = []
            while len(joined) < count:
                for sound in sounds:
                    joined += sound + [0.0] * 3000
            return joined[:count]
    raise ValueError(kind)


def at_level(samples: Samples, dbfs: float) -> Samples:
    rms = math.sqrt(sum(value * value for value in samples) / len(samples))
    gain = 10 ** (dbfs / 20) / rms
    return [value * gain for value in samples]


def to_pcm(samples: Samples) -> bytes:
    return array.array(
        "h", (max(-32768, min(32767, int(value * 32767))) for value in samples)
    ).tobytes()


def convert(source: Path, target: Path) -> Samples:
    command = ["ffmpeg", "-loglevel", "error", "-y", "-i", str(source)]
    subprocess.run([*command, "-ar", str(RATE), "-ac", "1", str(target)], check=True)
    with wave.open(str(target)) as file:
        return [value / 32768 for value in array.array("h", file.readframes(file.getnframes()))]


def create_fixtures(folder: Path) -> tuple[list[Samples], list[Samples]]:
    speech = []
    for number, (voice, text) in enumerate(SENTENCES, 1):
        spoken = folder / f"sentence-{number}.aiff"
        subprocess.run(["say", "-v", voice, "-o", str(spoken), text], check=True)
        samples = convert(spoken, spoken.with_suffix(".wav"))
        loud = [i for i, value in enumerate(samples) if abs(value) > 0.01]
        speech.append(samples[loud[0] : loud[-1] + 1])
    sounds = [
        convert(sound, folder / f"sound-{sound.stem}.wav")
        for sound in sorted(Path("/System/Library/Sounds").glob("*.aiff"))
    ]
    return speech, sounds


# Measurements


def without_speech(sounds: list[Samples]) -> None:
    kinds = ("white", "pink", "hum", "keyboard", "music", "system sounds")
    clips = {
        f"{kind} {level}": to_pcm(at_level(noise(kind, RATE * 6, f"{kind}{level}", sounds), level))
        for kind in kinds
        for level in LEVELS
    }
    print(f"\nWithout speech: false starts of {len(clips)} clips")
    for name, create in DETECTORS.items():
        wrong = [
            clip for clip, pcm in clips.items() if find_speech(pcm, create())[0] != "no speech"
        ]
        listed = (
            ", ".join(wrong)
            if len(wrong) <= 8
            else "all but " + ", ".join(clip for clip in clips if clip not in wrong)
        )
        print(f"  {name:14} {len(wrong):2}   {listed}")


def with_speech(speech: list[Samples], sounds: list[Samples]) -> None:
    clips: dict[str, list[tuple[bytes, float]]] = {}
    before = RATE * 7 // 10
    for name, speech_level, kind, noise_level in CONDITIONS:
        clips[name] = []
        for number, sentence in enumerate(speech):
            count = before + len(sentence) + RATE * 6
            mixed = at_level(noise(kind, count, f"{name}{number}", sounds), noise_level)
            for i, value in enumerate(at_level(sentence, speech_level)):
                mixed[before + i] += value
            clips[name].append((to_pcm(mixed), (before + len(sentence)) / RATE * 1000))
    print("\nWith speech, then 6 s without: 8 sentences for each condition")
    print("  'late' is the median time from the end of speech to the decision")
    for detector, create in DETECTORS.items():
        print(f"  {detector}")
        for name, cases in clips.items():
            missed = early = endless = 0
            late = []
            for pcm, end in cases:
                reason, elapsed = find_speech(pcm, create())
                if reason == "no speech":
                    missed += 1
                elif reason == "not ended":
                    endless += 1
                elif elapsed < end - 100:
                    early += 1
                else:
                    late.append(elapsed - end)
            median = f"{statistics.median(late):.0f} ms" if late else "-"
            print(
                f"    {name:22} missed={missed} cut early={early} "
                f"never ended={endless} late={median}"
            )


def cost(speech: list[Samples]) -> None:
    pcm = to_pcm(speech[1] + [0.0] * RATE)
    print("\nCPU time")
    for name, create in DETECTORS.items():
        detector = create()
        size = detector.frame_ms * RATE * 2 // 1000
        times = []
        for start in range(0, len(pcm) - size + 1, size):
            began = time.perf_counter()
            detector.is_speech(pcm[start : start + size])
            times.append(time.perf_counter() - began)
        print(
            f"  {name:14} {statistics.median(times) * 1e6:4.0f} us for a frame, "
            f"{max(times) * 1e6:4.0f} us at most, "
            f"{sum(times) / (len(pcm) / 2 / RATE) * 1000:.2f} ms for a second of audio"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", type=Path, help="keep the generated audio in this folder")
    keep: Path | None = parser.parse_args().keep
    with tempfile.TemporaryDirectory() as temporary:
        folder = keep or Path(temporary)
        folder.mkdir(parents=True, exist_ok=True)
        speech, sounds = create_fixtures(folder)
        print("SHA-256 of the sentences, first 16 digits. Another macOS may speak differently.")
        for number, (voice, text) in enumerate(SENTENCES, 1):
            digest = hashlib.sha256((folder / f"sentence-{number}.wav").read_bytes()).hexdigest()
            print(f"  {number} {digest[:16]} {voice}: {text}")
        without_speech(sounds)
        with_speech(speech, sounds)
        cost(speech)


if __name__ == "__main__":
    main()
