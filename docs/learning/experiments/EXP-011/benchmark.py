"""EXP-011: speed and accuracy of the speech services, through the adapters of Nexus.

Start both services yourself, on loopback, and directly before this, because their first
requests are measured too. Create the samples with scripts/speech_samples.py. Run from the
root of the repository, with a configuration that has [voice.stt] and [voice.tts]:

    uv run --frozen python docs/learning/experiments/EXP-011/benchmark.py \
        --config FILE --model qwen3.5:9b > benchmark.jsonl
    uv run --frozen python docs/learning/experiments/EXP-011/benchmark.py \
        --summarize benchmark.jsonl

Takes about 11 minutes. Only fixed sentences and synthetic speech are sent. Ollama gets
the request for a long story, again and again.
"""

import argparse
import asyncio
import hashlib
import json
import platform
import random
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing, asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import httpx

sys.path.append("scripts")

from speech_lab import speech_services
from speech_privacy_check import examine, listening

from hic_svnt_nexus.core.config import DEFAULT_ENV_FILE, Settings, load_settings
from hic_svnt_nexus.lab import speech as lab
from hic_svnt_nexus.lab.events import (
    ExperimentEvent,
    ExperimentFinished,
    Measurement,
    TranscriptSeen,
)
from hic_svnt_nexus.voice.speech import SpeechToText, TextToSpeech, collect_speech

OLLAMA = "http://127.0.0.1:11434"
ABANDONED_AFTER = 0.3
# The longest reply takes up to 20 s, so it is measured only in the first rounds.
ROUNDS_OF_THE_LONGEST = 3
SPEECH: tuple[lab.Sample, ...] = tuple(name for name, text in lab.SAMPLES.items() if text)
WITHOUT_SPEECH: tuple[lab.Sample, ...] = ("silence", "noise")
SYNTHESIS: tuple[lab.Sentence, ...] = ("en-short", "en-medium", "en-long", "en-maximum")

type Values = dict[str, Any]
type Case = tuple[str, Callable[[], Awaitable[Values]]]


def write(kind: str, **values: object) -> None:
    print(json.dumps({"kind": kind} | values, ensure_ascii=False), flush=True)


# What is measured


async def conduct(experiment: AsyncGenerator[ExperimentEvent]) -> Values:
    values: Values = {}
    async with aclosing(experiment) as events:
        async for event in events:
            if isinstance(event, Measurement):
                values[event.name] = event.value
            elif isinstance(event, TranscriptSeen):
                values |= {"text": event.text, "language": event.language}
            elif isinstance(event, ExperimentFinished):
                values |= {"outcome": event.outcome, "error": event.error}
    return values


async def after_abandoning(abandoned: Awaitable[object], following: Awaitable[Values]) -> Values:
    with suppress(TimeoutError):
        async with asyncio.timeout(ABANDONED_AFTER):
            await abandoned
            raise RuntimeError("the request was not abandoned")
    return await following


async def longest_delay(work: Callable[[], Awaitable[object]]) -> Values:
    """Return how long, at most, the event loop kept another task waiting."""
    delays: list[float] = []

    async def watch() -> None:
        while True:
            began = time.perf_counter()
            await asyncio.sleep(0.001)
            delays.append(time.perf_counter() - began - 0.001)

    watcher = asyncio.create_task(watch())
    try:
        await work()
    finally:
        watcher.cancel()
    return {"longest_delay": round(max(delays), 4)}


class Generation:
    """Keeps Ollama generating, and counts what arrives to prove that it does."""

    def __init__(self, client: httpx.AsyncClient, model: str) -> None:
        self._client = client
        self._model = model
        self.pieces = 0

    async def _generate(self) -> None:
        body = {
            "model": self._model,
            "think": False,
            "options": {"num_ctx": 4096, "num_predict": 1000},
            "messages": [{"role": "user", "content": "Tell a very long story."}],
        }
        while True:
            async with self._client.stream("POST", f"{OLLAMA}/api/chat", json=body) as response:
                response.raise_for_status()
                async for _ in response.aiter_lines():
                    self.pieces += 1

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        before = self.pieces
        task = asyncio.create_task(self._generate())
        try:
            while self.pieces < before + 5:  # Until the model is loaded.
                if task.done():
                    task.result()
                await asyncio.sleep(0.05)
            yield
        finally:
            task.cancel()
            await asyncio.wait([task])
            await asyncio.sleep(1)


async def measure(settings: Settings, model: str, rounds: int) -> None:
    order = random.Random(11)
    async with speech_services(settings) as (stt, tts):
        if stt is None or tts is None:
            sys.exit("[voice.stt] and [voice.tts] must be configured")
        async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
            await describe_setup(settings, client, model)
            generation = Generation(client, model)
            for name, case in (
                ("recognition en-short", lambda: conduct(lab.recognition(stt, "en-short"))),
                ("synthesis en-short", lambda: conduct(lab.synthesis(tts, "en-short"))),
            ):
                write("value", case=name, condition="first", round=0, **await case())
            await conduct(lab.synthesis(tts, "en-medium"))  # The end of warming up.
            for number in range(1, rounds + 1):
                sentences = SYNTHESIS if number <= ROUNDS_OF_THE_LONGEST else SYNTHESIS[:-1]
                idle = [*exchanges(stt, tts, SPEECH, sentences), *others(stt, tts)]
                await run(idle, "idle", number, order)
                async with generation.running():
                    recordings = ("en-short", "en-medium", "en-long")
                    loaded = exchanges(stt, tts, recordings, sentences)
                    await run(loaded, "generating", number, order, generation)
                print(f"round {number} of {rounds}", file=sys.stderr, flush=True)


def exchanges(
    stt: SpeechToText,
    tts: TextToSpeech,
    samples: tuple[lab.Sample, ...],
    sentences: tuple[lab.Sentence, ...],
) -> list[Case]:
    return [
        *(
            (f"recognition {name}", lambda name=name: conduct(lab.recognition(stt, name)))
            for name in samples
        ),
        *(
            (f"synthesis {name}", lambda name=name: conduct(lab.synthesis(tts, name)))
            for name in sentences
        ),
    ]


def others(stt: SpeechToText, tts: TextToSpeech) -> list[Case]:
    long_recording = lab.read_sample("en-long")
    long_text = lab.SENTENCES["en-long"]
    return [
        *(
            (f"recognition {name}", lambda name=name: conduct(lab.recognition(stt, name)))
            for name in WITHOUT_SPEECH
        ),
        (
            "recognition en-short after an abandoned one",
            lambda: after_abandoning(
                stt.transcribe(long_recording), conduct(lab.recognition(stt, "en-short"))
            ),
        ),
        (
            "synthesis en-short after an abandoned one",
            lambda: after_abandoning(
                collect_speech(tts, long_text, "en"), conduct(lab.synthesis(tts, "en-short"))
            ),
        ),
        (
            "event loop during synthesis en-long",
            lambda: longest_delay(lambda: collect_speech(tts, long_text, "en")),
        ),
        (
            "event loop during recognition en-long",
            lambda: longest_delay(lambda: stt.transcribe(long_recording)),
        ),
        ("event loop without work", lambda: longest_delay(lambda: asyncio.sleep(2))),
    ]


async def run(
    cases: list[Case],
    condition: str,
    number: int,
    order: random.Random,
    generation: Generation | None = None,
) -> None:
    order.shuffle(cases)
    for name, case in cases:
        before = generation.pieces if generation else 0
        values = await case()
        if generation:
            values["generated_pieces"] = generation.pieces - before
        write("value", case=name, condition=condition, round=number, **values)


# The setup


def output_of(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def describe_setup(settings: Settings, client: httpx.AsyncClient, model: str) -> None:
    assert settings.voice.stt is not None
    assert settings.voice.tts is not None
    voice = settings.voice.tts
    changed = output_of("git", "status", "--porcelain", "--", "src", "scripts").splitlines()
    write("nexus", revision=output_of("git", "rev-parse", "HEAD"), changed_files=changed)
    write(
        "computer",
        processor=output_of("sysctl", "-n", "machdep.cpu.brand_string"),
        memory_gib=int(output_of("sysctl", "-n", "hw.memsize")) // 2**30,
        macos=platform.mac_ver()[0],
        python=platform.python_version(),
    )
    for name, service in (("stt", settings.voice.stt), ("tts", voice)):
        for pid, addresses in listening(service.base_url.port or 80).items():
            process = examine(pid, addresses)
            command = output_of("ps", "-ww", "-p", str(pid), "-o", "command=").split()
            write(
                name,
                sha256=checksum(process.program) if process.program else None,
                arguments=command[1:],
                started_before_seconds=round(time.time() - process.started),
                timeout=service.timeout,
            )
    health = await client.get(f"{str(voice.base_url).rstrip('/')}/health")
    write("tts_health", **health.json())
    version = (await client.get(f"{OLLAMA}/api/version")).json()["version"]
    models = (await client.get(f"{OLLAMA}/api/tags")).json()["models"]
    digest = next(entry["digest"] for entry in models if entry["name"] == model)
    write("ollama", version=version, model=model, digest=digest)
    write(
        "fixtures",
        seed=voice.seed,
        reference_audio=checksum(voice.reference_audio),
        reference_text=checksum(voice.reference_text),
        samples={name: hashlib.sha256(lab.read_sample(name)).hexdigest() for name in lab.SAMPLES},
    )


# The summary


def summarize(path: Path) -> None:
    groups: dict[tuple[str, str], list[Values]] = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        values = json.loads(line)
        if values["kind"] == "value":
            groups[values["case"], values["condition"]].append(values)
    names = ("completed_after", "first_audio_after", "longest_delay")
    print(f"{'':46}{'':11}{'n':>3}  {'median':>7} {'slowest':>7}")
    for (case, condition), entries in sorted(groups.items()):
        for name in names:
            found = [entry[name] for entry in entries if name in entry]
            if found:
                print(
                    f"{case:46}{condition:11}{len(found):3}  {statistics.median(found):7.3f} "
                    f"{max(found):7.3f}  {name}"
                )
        errors = [entry["error"] for entry in entries if entry.get("error")]
        if errors:
            print(f"{case:46}{condition:11}{len(errors):3}  {', '.join(sorted(set(errors)))}")
    print("\nRecognition, all conditions")
    texts: dict[str, list[Values]] = defaultdict(list)
    for (case, _), entries in groups.items():
        texts[case] += [entry for entry in entries if "text" in entry]
    for case, entries in sorted(texts.items()):
        if not entries:
            continue
        languages = sorted({entry["language"] for entry in entries})
        errors = sorted({entry["word_errors"] for entry in entries if "word_errors" in entry})
        words = entries[0].get("words", 0)
        print(f"{case:46} n={len(entries)} languages={languages} word errors={errors} of {words}")
        if words == 0:
            print(f"{'':46} understood={sorted({entry['text'] for entry in entries})}")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--summarize", type=Path, metavar="FILE")
    parser.add_argument("--config", type=Path, metavar="FILE")
    parser.add_argument("--model", default="qwen3.5:9b")
    parser.add_argument("--rounds", type=int, default=10)
    arguments = parser.parse_args()
    if arguments.summarize:
        summarize(arguments.summarize)
    elif arguments.config:
        settings = load_settings(arguments.config, DEFAULT_ENV_FILE)
        asyncio.run(measure(settings, arguments.model, arguments.rounds))
    else:
        parser.error("either --config or --summarize is needed")


if __name__ == "__main__":
    main()
