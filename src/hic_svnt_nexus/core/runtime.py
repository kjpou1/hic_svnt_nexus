"""Application runtime: owns components and their lifecycle."""

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx

from hic_svnt_nexus.core.config import (
    ConfigurationError,
    InferenceConfig,
    InferenceProfile,
    Settings,
    TextToSpeechConfig,
    is_loopback,
    resolve_api_key,
)
from hic_svnt_nexus.core.events import EventBus
from hic_svnt_nexus.core.supervisor import TaskSupervisor
from hic_svnt_nexus.devices.manager import DeviceManager
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.records import RequestRecord
from hic_svnt_nexus.harness.router import PhraseRouter
from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider
from hic_svnt_nexus.inference.stt.whisper import WhisperTranscriber
from hic_svnt_nexus.inference.tts.qwen import (
    MAX_REFERENCE_AUDIO_BYTES,
    MAX_REFERENCE_TEXT_CHARACTERS,
    QwenSynthesizer,
    ReferenceVoice,
)
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.observability.activity import ActivityLog
from hic_svnt_nexus.observability.jsonl import BoundedFile, JsonlWriter, LineSink
from hic_svnt_nexus.observability.log import log_record
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.registry import SkillRegistry
from hic_svnt_nexus.voice.speech import SpeechToText, TextToSpeech

_LOGGER = logging.getLogger(__name__)
# Longer than for a file: the last record may need a new connection.
_EXPORT_STOP_TIMEOUT = 5.0


class InferenceActivationError(RuntimeError):
    """Inference is enabled but cannot be provided."""


class VoiceActivationError(RuntimeError):
    """A speech service is configured but cannot be used."""


class NexusRuntime:
    """Coordinates startup and shutdown of all long-lived components."""

    def __init__(self, settings: Settings, env_file: Path | None = None) -> None:
        # Every entry point needs a runtime, so none can bypass these checks. They come
        # before anything is created, and before any credential is read.
        self._inference_client: httpx.AsyncClient | None = None
        provider: OllamaProvider | None = None
        # One adapter for the whole process, so that all users share its single place.
        self.speech_to_text: SpeechToText | None = None
        self.text_to_speech: TextToSpeech | None = None
        profile = _check_inference(settings) if settings.inference.enabled else None
        voice = _check_voice(settings)
        if profile is not None or settings.voice.stt or settings.voice.tts:
            # Shared by all exchanges, so it is closed only when the runtime stops.
            self._inference_client = create_inference_client()
            if profile is not None:
                provider = _create_provider(self._inference_client, profile)
            self._create_speech_services(self._inference_client, settings, voice)
        self.settings = settings
        self.events = EventBus()
        self._supervisor = TaskSupervisor()
        self.devices = DeviceManager(settings.devices, self.events, self._supervisor)
        assistant = settings.assistant
        self.conversations = InMemoryConversationStore(
            max_conversations=assistant.max_conversations, max_turns=assistant.max_turns
        )
        skills = [DateTimeSkill(assistant.timezone)]
        self._record_writers = _create_record_writers(
            settings, [skill.name for skill in skills], env_file
        )
        self.activity = ActivityLog(settings.observability.jsonl)
        self.agent = AgentEngine(
            PhraseRouter(PHRASES),
            SkillRegistry(skills),
            self.conversations,
            step_timeout=assistant.step_timeout,
            max_text_length=assistant.max_message_length,
            provider=provider,
            generation=_generation_policy(settings.inference),
            observer=self._observe,
        )
        self._started_at: datetime | None = None

    @property
    def started_at(self) -> datetime | None:
        """When the runtime started, or ``None`` while it is stopped."""
        return self._started_at

    async def start(self) -> None:
        """Start all components; does not wait for devices to connect."""
        if self._started_at is not None:
            raise RuntimeError("runtime already started")
        if self._inference_client is not None and self._inference_client.is_closed:
            raise RuntimeError("a runtime with inference or speech cannot be started again")
        self._started_at = datetime.now(UTC)
        for writer in self._record_writers:
            writer.start()
        self._supervisor.start("event-log", self._log_events)
        self.devices.start()
        _LOGGER.info("Runtime started with %d device(s)", len(self.settings.devices))

    async def stop(self) -> None:
        """Cancel all tasks and wait for connections to close.

        Call it after runs and experiments have ended, because they need the client.
        """
        stopped = False
        try:
            stopped = await self._supervisor.stop()
        finally:
            try:
                if self._inference_client is not None:
                    await self._inference_client.aclose()
            finally:
                await asyncio.gather(*(writer.stop() for writer in self._record_writers))
        self._started_at = None
        if stopped:
            _LOGGER.info("Runtime stopped")
        else:
            # It does not end itself by force, because that would hide the defect.
            _LOGGER.error("The shutdown of the runtime is incomplete")

    def _create_speech_services(
        self, client: httpx.AsyncClient, settings: Settings, voice: ReferenceVoice | None
    ) -> None:
        stt, tts = settings.voice.stt, settings.voice.tts
        try:
            if stt is not None:
                self.speech_to_text = WhisperTranscriber(client, str(stt.base_url), stt.timeout)
            if tts is not None and voice is not None:
                self.text_to_speech = QwenSynthesizer(
                    client, str(tts.base_url), tts.timeout, voice, tts.seed
                )
        except ValueError as err:
            # The adapters' messages are fixed texts.
            raise VoiceActivationError(str(err)) from err

    def _observe(self, record: RequestRecord) -> None:
        try:
            for writer in self._record_writers:
                writer(record)
        finally:
            log_record(record)

    async def _log_events(self) -> None:
        with self.events.subscribe() as queue:
            while True:
                _LOGGER.info("%s", await queue.get())


def _check_inference(settings: Settings) -> InferenceProfile:
    """Return the active profile if it may be used, without quoting configured values.

    Keeping everything on this machine is a restriction of the first integration, until
    the API has authentication; see ADR 0005.
    """
    inference = settings.inference
    # Repeats rules of the configuration, because copying settings skips them.
    profile = inference.profiles.get(inference.active_profile or "")
    if profile is None or profile.model is None:
        raise InferenceActivationError("inference needs an active profile with a model")
    if profile.adapter != "ollama_native":
        raise InferenceActivationError(
            "only the ollama_native adapter is implemented; "
            "choose another active_profile or set inference.enabled to false"
        )
    if profile.api_key_env is not None:
        raise InferenceActivationError("the ollama_native adapter does not support api_key_env")
    if not is_loopback(profile.base_url.host or ""):
        raise InferenceActivationError(
            "for now, inference is limited to services on this computer; "
            "the active profile needs a base_url with a loopback host"
        )
    if not is_loopback(settings.backend.host):
        raise InferenceActivationError(
            "for now, inference is refused while Nexus is reachable from the network; "
            "listen on loopback, without --lan, or set inference.enabled to false"
        )
    return profile


def _check_voice(settings: Settings) -> ReferenceVoice | None:
    """Check that the configured speech services may be used, without contacting them.

    Returns the voice if there is synthesis. As for inference, everything stays on this
    computer for now. That says nothing about who else can reach the services.
    """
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
    return None if settings.voice.tts is None else _read_voice(settings.voice.tts)


def _read_voice(config: TextToSpeechConfig) -> ReferenceVoice:
    audio = _read_file(config.reference_audio, MAX_REFERENCE_AUDIO_BYTES, "reference_audio")
    # A character has at most four bytes.
    text = _read_file(config.reference_text, 4 * MAX_REFERENCE_TEXT_CHARACTERS, "reference_text")
    problem = "voice.tts.reference_text must be UTF-8 text"
    try:
        return ReferenceVoice(audio, text.decode("utf-8").strip())
    except UnicodeDecodeError:
        pass  # Raised below, without the original error, which holds the text.
    except ValueError as err:
        # A fixed text that names the setting.
        problem = f"voice.tts.{err}"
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
    raise VoiceActivationError(f"voice.tts.{setting} cannot be used: {reason}")


def _create_provider(client: httpx.AsyncClient, profile: InferenceProfile) -> OllamaProvider:
    try:
        return OllamaProvider(client, profile)
    except ValueError as err:
        # The adapter's messages are fixed texts.
        raise InferenceActivationError(str(err)) from err


def _create_record_writers(
    settings: Settings, skills: list[str], env_file: Path | None
) -> list[JsonlWriter]:
    names = set(skills)
    profile = settings.inference.profiles.get(settings.inference.active_profile or "")
    if profile is not None:
        names |= {profile.provider, profile.model or profile.provider}
    writers: list[JsonlWriter] = []
    file = settings.observability.jsonl
    if file.enabled:
        writers.append(JsonlWriter(BoundedFile(file.path, file.max_bytes, file.max_files), names))
    if settings.observability.langsmith.enabled:
        exporter = _create_exporter(settings, env_file)
        if exporter is not None:
            writers.append(
                JsonlWriter(
                    exporter,
                    names,
                    subject="request records in LangSmith",
                    stop_timeout=_EXPORT_STOP_TIMEOUT,
                )
            )
    return writers


def _create_exporter(settings: Settings, env_file: Path | None) -> LineSink | None:
    """Prepare the export, or explain in the log why Nexus runs without it."""
    config = settings.observability.langsmith
    try:
        # Imported only here, because the dependency is optional.
        from hic_svnt_nexus.observability.langsmith import LangSmithExporter

        key = resolve_api_key(config, env_file)
        exporter = LangSmithExporter(config, key.get_secret_value() if key else "")
    except ImportError:
        reason = "install the optional dependency with: uv sync --extra langsmith"
    except ConfigurationError as error:
        reason = str(error)
    except Exception as error:  # noqa: BLE001 -- the SDK also judges its own variables
        reason = type(error).__name__
    else:
        _LOGGER.info("Request records, without conversations, are sent to LangSmith (EU)")
        return exporter
    _LOGGER.error("Nothing is sent to LangSmith: %s", reason)
    return None


def _generation_policy(inference: InferenceConfig) -> GenerationPolicy:
    return GenerationPolicy(
        inference.system_prompt, inference.max_output_tokens, inference.max_history_characters
    )
