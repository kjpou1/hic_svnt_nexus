"""Application runtime: owns components and their lifecycle."""

import asyncio
import contextlib
import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from types import TracebackType
from typing import Protocol, Self
from uuid import uuid4

import httpx

from hic_svnt_nexus.core.config import (
    ConfigurationError,
    InferenceConfig,
    InferenceProfile,
    ReferenceVoiceConfig,
    Settings,
    TextToSpeechConfig,
    find_secrets,
    is_loopback,
    resolve_api_key,
)
from hic_svnt_nexus.core.events import EventBus
from hic_svnt_nexus.core.prompts import (
    AFTER_TOOLS,
    CHAT,
    ROUTING,
    ROUTING_WITH_TOOLS,
    TODAY,
    VOICE,
    VOICE_AFTER_TOOLS,
    VOICE_LANGUAGES,
    adapt_to_tools,
    can_search_web,
    describe_voice_with_tools,
)
from hic_svnt_nexus.core.speech import (
    check_voice,
    create_speech_services,
    create_synthesizer,
    create_tuning,
    create_voice_policies,
    prepare_voices,
)
from hic_svnt_nexus.core.supervisor import TaskSupervisor
from hic_svnt_nexus.core.workspace import OwnedWorkspace
from hic_svnt_nexus.devices.manager import DeviceManager
from hic_svnt_nexus.harness.context import RunContext
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.inference import InferenceProvider
from hic_svnt_nexus.harness.llm_router import LLMRouter
from hic_svnt_nexus.harness.loop import LoopLimits, ToolAccess
from hic_svnt_nexus.harness.policies import LanguagePolicy
from hic_svnt_nexus.harness.records import RequestRecord, RunRecord
from hic_svnt_nexus.harness.router import (
    CompositeRouter,
    PhraseRouter,
    RouteDecision,
    Router,
    RouteStep,
)
from hic_svnt_nexus.harness.routing_prompt import RoutingPolicy
from hic_svnt_nexus.harness.skill import DescribedSkill, LanguageDecidingSkill
from hic_svnt_nexus.harness.tools.contract import Tool
from hic_svnt_nexus.inference.client import create_inference_client
from hic_svnt_nexus.inference.llm.ollama import OllamaProvider
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.observability.activity import ActivityLog
from hic_svnt_nexus.observability.costs import Costs
from hic_svnt_nexus.observability.devices import DeviceHistory
from hic_svnt_nexus.observability.diagnostics import FOLDER, DiagnosticsPolicy, DiagnosticStore
from hic_svnt_nexus.observability.jsonl import BoundedFile, JsonlWriter, LineSink
from hic_svnt_nexus.observability.log import log_record, log_voice_turn
from hic_svnt_nexus.observability.secrets import SecretFilter
from hic_svnt_nexus.skills.datetime.calculation import DateCalculationSkill, TimeDifferenceSkill
from hic_svnt_nexus.skills.datetime.clock import LocalClock
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.registry import SkillRegistry
from hic_svnt_nexus.skills.translation.skill import TranslationSkill
from hic_svnt_nexus.voice.models import VoiceTurnRecord
from hic_svnt_nexus.voice.pipeline import VoicePipeline
from hic_svnt_nexus.voice.policies import VoicePolicy
from hic_svnt_nexus.voice.speech import SpeechError, SpeechToText, TextToSpeech
from hic_svnt_nexus.voice.trace import VoiceTrace

_LOGGER = logging.getLogger(__name__)
# Longer than for a file: the last record may need a new connection.
_EXPORT_STOP_TIMEOUT = 5.0
_VOICE_GENERATION = GenerationPolicy(
    VOICE,
    max_output_tokens=80,
    language_instructions=VOICE_LANGUAGES,
    prompt_name="conversation.voice",
)
# Everything has to fit into the 25 s of a voice turn, with routing and speech.
_VOICE_LIMITS = LoopLimits(calls=2, seconds=12.0, busy_seconds=5.0)
# The name and arguments of a call count as output too.
_VOICE_TOOL_TOKENS = 120


class InferenceActivationError(RuntimeError):
    """Inference is enabled but cannot be provided."""


class AgentTools(Protocol):
    """Where the tools come from that a person has permitted for agents."""

    def has_tools(self, *, by_voice: bool = False) -> bool:
        """Whether any is permitted, or also approved for the voice. Contacts nobody."""
        ...

    async def offer(self, *, by_voice: bool = False) -> Sequence[Tool]:
        """Return those that can be called now. May ask their servers what they are."""
        ...


class _ToolAwareRouter:
    """Routes like ``usual``, and like ``with_tools`` while tools are permitted."""

    def __init__(self, usual: Router, with_tools: Router, has_tools: Callable[[], bool]) -> None:
        self._usual, self._with_tools, self._has_tools = usual, with_tools, has_tools

    async def route(self, context: RunContext) -> RouteDecision:
        router = self._with_tools if self._has_tools() else self._usual
        return await router.route(context)


class NexusRuntime:
    """Coordinates startup and shutdown of all long-lived components."""

    def __init__(
        self,
        settings: Settings,
        env_file: Path | None = None,
        workspace: OwnedWorkspace | None = None,
    ) -> None:
        """``workspace`` belongs to the caller. Only one runtime at a time can use it.

        Without one, the runtime reads, writes and deletes no stored data, wherever it was
        started, and refuses settings that need storage. See ADR 0017.
        """
        _check_storage(settings, workspace)
        # Every entry point needs a runtime, so none can bypass these checks. They come
        # before anything is created, and before any credential is read.
        self._inference_client: httpx.AsyncClient | None = None
        provider: OllamaProvider | None = None
        # One adapter for the whole process, so that all users share its single place.
        self.speech_to_text: SpeechToText | None = None
        self.text_to_speech: TextToSpeech | None = None
        self._voices_changed = asyncio.Event()
        assistant = settings.assistant
        # Shared by both engines, and shown on the Settings page.
        self.skills = SkillRegistry(
            [
                DateTimeSkill(assistant.timezone),
                DateCalculationSkill(assistant.timezone),
                TimeDifferenceSkill(assistant.timezone),
                TranslationSkill(),
            ]
        )
        check_skills(settings, self.skills)
        profile = _check_inference(settings) if settings.inference.enabled else None
        _check_routing(settings)
        voices = check_voice(settings)
        # Settings that may change later. Replaced as a whole; see ``VoiceTuning``.
        self.tuning = create_tuning(settings)
        self._language_policies = _create_language_policies(settings)
        self._voice_policies = create_voice_policies(settings)
        if profile is not None or settings.voice.stt or settings.voice.tts:
            # Shared by all exchanges, so it is closed only when the runtime stops.
            self._inference_client = create_inference_client()
            if profile is not None:
                provider = _create_provider(self._inference_client, profile)
            self.speech_to_text, self.text_to_speech = create_speech_services(
                self._inference_client, settings, voices
            )
        self.settings = settings
        self.workspace = workspace
        # Identifies this start in the diagnostics, and in the workspace while it is owned.
        self.start_id = workspace.start_id if workspace else uuid4().hex
        self.events = EventBus()
        self._supervisor = TaskSupervisor()
        self.conversations = InMemoryConversationStore(
            max_conversations=assistant.max_conversations, max_turns=assistant.max_turns
        )
        # In this order. A new way of routing is added here, and nowhere in the harness.
        routes = [RouteStep("phrases", PhraseRouter(PHRASES))]
        # For the chat and for the voice, which may have no tools while the chat has some.
        chat_routes, voice_routes = routes.copy(), routes.copy()
        # Only ``nexus serve`` sets it, so that no script and no evaluation calls a tool.
        self.agent_tools: AgentTools | None = None
        if settings.routing.llm.enabled:
            assert provider is not None  # Checked above.
            # The provider of the conversation, so that both share its limit.
            router = _create_llm_router(settings, provider, self.skills, ROUTING)
            with_tools = _create_llm_router(settings, provider, self.skills, ROUTING_WITH_TOOLS)
            routes.append(RouteStep("llm", router))
            for tool_routes, by_voice in ((chat_routes, False), (voice_routes, True)):
                has_tools = partial(self._has_agent_tools, by_voice=by_voice)
                tool_routes.append(
                    RouteStep("llm", _ToolAwareRouter(router, with_tools, has_tools))
                )
        names = [skill.name for skill in self.skills] + [step.name for step in routes]
        described = [skill for skill in self.skills if isinstance(skill, DescribedSkill)]
        names += [argument.name for skill in described for argument in skill.arguments]
        records = settings.observability.jsonl
        file = workspace.locate(records.path.name) if workspace and records.enabled else None
        self._record_writers = _create_record_writers(settings, names, env_file)
        # The one of them that stays on this computer.
        self._file_writer: JsonlWriter | None = None
        if workspace and file:
            sink = BoundedFile(file, records.max_bytes, records.max_files)
            writer = JsonlWriter(
                sink,
                _list_names(settings, names),
                costs=_list_costs(settings),
                hold=workspace.hold,
            )
            self._record_writers.insert(0, writer)
            self._file_writer = writer
        self.activity = ActivityLog(file, records.max_files)
        # Knows the keys of this Nexus. For whatever writes content to a file.
        self.secrets = SecretFilter(find_secrets(settings, env_file))
        self.diagnostics = DiagnosticStore(
            create_diagnostics_policy(settings),
            _describe_start(settings, self.start_id),
            folder=workspace.locate(FOLDER) if workspace else None,
            secrets=self.secrets,
            hold=workspace.hold if workspace else contextlib.nullcontext,
        )
        clock = LocalClock(assistant.timezone)
        # An engine has no state of its own, so all others share these parts.
        create_engine = partial(
            AgentEngine,
            skills=self.skills,
            conversations=self.conversations,
            step_timeout=assistant.step_timeout,
            max_text_length=assistant.max_message_length,
            provider=provider,
            observer=self._observe,
            inspection=self.diagnostics.begin_run,
            language_policies=lambda skill: self._language_policies.get(skill, LanguagePolicy()),
        )
        self.text_engine = create_engine(
            CompositeRouter(chat_routes),
            generation=_generation_policy(settings.inference),
            tool_access=ToolAccess(
                self._offer_agent_tools,
                partial(_tool_policy, _generation_policy(settings.inference), clock),
                AFTER_TOOLS,
                today=lambda: clock.read().date(),
            ),
        )
        self.device_history = DeviceHistory(device.id for device in settings.devices)
        # Off until somebody starts it.
        self.voice_trace = VoiceTrace()
        self._voice: VoicePipeline | None = None
        if settings.voice.enabled:
            # Checked above.
            assert self.tuning.create_detector and self.speech_to_text and self.text_to_speech
            self._voice = VoicePipeline(
                [device.id for device in settings.devices],
                lambda: self.tuning,
                self.speech_to_text,
                self.text_to_speech,
                create_engine(
                    CompositeRouter(voice_routes),
                    generation=_voice_policy(settings.inference),
                    tool_access=self._create_voice_access(clock),
                ),
                self.conversations.create,
                self._observe_voice_turn,
                # The only places that get what was said.
                (self.voice_trace, self.diagnostics),
                lambda skill: self._voice_policies.get(skill, VoicePolicy()),
            )
        self.devices = DeviceManager(
            settings.devices,
            self.events,
            self._supervisor,
            self._voice.accept if self._voice else None,
        )
        self._started_at: datetime | None = None
        # The workspace, from the start until nothing of this runtime needs it any more.
        self._held = contextlib.ExitStack()

    def _has_agent_tools(self, *, by_voice: bool) -> bool:
        return self.agent_tools is not None and self.agent_tools.has_tools(by_voice=by_voice)

    async def _offer_agent_tools(self) -> Sequence[Tool]:
        return () if self.agent_tools is None else await self.agent_tools.offer()

    async def _offer_voice_tools(self) -> Sequence[Tool]:
        """Those that a person has approved for the voice, and of them only web search."""
        if self.agent_tools is None:
            return ()
        tools = await self.agent_tools.offer(by_voice=True)
        return [tool for tool in tools if can_search_web([tool.definition])]

    def _create_voice_access(self, clock: LocalClock) -> ToolAccess:
        usual = replace(
            _voice_policy(self.settings.inference), max_output_tokens=_VOICE_TOOL_TOKENS
        )
        return ToolAccess(
            self._offer_voice_tools,
            partial(_tool_policy, usual, clock, spoken=True),
            VOICE_AFTER_TOOLS,
            _VOICE_LIMITS,
            today=lambda: clock.read().date(),
        )

    @property
    def started_at(self) -> datetime | None:
        """When the runtime started, or ``None`` while it is stopped."""
        return self._started_at

    def create_synthesizer(
        self, settings: Settings, voice: TextToSpeechConfig | ReferenceVoiceConfig
    ) -> TextToSpeech | None:
        """See ``core/speech.py``. ``None`` if this runtime has started without services."""
        client = self._inference_client
        return None if client is None else create_synthesizer(client, settings, voice)

    def prepare_answers(self, settings: Settings) -> Callable[[], None]:
        """Return what replaces the voices and the policies of the skills, all at once.

        They apply from the next answer on. See ``core/speech.py``.
        """
        use = prepare_voices(self.text_to_speech, settings)
        languages, voices = _create_language_policies(settings), create_voice_policies(settings)

        def replace() -> None:
            use()
            self._language_policies, self._voice_policies = languages, voices
            self._voices_changed.set()

        return replace

    async def __aenter__(self) -> Self:
        """Start all components, or none: a failed start is cleaned up before it is raised."""
        # Outside the cleanup, which would otherwise stop a runtime that is already in use.
        self._check_can_start()
        try:
            await self.start()
        except BaseException:
            # Python does not call ``__aexit__`` in this case.
            try:
                await self.stop()
            except Exception:
                # The error of the start says more, so it is the one that is raised.
                _LOGGER.exception("The cleanup after a failed start failed")
            raise
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.stop()

    def _check_can_start(self) -> None:
        if self._started_at is not None:
            raise RuntimeError("runtime already started")
        if self._inference_client is not None and self._inference_client.is_closed:
            raise RuntimeError("a runtime with inference or speech cannot be started again")

    async def start(self) -> None:
        """Start all components; does not wait for devices to connect.

        Prefer ``async with``, which also cleans up. After ``start``, whether or not it
        failed, the caller has to call ``stop``.
        """
        self._check_can_start()
        if self.workspace is not None:
            self._held.enter_context(self.workspace.use_for_runtime())
        self._started_at = datetime.now(UTC)
        for writer in self._record_writers:
            writer.start()
        self.diagnostics.start()
        self._supervisor.start("event-log", self._log_events)
        self._supervisor.start("device-history", self._keep_events)
        if self.text_to_speech is not None:
            self._supervisor.start("speech-capabilities", self._prepare_synthesis)
        if self._voice is not None:
            for device in self.settings.devices:
                self._supervisor.start(f"voice:{device.id}", partial(self._voice.run, device.id))
            _LOGGER.info("Voice is enabled: speech after a wake word is sent to the services")
            _LOGGER.info("Voice settings: %s", self.tuning.describe())
        self.devices.start()
        if self.workspace is not None:
            _LOGGER.info("Workspace: %s", self.workspace.workspace.path)
        _LOGGER.info("Runtime started with %d device(s)", len(self.settings.devices))

    async def stop(self) -> None:
        """Cancel all tasks and wait for connections to close.

        Call it after runs and experiments have ended, because they need the client.
        """
        self.voice_trace.stop()
        stopped = False
        turns_ended = self._voice is None
        try:
            # While the devices are connected, so that a reply can still be ended.
            if self._voice is not None:
                turns_ended = await self._voice.stop()
        finally:
            try:
                stopped = await self._supervisor.stop()
            finally:
                try:
                    if self._inference_client is not None:
                        await self._inference_client.aclose()
                    if self._voice is not None and not turns_ended:
                        turns_ended = await self._voice.stop()
                finally:
                    # Last, so that the turns that were just ended are stored too.
                    try:
                        await asyncio.gather(
                            self.diagnostics.stop(), *(w.stop() for w in self._record_writers)
                        )
                    finally:
                        # A thread that is not ready yet holds the workspace by itself.
                        self._held.close()
        self._started_at = None
        if stopped and turns_ended:
            _LOGGER.info("Runtime stopped")
        else:
            # It does not end itself by force, because that would hide the defect.
            _LOGGER.error("The shutdown of the runtime is incomplete")

    def _observe(self, record: RequestRecord) -> None:
        try:
            for writer in self._record_writers:
                writer(record)
        finally:
            log_record(record)

    def observe_experiment(self, record: RunRecord) -> None:
        """Store what was tried in the Lab. It stays on this computer, unlike requests."""
        try:
            if self._file_writer is not None:
                self._file_writer(record)
        except Exception:
            # Observing an experiment must not change its result.
            _LOGGER.exception("Observing an experiment failed")
        finally:
            log_record(record)

    def _observe_voice_turn(self, record: VoiceTurnRecord) -> None:
        try:
            self.device_history.add_turn(record)
        finally:
            log_voice_turn(record)

    async def _prepare_synthesis(self) -> None:
        """Say early if a volume cannot work: at the start, and whenever the voices change."""
        while True:
            self._voices_changed.clear()
            await self._check_synthesis()
            await self._voices_changed.wait()

    async def _check_synthesis(self) -> None:
        assert self.text_to_speech is not None
        try:
            await self.text_to_speech.prepare()
        except SpeechError as err:
            if err.code == "gain_unsupported":
                _LOGGER.error(
                    "The speech synthesis service does not support a configured volume_db. "
                    "Answers with that voice will fail. Update the service and restart both, "
                    "or set volume_db to 0"
                )
            else:
                _LOGGER.warning(
                    "The capabilities of speech synthesis are unknown (%s). Nexus asks again "
                    "before it uses a volume",
                    err.code,
                )

    async def _keep_events(self) -> None:
        with self.events.subscribe() as queue:
            while True:
                event = await queue.get()
                self.device_history.add(event)
                self.diagnostics.add_event(event)

    async def _log_events(self) -> None:
        with self.events.subscribe() as queue:
            while True:
                _LOGGER.info("%s", await queue.get())


def _check_storage(settings: Settings, workspace: OwnedWorkspace | None) -> None:
    """Storage without an owner is refused here, so that no entry point can forget it."""
    policy = create_diagnostics_policy(settings)
    if workspace is None and (
        settings.observability.jsonl.enabled or policy.enabled or policy.inference
    ):
        raise ConfigurationError(
            "records and diagnostics need a workspace that this runtime owns; "
            "see claim_workspace and temporary_workspace"
        )


def create_diagnostics_policy(settings: Settings) -> DiagnosticsPolicy:
    config = settings.voice.diagnostics
    return DiagnosticsPolicy(
        config.enabled,
        timedelta(hours=config.retention_hours),
        config.max_megabytes * 1024 * 1024,
        settings.observability.inference_diagnostics.enabled,
    )


def _describe_start(settings: Settings, start_id: str) -> dict[str, object]:
    """What applies to every voice turn until Nexus is restarted. No keys and no paths."""
    voice, inference = settings.voice, settings.inference
    profile = inference.profiles.get(inference.active_profile or "") if inference.enabled else None
    return {
        "start_id": start_id,
        "version": settings.app_version,
        "detector": voice.vad.detector if voice.vad else None,
        "stt_timeout": voice.stt.timeout if voice.stt else None,
        "tts_timeout": voice.tts.timeout if voice.tts else None,
        "tts_seed": voice.tts.seed if voice.tts else None,
        "model": profile.model if profile else None,
    }


def check_activation(settings: Settings) -> None:
    """Check whether a runtime could be created with ``settings``, without creating one.

    Raises ``InferenceActivationError`` or ``VoiceActivationError``. It reads the files of
    the voice, so call it in a thread.
    """
    if settings.inference.enabled:
        _check_profile(_check_inference(settings))
    _check_routing(settings)
    check_voice(settings)


def check_skills(settings: Settings, skills: SkillRegistry) -> None:
    """Raise ``ConfigurationError``, without the name, if a policy fits no skill."""
    for name, policy in settings.skills.items():
        skill = skills.get(name)
        if skill is None:
            raise ConfigurationError("[skills] has a section for a skill that does not exist")
        if isinstance(skill, LanguageDecidingSkill) and policy.language_mode != "automatic":
            raise ConfigurationError(
                "the request decides the language of this skill's answers; "
                "its language_mode must be automatic"
            )


def _create_language_policies(settings: Settings) -> dict[str, LanguagePolicy]:
    return {
        name: LanguagePolicy(
            skill.language_mode, skill.languages, "language_mode" in skill.model_fields_set
        )
        for name, skill in settings.skills.items()
    }


def _check_profile(profile: InferenceProfile) -> None:
    try:
        OllamaProvider.check(profile)
    except ValueError as err:
        raise InferenceActivationError(str(err)) from err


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


def _check_routing(settings: Settings) -> None:
    llm = settings.routing.llm
    if not llm.enabled:
        return
    if not settings.inference.enabled:
        raise InferenceActivationError(
            "routing.llm needs a model; set inference.enabled to true, "
            "or routing.llm.enabled to false"
        )
    if llm.timeout >= settings.assistant.step_timeout:
        # Otherwise, a slow model would end the run before the router can say so.
        raise InferenceActivationError(
            "routing.llm.timeout must be shorter than assistant.step_timeout"
        )


def _create_llm_router(
    settings: Settings, provider: InferenceProvider, skills: SkillRegistry, policy: RoutingPolicy
) -> LLMRouter:
    return LLMRouter(
        provider,
        [skill for skill in skills if isinstance(skill, DescribedSkill)],
        replace(policy, timeout=settings.routing.llm.timeout),
    )


def _create_provider(client: httpx.AsyncClient, profile: InferenceProfile) -> OllamaProvider:
    try:
        return OllamaProvider(client, profile)
    except ValueError as err:
        # The adapter's messages are fixed texts.
        raise InferenceActivationError(str(err)) from err


def _list_names(settings: Settings, parts: list[str]) -> set[str]:
    """Return the names that records may contain. Others could be private."""
    profile = settings.inference.profiles.get(settings.inference.active_profile or "")
    if profile is None:
        return set(parts)
    return {*parts, profile.provider, profile.model or profile.provider}


def _list_costs(settings: Settings) -> Costs:
    """Return what calls cost, by the names that ``_list_names`` allows."""
    profile = settings.inference.profiles.get(settings.inference.active_profile or "")
    if profile is None or profile.cost is None:
        return {}
    return {(profile.provider, profile.model or profile.provider): profile.cost}


def _create_record_writers(
    settings: Settings, parts: list[str], env_file: Path | None
) -> list[JsonlWriter]:
    writers: list[JsonlWriter] = []
    if settings.observability.langsmith.enabled:
        exporter = _create_exporter(settings, env_file)
        if exporter is not None:
            writers.append(
                JsonlWriter(
                    exporter,
                    _list_names(settings, parts),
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
    prompt = inference.system_prompt
    return GenerationPolicy(
        prompt,
        inference.max_output_tokens,
        inference.max_history_characters,
        prompt_name="conversation.chat" if prompt == CHAT else "conversation.custom",
    )


def _tool_policy(
    usual: GenerationPolicy, clock: LocalClock, tools: Sequence[Tool], *, spoken: bool = False
) -> GenerationPolicy:
    """Return how to answer in a run with these tools, instead of ``usual``."""
    definitions = [tool.definition for tool in tools]
    # Only for a search: with the date, the model also calculates others, and often wrongly
    # (EXP-020).
    needs_date = can_search_web(definitions)
    return replace(
        usual,
        system_prompt=(
            describe_voice_with_tools(definitions)
            if spoken
            else adapt_to_tools(usual.system_prompt, definitions)
        ),
        prompt_name=f"{usual.prompt_name}.tools",
        # The results need the room, and a small model has a window of about 4096 tokens.
        max_history_characters=min(usual.max_history_characters, 2000),
        fact=TODAY.format(date=f"{clock.read():%A, %d %B %Y}") if needs_date else "",
        fact_wording=TODAY if needs_date else "",
        # The defaults of the model make it change what a tool has answered (EXP-023).
        temperature=0.2,
        presence_penalty=0,
    )


def _voice_policy(inference: InferenceConfig) -> GenerationPolicy:
    return replace(_VOICE_GENERATION, max_history_characters=inference.max_history_characters)
