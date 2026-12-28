"""EXP-009, part B: batch and streaming synthesis, and Whisper without speech.

Start both services yourself, on loopback. Run from the repository root, with the
reference voice in ``assets/``:

    uv run --frozen python docs/learning/experiments/EXP-009/speech_services.py \
        --tts http://127.0.0.1:7500 --stt http://127.0.0.1:5001 \
        --ollama http://127.0.0.1:11434 --model qwen3.5:9b

Leave out ``--stt`` or ``--ollama`` to skip their parts. Synthesis occupies the service
for about two minutes. Only fixed sentences and generated noise are sent.
"""

import argparse
import array
import base64
import io
import random
import statistics
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path

import httpx

TEXTS = {
    "short": "It is fourteen thirty two.",
    "medium": "The Moon orbits the Earth about every twenty seven days, and it always shows us "
    "nearly the same side.",
    "long": "Donkeys are social animals that form strong bonds with one another. They were first "
    "domesticated in Africa about six thousand years ago. Today they still carry loads, guard "
    "sheep and keep people company. They are often called stubborn, but that is mostly caution. "
    "A donkey stops to think before it does something that might be dangerous.",
}
BYTES_PER_SECOND = 24_000 * 4  # 32-bit floats, mono
Result = tuple[float, float, float, float]
"""First audio, completion, length of the audio, and longest gap if played at once."""


class Synthesis:
    def __init__(self, url: str, voice: Path) -> None:
        self._url = url
        self._client = httpx.Client(timeout=180, trust_env=False)
        self._voice = {
            "audio_base64": base64.b64encode(voice.with_suffix(".wav").read_bytes()).decode(),
            "reference_text": voice.with_suffix(".txt").read_text(encoding="utf-8").strip(),
            "language": "en",
            "seed": 7,
        }

    def batch(self, text: str) -> Result:
        began = time.monotonic()
        response = self._client.post(f"{self._url}/synthesize", json=self._voice | {"text": text})
        response.raise_for_status()
        elapsed = time.monotonic() - began
        with wave.open(io.BytesIO(base64.b64decode(response.json()["audio_base64"]))) as file:
            return elapsed, elapsed, file.getnframes() / file.getframerate(), 0.0

    def stream(self, text: str) -> Result:
        body = self._voice | {"text": text, "streaming_interval": 0.5}
        began = time.monotonic()
        first: float | None = None
        received = 0
        gap = 0.0
        with self._client.stream("POST", f"{self._url}/stream", json=body) as response:
            response.raise_for_status()
            for chunk in response.iter_raw():
                now = time.monotonic() - began
                if first is None:
                    first = now
                gap = max(gap, now - first - received / BYTES_PER_SECOND)
                received += len(chunk)
        assert first is not None
        return first, time.monotonic() - began, received / BYTES_PER_SECOND, gap

    def abandon_batch(self, text: str) -> None:
        try:
            self._client.post(
                f"{self._url}/synthesize", json=self._voice | {"text": text}, timeout=1.5
            )
        except httpx.TimeoutException:
            return
        raise RuntimeError("the request was not abandoned")

    def abandon_stream(self, text: str) -> None:
        body = self._voice | {"text": text, "streaming_interval": 0.5}
        with self._client.stream("POST", f"{self._url}/stream", json=body) as response:
            next(response.iter_raw())


def report(name: str, measure: Callable[[], Result], repetitions: int) -> None:
    results = [measure() for _ in range(repetitions)]
    first, complete, audio, _ = (statistics.median(values) for values in zip(*results, strict=True))
    slowest = max(result[1] for result in results)
    print(
        f"  {name:16} first={first:5.2f} complete={complete:5.2f} slowest={slowest:5.2f} "
        f"audio={audio:5.1f} gap={max(result[3] for result in results):.2f}",
        flush=True,
    )


def measure_synthesis(tts: Synthesis, ollama: str | None, model: str) -> None:
    tts.batch("Warm up.")
    print("Synthesis in seconds, medians of 3")
    for name, text in TEXTS.items():
        report(f"{name} batch", lambda text=text: tts.batch(text), 3)
        report(f"{name} stream", lambda text=text: tts.stream(text), 3)
    print("A short batch request after an abandoned long request")
    for name, abandon in (("batch", tts.abandon_batch), ("stream", tts.abandon_stream)):
        abandon(TEXTS["long"] * 2)
        print(f"  after {name:10} {tts.batch(TEXTS['short'])[0]:5.2f}", flush=True)
    if ollama is None:
        return

    stop = threading.Event()

    def generate() -> None:
        body = {
            "model": model,
            "think": False,
            "stream": False,
            "options": {"num_ctx": 4096, "num_predict": 200},
            "messages": [{"role": "user", "content": "Tell a long story."}],
        }
        while not stop.is_set():
            httpx.post(
                f"{ollama}/api/chat", json=body, timeout=120, trust_env=False
            ).raise_for_status()

    print("While Ollama generates, medians of 2")
    thread = threading.Thread(target=generate)
    thread.start()
    try:
        time.sleep(8)  # Until the model is loaded.
        report("medium batch", lambda: tts.batch(TEXTS["medium"]), 2)
        report("medium stream", lambda: tts.stream(TEXTS["medium"]), 2)
    finally:
        stop.set()
        thread.join()


def measure_recognition(url: str) -> None:
    rnd = random.Random(1)
    clips = {
        "3 s of silence": [0] * 48_000,
        "3 s of faint noise": [rnd.randint(-60, 60) for _ in range(48_000)],
    }
    print("Whisper without speech")
    for name, samples in clips.items():
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as file:
            file.setparams((1, 2, 16_000, 0, "NONE", "not compressed"))
            file.writeframes(array.array("h", samples).tobytes())
        response = httpx.post(
            f"{url}/v1/audio/transcriptions",
            files={"file": ("audio.wav", buffer.getvalue(), "audio/wav")},
            timeout=60,
            trust_env=False,
        )
        response.raise_for_status()
        result = response.json()
        print(
            f"  {name:20} {result['text'][:60]!r}, language {result['language']}, "
            f"probability {result['language_probability']:.2f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tts", required=True)
    parser.add_argument("--stt")
    parser.add_argument("--ollama")
    parser.add_argument("--model", default="qwen3.5:9b")
    parser.add_argument("--voice", type=Path, default=Path("assets/donkey-reference-v5"))
    arguments = parser.parse_args()
    if arguments.stt:
        measure_recognition(arguments.stt)
    measure_synthesis(Synthesis(arguments.tts, arguments.voice), arguments.ollama, arguments.model)


if __name__ == "__main__":
    main()
