"""EXP-011: speed and accuracy of the speech services, through the adapters of Nexus.

Start both services yourself, on loopback, and directly before this, because their first
requests are measured too. Create the samples with scripts/speech_samples.py. Run from the
root of the repository, with a configuration that has [voice.stt] and [voice.tts]:

    uv run --frozen python docs/learning/experiments/EXP-011/benchmark.py \
        --config FILE --model qwen3.5:9b > benchmark.jsonl
    uv run --frozen python docs/learning/experiments/EXP-011/benchmark.py \
        --summarize benchmark.jsonl

Takes about 16 minutes. Only fixed sentences and synthetic speech are sent. Ollama gets
the request for a long story, again and again. A value counts as measured under load only
if Ollama generated all the time. Otherwise it is written as "invalid" and repeated.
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
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable
from contextlib import aclosing, suppress
from itertools import pairwise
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
# Ollama is under load only if it never paused for longer than this, in seconds.
LONGEST_PAUSE = 2.0
LONGEST_START = 60.0  # Including the time to load the model.
REST = 1.0  # After generating, before anything is measured without load.
ATTEMPTS = 3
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


async def longest_delay(
    work: Callable[[], Awaitable[object]], clock: Callable[[], float] = time.perf_counter
) -> Values:
    """Return how long, at most, the event loop kept another task waiting."""
    pause = 0.001
    longest = 0.0
    began = clock()
    watching = asyncio.Event()

    def observe() -> None:
        nonlocal longest
        longest = max(longest, clock() - began - pause)

    async def watch() -> None:
        nonlocal began
        while True:
            began = clock()
            watching.set()
            await asyncio.sleep(pause)
            observe()

    watcher = asyncio.create_task(watch())
    try:
        # Without this, the watcher would first run when the work suspends.
        await watching.wait()
        began = clock()
        await work()
        # The watcher could not run yet if the work blocked directly before its end.
        observe()
    finally:
        watcher.cancel()
        await asyncio.wait([watcher])
    return {"longest_delay": round(longest, 4)}


class GenerationError(Exception):
    """Ollama does not generate, so nothing can be measured under load."""


class Generation:
    """Keeps Ollama generating, and knows when it did not."""

    def __init__(self, client: httpx.AsyncClient, model: str) -> None:
        self._client = client
        self._model = model
        self._task: asyncio.Task[None] | None = None
        self._arrivals: list[float] = []

    async def _generate(self) -> None:
        body = {
            "model": self._model,
            "think": False,
            "options": {"num_ctx": 4096, "num_predict": 1000},
            "messages": [{"role": "user", "content": "Tell a very long story."}],
        }
        while True:
            before, done = len(self._arrivals), False
            async with self._client.stream("POST", f"{OLLAMA}/api/chat", json=body) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    answer = json.loads(line)
                    if "error" in answer:  # Also possible after status 200.
                        raise GenerationError("Ollama reported an error")
                    if answer["message"]["content"]:
                        self._arrivals.append(time.perf_counter())
                    done = done or answer["done"]
            if not done or len(self._arrivals) == before:
                raise GenerationError("an answer was empty or incomplete")

    async def ready(self) -> None:
        """Wait until Ollama generates now, and start it again if it had failed."""
        try:
            async with asyncio.timeout(LONGEST_START):
                await self._start()
        except TimeoutError as err:
            raise GenerationError("Ollama does not generate") from err

    async def _start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._generate())
        before = len(self._arrivals)
        while len(self._arrivals) < before + 5:  # Until the model is loaded.
            if self._task.done():
                error = None if self._task.cancelled() else self._task.exception()
                raise GenerationError("Ollama does not generate") from error
            await asyncio.sleep(0.02)

    async def stop(self) -> None:
        await self._disconnect()
        await asyncio.sleep(REST)

    async def _disconnect(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.wait([self._task])
            self._task = None

    async def during(self, case: Callable[[], Awaitable[Values]]) -> tuple[Values, str | None]:
        """Conduct ``case``. Also return why it was not under load, or ``None``."""
        await self.ready()
        task = self._task
        assert task is not None
        first = len(self._arrivals)
        began = time.perf_counter()
        values = await case()
        ended = time.perf_counter()
        during = len(self._arrivals) - first
        # Only the next piece shows that Ollama had not stopped shortly before the end.
        while not task.done() and len(self._arrivals) == first + during:
            if time.perf_counter() - ended > LONGEST_PAUSE:
                break
            await asyncio.sleep(0.01)
        moments = [began, *self._arrivals[first:], time.perf_counter()]
        pause = max(after - before for before, after in pairwise(moments))
        values |= {"generated_pieces": during, "longest_pause": round(pause, 3)}
        if task.done():
            error = None if task.cancelled() else task.exception()
            return values, f"generation ended: {type(error).__name__}"
        if during and pause <= LONGEST_PAUSE:
            return values, None
        # It may hang, so a repetition needs a new connection.
        await self._disconnect()
        return values, "generation paused" if during else "nothing was generated"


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
                idle = [*exchanges(stt, tts, SPEECH, SYNTHESIS), *others(stt, tts)]
                await run(idle, "idle", number, order)
                recordings = ("en-short", "en-medium", "en-long")
                loaded = exchanges(stt, tts, recordings, SYNTHESIS)
                try:
                    await run(loaded, "generating", number, order, generation)
                finally:
                    await generation.stop()
                print(f"round {number} of {rounds}", file=sys.stderr, flush=True)
            write("finished", rounds=rounds)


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
        where: Values = {"case": name, "condition": condition, "round": number}
        if generation is None:
            write("value", **where, **await case())
            continue
        for _ in range(ATTEMPTS):
            values, problem = await generation.during(case)
            if problem is None:
                write("value", **where, **values)
                break
            write("invalid", **where, reason=problem, **values)
        else:
            raise GenerationError(f"{name} could not be measured under load")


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


def summarize(lines: Iterable[str]) -> None:
    groups: dict[tuple[str, str], list[Values]] = defaultdict(list)
    invalid: list[Values] = []
    finished = False
    for line in lines:
        values = json.loads(line)
        if values["kind"] == "value":
            groups[values["case"], values["condition"]].append(values)
        elif values["kind"] == "invalid":
            invalid.append(values)
        finished = finished or values["kind"] == "finished"
    if not finished:
        print("INCOMPLETE: the benchmark did not reach its end.\n")
    for values in invalid:
        print(f"Not counted: {values['case']}, round {values['round']}: {values['reason']}")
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
        summarize(arguments.summarize.read_text(encoding="utf-8").splitlines())
    elif arguments.config:
        settings = load_settings(arguments.config, DEFAULT_ENV_FILE)
        try:
            asyncio.run(measure(settings, arguments.model, arguments.rounds))
        except GenerationError as err:
            sys.exit(f"The benchmark was ended: {err}")
    else:
        parser.error("either --config or --summarize is needed")


if __name__ == "__main__":
    main()
