"""Experiments with one speech service each.

They use the adapter that conversations will use, and so also its single place. What is
spoken comes from fixed lists, so no speech of a person can reach a service from here.
"""

import array
import random
import re
import time
import unicodedata
import wave
from collections.abc import AsyncGenerator, Callable, Iterable
from contextlib import aclosing
from pathlib import Path
from typing import Literal

from hic_svnt_nexus.core.audio import SPEECH_FORMAT, AudioFormat
from hic_svnt_nexus.lab.events import (
    Check,
    ExperimentEvent,
    Measurement,
    StepEvent,
    TranscriptSeen,
)
from hic_svnt_nexus.lab.report import ExperimentError, dbfs, measured, report
from hic_svnt_nexus.voice.speech import (
    MAX_RECORDING_SECONDS,
    Speech,
    SpeechError,
    SpeechToText,
    TextToSpeech,
    check_recording,
    collect_speech,
)

Sentence = Literal[
    "en-short", "en-medium", "en-long", "en-maximum",
    "it-short", "it-medium", "it-long",
    "es-short", "es-medium", "es-long",
]  # fmt: skip
Sample = Literal[
    "en-short", "en-medium", "en-long",
    "it-short", "it-medium", "it-long",
    "es-short", "es-medium", "es-long",
    "silence", "noise",
]  # fmt: skip

# Relative to where Nexus is started. Created by scripts/speech_samples.py.
SAMPLE_FOLDER = Path("assets/speech-samples")

_COMPUTED_SECONDS = 3
_NOISE_LEVEL = 60  # About -55 dBFS, like a quiet room.

SENTENCES: dict[Sentence, str] = {
    # The first three are those of EXP-009.
    "en-short": "It is fourteen thirty two.",
    "en-medium": "The Moon orbits the Earth about every twenty seven days, and it always shows us "
    "nearly the same side.",
    "en-long": "Donkeys are social animals that form strong bonds with one another. They were "
    "first domesticated in Africa about six thousand years ago. Today they still carry loads, "
    "guard sheep and keep people company. They are often called stubborn, but that is mostly "
    "caution. A donkey stops to think before it does something that might be dangerous.",
    # As long as a reply may be.
    "en-maximum": "Long before there were clocks, people measured time by the sky. A stick in the "
    "ground threw a shadow, and the shadow moved as the day went on. At night, the stars turned "
    "slowly around one point, and sailors learned to read them like the hands of a watch. Water "
    "clocks came next. A bowl with a small hole emptied at a steady pace, so a speaker in court "
    "knew when to stop. Candles with marks did the same work in quiet monasteries. The first "
    "mechanical clocks had no hands at all. They only rang a bell, and the whole town lived by its "
    "sound. Later came the pendulum, which made clocks so exact that people began to notice how "
    "late they were. Ships needed something better, because a pendulum is useless on a rolling "
    "sea. After many years of patient work, a carpenter built a clock that kept time through "
    "storms, and sailors could finally tell how far they had travelled. Today an atom counts the "
    "seconds for us, and still we look up at the sun and guess the hour, as people always "
    "have done before us.",
    "it-short": "Che tempo fa oggi in montagna?",
    "it-medium": "La Luna gira intorno alla Terra circa una volta al mese, e ci mostra quasi "
    "sempre lo stesso lato.",
    "it-long": "Gli asini sono animali sociali che formano legami forti tra loro. Furono "
    "addomesticati in Africa migliaia di anni fa. Ancora oggi portano carichi, proteggono le "
    "pecore e fanno compagnia alle persone. Spesso vengono chiamati testardi, ma di solito è solo "
    "prudenza. Un asino si ferma a pensare prima di fare qualcosa che potrebbe essere pericoloso.",
    "es-short": "¿Qué tiempo hace hoy en la montaña?",
    "es-medium": "La Luna gira alrededor de la Tierra una vez al mes, y siempre nos muestra casi "
    "la misma cara.",
    "es-long": "Los burros son animales sociales que forman lazos fuertes entre ellos. Fueron "
    "domesticados en África hace miles de años. Todavía hoy llevan cargas, protegen a las ovejas "
    "y hacen compañía a las personas. A menudo los llaman tercos, pero casi siempre es solo "
    "prudencia. Un burro se para a pensar antes de hacer algo que podría ser peligroso.",
}

SAMPLES: dict[Sample, str | None] = {
    # Others than for synthesis, because these have no numbers. A service may write a
    # number as digits, which would count as errors although nothing was misunderstood.
    "en-short": "What is the weather like today?",
    "en-medium": "The Moon orbits the Earth about once a month, and it always shows us nearly the "
    "same side.",
    "en-long": "Donkeys are social animals that form strong bonds with one another. They were "
    "first domesticated in Africa a very long time ago. Today they still carry loads, guard sheep "
    "and keep people company. They are often called stubborn, but that is mostly caution. A donkey "
    "stops to think before it does something that might be dangerous.",
    "it-short": SENTENCES["it-short"],
    "it-medium": SENTENCES["it-medium"],
    "it-long": SENTENCES["it-long"],
    "es-short": SENTENCES["es-short"],
    "es-medium": SENTENCES["es-medium"],
    "es-long": SENTENCES["es-long"],
    # Computed, and without words.
    "silence": None,
    "noise": None,
}


def language_of(name: Sentence | Sample) -> str:
    """Return the language of something spoken, which begins its name."""
    return name.split("-", maxsplit=1)[0]


def recognition(
    stt: SpeechToText, sample: Sample, languages: Iterable[str] = ()
) -> AsyncGenerator[ExperimentEvent]:
    """Transcribe a sample, and compare the result with what was spoken.

    ``languages`` are the configured ones, whose probabilities are always reported.
    """
    return report(
        "recognition",
        {"sample": sample},
        _recognition(stt, sample, languages),
        began=time.monotonic(),
    )


def synthesis(
    tts: TextToSpeech, sentence: Sentence, keep: Callable[[Speech], None] | None = None
) -> AsyncGenerator[ExperimentEvent]:
    """Synthesize a sentence. ``keep`` gets the audio, which no event contains."""
    return report(
        "synthesis",
        {"sentence": sentence},
        _synthesis(tts, sentence, keep),
        began=time.monotonic(),
    )


async def _recognition(
    stt: SpeechToText, sample: Sample, languages: Iterable[str]
) -> AsyncGenerator[StepEvent]:
    pcm = read_sample(sample)
    yield measured("audio", len(pcm) / SPEECH_FORMAT.bytes_per_second)
    began = time.monotonic()
    try:
        transcript = await stt.transcribe(pcm)
    except SpeechError as err:
        raise ExperimentError(err.code) from err
    yield measured("completed_after", time.monotonic() - began)
    expected = SAMPLES[sample]
    yield TranscriptSeen(
        transcript.text,
        expected,
        transcript.language,
        language_probability=transcript.language_probability,
        language_probabilities=transcript.summarize_languages(languages),
    )
    if expected is None:
        return  # Whatever was understood is a finding, and not a failure.
    yield Measurement("words", len(_words(expected)), "")
    yield Measurement("word_errors", word_errors(expected, transcript.text), "")
    detected = transcript.language
    yield Check("language_detected", detected == language_of(sample), detected)


async def _synthesis(
    tts: TextToSpeech, sentence: Sentence, keep: Callable[[Speech], None] | None
) -> AsyncGenerator[StepEvent]:
    text = SENTENCES[sentence]
    observed = _Observed(tts)
    began = time.monotonic()
    try:
        # Reported only afterwards: a slow client must not keep the service taken.
        speech = await collect_speech(observed, text, language_of(sentence))
    except SpeechError as err:
        raise ExperimentError(err.code) from err
    elapsed = time.monotonic() - began
    if keep is not None:
        keep(speech)
    if observed.first is not None:
        yield measured("first_audio_after", observed.first - began)
    yield measured("completed_after", elapsed)
    yield measured("audio", len(speech.pcm) / speech.audio_format.bytes_per_second)
    yield Measurement("characters", len(text), "")
    yield Measurement("characters_per_second", round(len(text) / elapsed, 1), "")
    yield Measurement("peak", dbfs(observed.peak), "dBFS")


class _Observed:
    """A ``TextToSpeech`` that passes on another one, and measures its pieces."""

    def __init__(self, tts: TextToSpeech) -> None:
        self._tts = tts
        self.first: float | None = None
        self.peak = 0

    @property
    def audio_format(self) -> AudioFormat:
        return self._tts.audio_format

    def voice_for(self, language: str, voice: str | None = None) -> str:
        return self._tts.voice_for(language, voice)

    def gain_for(self, language: str, voice: str | None = None) -> float:
        return self._tts.gain_for(language, voice)

    async def prepare(self) -> None:
        await self._tts.prepare()

    async def synthesize(
        self, text: str, language: str, voice: str | None = None
    ) -> AsyncGenerator[bytes]:
        async with aclosing(self._tts.synthesize(text, language, voice)) as pieces:
            async for piece in pieces:
                if self.first is None:
                    self.first = time.monotonic()
                samples = array.array("h", piece)
                if samples:
                    self.peak = max(self.peak, max(samples), -min(samples))
                yield piece


def read_sample(sample: Sample) -> bytes:
    """Return the audio of ``sample``, or raise ``ExperimentError``."""
    count = _COMPUTED_SECONDS * SPEECH_FORMAT.rate
    if sample == "silence":
        return bytes(count * SPEECH_FORMAT.width)
    if sample == "noise":
        noise = random.Random(1)  # The same noise each time.
        return array.array(
            "h", (noise.randint(-_NOISE_LEVEL, _NOISE_LEVEL) for _ in range(count))
        ).tobytes()
    path = SAMPLE_FOLDER / f"{sample}.wav"
    try:
        if not path.is_file():  # A pipe could block forever.
            raise ExperimentError("sample_missing")
        # Less than a megabyte from a local file, which takes less than a millisecond.
        with wave.open(str(path), "rb") as reader:
            wanted = (SPEECH_FORMAT.rate, SPEECH_FORMAT.width, SPEECH_FORMAT.channels)
            if (reader.getframerate(), reader.getsampwidth(), reader.getnchannels()) != wanted:
                raise ExperimentError("sample_missing")
            # One more than allowed, so that a longer file is refused and not cut.
            pcm = reader.readframes(int(MAX_RECORDING_SECONDS * SPEECH_FORMAT.rate) + 1)
        check_recording(pcm)
    except (OSError, EOFError, ValueError, wave.Error) as err:
        raise ExperimentError("sample_missing") from err
    return pcm


def word_errors(expected: str, heard: str) -> int:
    """Count the words to replace, add or remove to get from one text to the other.

    Case and punctuation do not count.
    """
    target, words = _words(expected), _words(heard)
    # The distances of what was read of ``target`` so far to each beginning of ``words``.
    distances = list(range(len(words) + 1))
    for row, wanted in enumerate(target, start=1):
        diagonal, distances[0] = distances[0], row
        for column, word in enumerate(words, start=1):
            change = diagonal + (word != wanted)
            diagonal = distances[column]
            distances[column] = min(change, diagonal + 1, distances[column - 1] + 1)
    return distances[-1]


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFC", text).casefold().replace("’", "'")
    return re.findall(r"\w+(?:'\w+)*", plain)
