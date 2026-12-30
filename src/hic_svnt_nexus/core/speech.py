"""Activation of what voice needs, for the runtime and for scripts."""

import platform
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx

from hic_svnt_nexus.core.audio import SPEECH_FORMAT
from hic_svnt_nexus.core.config import (
    ReferenceVoiceConfig,
    Settings,
    TextToSpeechConfig,
    is_loopback,
)
from hic_svnt_nexus.inference.stt.whisper import WhisperTranscriber
from hic_svnt_nexus.inference.tts.qwen import (
    MAX_REFERENCE_AUDIO_BYTES,
    MAX_REFERENCE_TEXT_CHARACTERS,
    QwenSynthesizer,
    ReferenceVoice,
    Voices,
)
from hic_svnt_nexus.voice.endpointing import ListeningLimits
from hic_svnt_nexus.voice.policies import VoicePolicy
from hic_svnt_nexus.voice.speech import SpeechToText, TextToSpeech
from hic_svnt_nexus.voice.tuning import VoiceTuning
from hic_svnt_nexus.voice.vad import DetectorFactory, VoiceActivityDetector

# Voices are offered by name from here, relative to where Nexus is started.
VOICES = (Path("assets"), Path("assets/voice-references"))


class VoiceActivationError(RuntimeError):
    """Something that voice needs is missing, or configured but cannot be used."""


def create_speech_services(
    client: httpx.AsyncClient, settings: Settings, voices: Voices | None
) -> tuple[SpeechToText | None, TextToSpeech | None]:
    """Create the adapters of the configured services. ``voices`` are from ``check_voice``."""
    stt, tts = settings.voice.stt, settings.voice.tts
    recognizer: SpeechToText | None = None
    synthesizer: TextToSpeech | None = None
    try:
        if stt is not None:
            recognizer = WhisperTranscriber(client, str(stt.base_url), stt.timeout)
        if tts is not None and voices is not None:
            synthesizer = QwenSynthesizer(client, str(tts.base_url), tts.timeout, voices, tts.seed)
    except ValueError as err:
        # The adapters' messages are fixed texts.
        raise VoiceActivationError(str(err)) from err
    return recognizer, synthesizer


def create_synthesizer(
    client: httpx.AsyncClient, settings: Settings, voice: TextToSpeechConfig | ReferenceVoiceConfig
) -> TextToSpeech | None:
    """Create another synthesis with one voice, for hearing it before it is used.

    Reads the files of the voice, so call it in a thread.
    """
    return create_speech_services(client, settings, Voices(read_voice(voice, "voice.tts")))[1]


def prepare_voices(synthesizer: TextToSpeech | None, settings: Settings) -> Callable[[], None]:
    """Read the voices of ``settings``, and return what makes ``synthesizer`` use them.

    Call this in a thread, and the result on the event loop.
    """
    voices = check_voice(settings)

    def use() -> None:
        if isinstance(synthesizer, QwenSynthesizer) and voices is not None:
            synthesizer.use(voices)

    return use


def create_detector_factory(settings: Settings) -> DetectorFactory | None:
    """Load the configured detector and try it, or return ``None`` without one.

    The library is imported only here, because it is an optional dependency. A problem
    never leads to another detector.
    """
    config = settings.voice.vad
    if config is None:
        return None
    mode = config.webrtc.mode
    try:
        from hic_svnt_nexus.voice.detectors.webrtc import WebRtcDetector

        detector: VoiceActivityDetector = WebRtcDetector(mode)
        silence = SPEECH_FORMAT.bytes_per_second * detector.frame_ms // 1000
        detector.is_speech(bytes(silence))
    except ModuleNotFoundError as err:
        if err.name != "webrtcvad":
            raise _unusable_detector(config.detector) from err
        raise VoiceActivationError(
            'voice.vad.detector = "webrtc" needs an optional dependency; install it with: '
            "uv sync --extra vad-webrtc (name all extras that you use in one command)"
        ) from err
    except Exception as err:
        raise _unusable_detector(config.detector) from err
    return lambda: WebRtcDetector(mode)


def listening_limits(settings: Settings) -> ListeningLimits:
    """Return the limits for conversations, and for experiments that examine them."""
    config = settings.voice.listening
    return ListeningLimits(
        end_silence=round(config.end_silence * 1000),
        lead_in=round(config.lead_in * 1000),
        lead_in_pause=round(config.lead_in_pause * 1000),
    )


def create_tuning(settings: Settings, revision: int = 1) -> VoiceTuning:
    """Create what a voice turn uses, after trying the detector."""
    voice = settings.voice
    values: dict[str, object] = {
        "languages": list(voice.languages),
        "min_language_probability": voice.min_language_probability,
        **voice.listening.model_dump(),
    }
    if voice.vad is not None:
        values["webrtc_mode"] = voice.vad.webrtc.mode
    return VoiceTuning(
        create_detector_factory(settings),
        frozenset(voice.languages),
        listening_limits(settings),
        voice.min_language_probability,
        revision,
        values,
    )


def _unusable_detector(name: str) -> VoiceActivationError:
    return VoiceActivationError(
        f'voice.vad.detector = "{name}" is installed, but cannot be used on this computer '
        f"({platform.system()}, {platform.machine()})"
    )


def check_voice(settings: Settings) -> Voices | None:
    """Check that the configured speech services may be used, without contacting them.

    Returns the voices if there is synthesis. As for inference, everything stays on this
    computer for now. That says nothing about who else can reach the services.
    """
    if settings.voice.enabled:
        needed = {
            "voice.vad": settings.voice.vad,
            "voice.stt": settings.voice.stt,
            "voice.tts": settings.voice.tts,
            "devices": settings.devices,
        }
        missing = [name for name, value in needed.items() if not value]
        if missing:
            raise VoiceActivationError(f"voice.enabled also needs: {', '.join(missing)}")
    services = {"voice.stt": settings.voice.stt, "voice.tts": settings.voice.tts}
    for name, service in services.items():
        if service is None:
            continue
        if not is_loopback(service.base_url.host or ""):
            raise VoiceActivationError(
                "for now, speech is limited to services on this computer; "
                f"{name}.base_url needs a loopback host"
            )
        if not is_loopback(settings.backend.host):
            raise VoiceActivationError(
                "for now, speech is refused while Nexus is reachable from the network; "
                f"listen on loopback, without --lan, or remove [{name}]"
            )
    policies = create_voice_policies(settings)
    if settings.voice.tts is None:
        return None
    return _read_voices(settings.voice.tts, tuple(policies.values()))


def find_voices() -> dict[str, Path]:
    """Return the recordings by name. Of two with the same name, the first folder wins."""
    return {
        file.stem: file
        for folder in reversed(VOICES)
        for file in folder.glob("*.wav")
        if file.is_file() and file.with_suffix(".txt").is_file()
    }


def create_voice_policies(settings: Settings) -> dict[str, VoicePolicy]:
    """Return the approved voices of each skill that has any.

    Raises ``VoiceActivationError`` unless each of them fits, and each language that the
    skill may answer in has one. Does not read the recordings.
    """
    policies: dict[str, VoicePolicy] = {}
    known = find_voices()
    for skill, config in settings.skills.items():
        if config.voice_mode == "default":
            continue
        setting = f"skills.{skill}.voices"
        tts = settings.voice.tts
        if tts is None:
            raise VoiceActivationError(f"{setting} needs [voice.tts]")
        if not known.keys() >= set(config.voices):
            raise VoiceActivationError(f"{setting} has a name without a recording")
        voices = {
            language: tuple(v for v in config.voices if _speaks(v, known[v], language, tts))
            for language in config.languages or settings.voice.languages
        }
        if missing := [language for language, names in voices.items() if not names]:
            raise VoiceActivationError(f"{setting} has no voice for: {', '.join(missing)}")
        if {name for names in voices.values() for name in names} != set(config.voices):
            raise VoiceActivationError(
                f"{setting} has a voice for a language that the skill does not answer in"
            )
        policies[skill] = VoicePolicy(config.voice_mode, voices)
    return policies


def _speaks(name: str, recording: Path, language: str, tts: TextToSpeechConfig) -> bool:
    """Whether a voice fits: by its name, such as "it-IT-anna", or because it is the default."""
    default = tts.language_voices.get(language, tts)
    return name.lower().split("-")[0] == language or _is_same(default, recording)


def _is_same(voice: TextToSpeechConfig | ReferenceVoiceConfig, recording: Path) -> bool:
    return voice.reference_audio.resolve() == recording.resolve()


def _read_voices(config: TextToSpeechConfig, policies: Sequence[VoicePolicy]) -> Voices:
    known = find_voices()
    approved = {
        (language, name): _read_approved(known[name], language, config)
        for policy in policies
        for language, names in policy.voices.items()
        for name in names
    }
    return Voices(
        read_voice(config, "voice.tts"),
        {
            language: read_voice(voice, f"voice.tts.language_voices.{language}")
            for language, voice in config.language_voices.items()
        },
        approved,
    )


def _read_approved(recording: Path, language: str, config: TextToSpeechConfig) -> ReferenceVoice:
    """Read a voice of a skill, with the volume that it has where it is a default voice.

    One that is nowhere a default voice has no volume, and so is left as it is.
    """
    defaults = (config.language_voices.get(language, config), config)
    volume = next(
        (
            voice.volume_db
            for voice in (*defaults, *config.language_voices.values())
            if _is_same(voice, recording)
        ),
        0,
    )
    voice = ReferenceVoiceConfig(
        reference_audio=recording,
        reference_text=recording.with_suffix(".txt"),
        volume_db=volume,
    )
    return read_voice(voice, "a voice of [skills]:")


def read_voice(config: TextToSpeechConfig | ReferenceVoiceConfig, section: str) -> ReferenceVoice:
    """Read one voice, with its volume. Errors name ``section``, and neither path nor content."""
    audio = _read_file(
        config.reference_audio, MAX_REFERENCE_AUDIO_BYTES, f"{section}.reference_audio"
    )
    # A character has at most four bytes.
    text = _read_file(
        config.reference_text, 4 * MAX_REFERENCE_TEXT_CHARACTERS, f"{section}.reference_text"
    )
    problem = f"{section}.reference_text must be UTF-8 text"
    try:
        return ReferenceVoice(
            audio, text.decode("utf-8").strip(), config.reference_audio.stem, config.volume_db
        )
    except UnicodeDecodeError:
        pass  # Raised below, without the original error, which holds the text.
    except ValueError as err:
        # A fixed text that names the setting.
        problem = f"{section}.{err}"
    raise VoiceActivationError(problem)


def _read_file(path: Path, max_bytes: int, setting: str) -> bytes:
    """Read ``path``, but not more than one byte over the limit, whatever it is."""
    try:
        if not path.is_file():  # A pipe could block the start forever.
            raise FileNotFoundError
        with path.open("rb") as file:
            content = file.read(max_bytes + 1)
    except OSError as err:
        # Neither the path nor the original message, which has it.
        reason = type(err).__name__
    else:
        if len(content) <= max_bytes:
            return content
        reason = f"more than {max_bytes} bytes"
    raise VoiceActivationError(f"{setting} cannot be used: {reason}")
