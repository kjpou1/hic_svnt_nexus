"""Reading, saving and reloading the configuration while Nexus runs.

The file stays the only place where settings are kept. Only a few settings of voice can
be activated without a restart: by replacing ``NexusRuntime.tuning``, the voices of speech
synthesis, and the policy of the voice diagnostics.
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import stat
import tempfile
import tomllib
from collections.abc import Callable, Coroutine, Generator, Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import tomlkit
from pydantic import BaseModel
from tomlkit.exceptions import TOMLKitError

from hic_svnt_nexus.core.config import (
    ConfigurationError,
    InferenceDiagnosticsConfig,
    ListeningConfig,
    LlmRoutingConfig,
    ReferenceVoiceConfig,
    Settings,
    SettingsSource,
    SkillConfig,
    SpeechToTextConfig,
    TextToSpeechConfig,
    VoiceConfig,
    VoiceDiagnosticsConfig,
    WebRtcConfig,
    is_key_available,
    load_settings,
    read_variables,
)
from hic_svnt_nexus.core.runtime import (
    InferenceActivationError,
    NexusRuntime,
    check_activation,
    check_skills,
    create_diagnostics_policy,
)
from hic_svnt_nexus.core.speech import VOICES, VoiceActivationError, create_tuning, find_voices
from hic_svnt_nexus.harness.skill import LanguageDecidingSkill
from hic_svnt_nexus.voice.speech import Speech, SpeechError, TextToSpeech, collect_speech
from hic_svnt_nexus.voice.texts import PREVIEWS
from hic_svnt_nexus.voice.tuning import VoiceTuning

_LOGGER = logging.getLogger(__name__)

CUSTOM = "custom"
_REFERENCE_VOICE = "voice.tts.reference_voice"
_LANGUAGE_VOICES = "voice.tts.language_voices."
_LANGUAGE_SETTING = re.compile(
    r"voice\.tts\.language_voices\.[a-z]{2,3}\.(reference_voice|volume_db)"
)
_SKILL_SETTING = re.compile(r"skills\.[a-z][a-z0-9_]*\.([a-z_]+)")

type Group = Literal[
    "general",
    "devices",
    "voice",
    "skills",
    "diagnostics",
    "speech",
    "inference",
    "observability",
    "advanced",
]
_GROUPS: dict[str, Group] = {
    "app_name": "general",
    "app_version": "general",
    "assistant": "general",
    "devices": "devices",
    "voice": "voice",
    "skills": "skills",
    "voice.diagnostics": "diagnostics",
    "observability.inference_diagnostics": "diagnostics",
    "voice.stt": "speech",
    "voice.tts": "speech",
    "inference": "inference",
    "routing": "inference",
    "observability": "observability",
    "backend": "advanced",
}

# Used only through ``VoiceTuning``, ``prepare_answers`` or ``DiagnosticsPolicy``. They own
# nothing and do not decide where data is sent. The voices themselves and the policies of
# the skills can be reloaded too.
RELOADABLE: dict[str, tuple[type[BaseModel], str]] = {
    "voice.languages": (VoiceConfig, "languages"),
    "voice.min_language_probability": (VoiceConfig, "min_language_probability"),
    "voice.listening.end_silence": (ListeningConfig, "end_silence"),
    "voice.listening.lead_in": (ListeningConfig, "lead_in"),
    "voice.listening.lead_in_pause": (ListeningConfig, "lead_in_pause"),
    "voice.vad.webrtc.mode": (WebRtcConfig, "mode"),
    "voice.tts.volume_db": (TextToSpeechConfig, "volume_db"),
    "voice.diagnostics.enabled": (VoiceDiagnosticsConfig, "enabled"),
    "voice.diagnostics.retention_hours": (VoiceDiagnosticsConfig, "retention_hours"),
    "voice.diagnostics.max_megabytes": (VoiceDiagnosticsConfig, "max_megabytes"),
    "observability.inference_diagnostics.enabled": (InferenceDiagnosticsConfig, "enabled"),
}
EDITABLE: dict[str, tuple[type[BaseModel], str]] = RELOADABLE | {
    "voice.stt.base_url": (SpeechToTextConfig, "base_url"),
    "voice.stt.timeout": (SpeechToTextConfig, "timeout"),
    "voice.tts.base_url": (TextToSpeechConfig, "base_url"),
    "voice.tts.timeout": (TextToSpeechConfig, "timeout"),
    "voice.tts.seed": (TextToSpeechConfig, "seed"),
    "routing.llm.enabled": (LlmRoutingConfig, "enabled"),
    "routing.llm.timeout": (LlmRoutingConfig, "timeout"),
}
# These are left out while they are not configured, so all others below them are too.
_OPTIONAL_SECTIONS = {"voice.vad", "voice.stt", "voice.tts"}
_LANGUAGE_SECTION = re.compile(r"voice\.tts\.language_voices\.[a-z]{2,3}")
# Those that Nexus can answer in.
LANGUAGES: tuple[str, ...] = tuple(PREVIEWS)
# What they contain is described, because a path may say something about its owner.
_PATHS = {"backend.frontend_dir", "observability.jsonl.path"}

type Json = str | int | float | bool | list[str] | None


class SettingsConflictError(Exception):
    """The file is no longer the one that the client has seen."""


class SettingsRefusedError(Exception):
    """The change is not allowed or not valid. Nothing was saved.

    ``problems`` are settings with a reason; without a setting, it is about all of them.
    """

    def __init__(self, *problems: tuple[str, str]) -> None:
        super().__init__(
            "; ".join(f"{name}: {reason}" if name else reason for name, reason in problems)
        )
        self.problems = problems


@dataclass(frozen=True, slots=True)
class Override:
    """What wins over the file. Its content is not included."""

    source: str
    name: str


@dataclass(frozen=True, slots=True)
class Setting:
    """One setting as an administrator may see it."""

    path: str
    group: Group
    # When a saved change applies.
    applies: Literal["reload", "restart"]
    editable: bool
    # In the file, or the default without it. None if unknown, or if it is not configured.
    saved: Json
    # Used by the running Nexus.
    active: Json
    # The saved one, or what overrides it, would change the active one.
    differs: bool
    override: Override | None
    # Only for editable settings: the default and the limits of the model.
    default: Json = None
    required: bool = False
    limits: Mapping[str, object] | None = None


@dataclass(frozen=True, slots=True)
class SkillDescription:
    name: str
    description: str


@dataclass(frozen=True, slots=True)
class SettingsState:
    # Identifies the content of the file. None if it cannot be read.
    file: str | None
    revision: int
    # Why Nexus could not use the file. The active settings are not affected.
    problem: str | None
    settings: tuple[Setting, ...]
    # The file turns voice off, but only a restart does so.
    voice_still_active: bool
    # All that are registered. Each has its settings, also without a section in the file.
    skills: tuple[SkillDescription, ...]


@dataclass(frozen=True, slots=True)
class ChangeResult:
    saved: bool
    activated: bool
    # Why the settings were not activated, although they were saved.
    problem: str | None = None


class SettingsAdministration:
    """Shows, saves and reloads the settings of ``runtime``, one change at a time."""

    def __init__(self, source: SettingsSource, runtime: NexusRuntime) -> None:
        self._source = source
        self._runtime = runtime
        self._lock = asyncio.Lock()
        self._previewing = False
        # Those of the start, with the reloaded ones.
        self._active = runtime.settings

    async def state(self) -> SettingsState:
        """Compare the file with the running Nexus. Changes nothing."""
        active, revision = self._active, self._runtime.tuning.revision
        return await asyncio.to_thread(self._describe, active, revision)

    async def reload(self, file: str) -> ChangeResult:
        """Activate what is saved, as far as that is possible without a restart.

        Raises ``SettingsConflictError`` or ``SettingsRefusedError``, and then nothing
        has changed.
        """
        return await self._alone(self._reload(file))

    async def change(self, file: str, changes: Mapping[str, Json], reload: bool) -> ChangeResult:
        """Save ``changes``, where ``None`` removes a setting, and reload if wanted.

        Raises the same errors, and then nothing was saved. A problem with the reload is
        part of the result instead.
        """
        return await self._alone(self._change(file, changes, reload))

    async def preview(
        self,
        language: str | None,
        volume_db: float,
        name: str | None = None,
        *,
        use_default: bool = False,
    ) -> Speech:
        """Speak with a voice at a volume that may not be saved. Saves and activates nothing.

        It is the voice called ``name``, or else that of ``language`` in the file. The default
        voice speaks without a ``language``, for one that has no voice, and if ``use_default``.
        Raises ``SettingsRefusedError`` or ``SpeechError``.
        """

        def prepare() -> tuple[TextToSpeech, str]:
            settings = self._load()
            tts = settings.voice.tts
            if tts is None:
                raise SettingsRefusedError(("", "speech synthesis is not configured"))
            config: TextToSpeechConfig | ReferenceVoiceConfig = tts
            if language is not None and not use_default:
                config = tts.language_voices.get(language, tts)
            update: dict[str, object] = {"volume_db": volume_db}
            if name is not None:
                recording = find_voices().get(name)
                if recording is None:
                    raise SettingsRefusedError(("", "unknown voice"))
                update["reference_audio"] = recording
                update["reference_text"] = recording.with_suffix(".txt")
            speaks = language or next(
                (code for code in settings.voice.languages if code not in tts.language_voices),
                settings.voice.languages[0],
            )
            if speaks not in PREVIEWS:
                raise SettingsRefusedError(("", "there is no sentence in this language"))
            synthesizer = self._runtime.create_synthesizer(
                settings, config.model_copy(update=update)
            )
            if synthesizer is None:
                raise SettingsRefusedError(("", "speech synthesis needs a restart first"))
            return synthesizer, speaks

        try:
            synthesizer, speaks = await asyncio.to_thread(prepare)
        except (ConfigurationError, InferenceActivationError, VoiceActivationError) as err:
            raise SettingsRefusedError(("", str(err))) from err
        # It does not take the place of real answers, which wait in the service instead. More
        # than one would make them wait for long.
        if self._previewing:
            raise SpeechError("busy")
        self._previewing = True
        try:
            return await collect_speech(synthesizer, PREVIEWS[speaks], speaks)
        finally:
            self._previewing = False

    async def _alone[T](self, work: Coroutine[Any, Any, T]) -> T:
        async def locked() -> T:
            async with self._lock:
                return await work

        # A lost request must not release the lock while a thread still writes.
        return await asyncio.shield(asyncio.create_task(locked()))

    async def _change(self, file: str, changes: Mapping[str, Json], reload: bool) -> ChangeResult:
        names = ", ".join(sorted(n for n in changes if _find_model(n) or _is_voice(n)))
        try:
            saved = await asyncio.to_thread(self._save, file, changes)
        except SettingsConflictError:
            _LOGGER.warning("Settings were not saved (%s): the file has changed", names)
            raise
        except SettingsRefusedError as err:
            # The reasons contain no values, and no names that are unknown.
            _LOGGER.warning("Settings were not saved (%s): %s", names, err)
            raise
        _LOGGER.info("Settings were saved to file %s: %s", saved[:12], names)
        if not reload:
            return ChangeResult(saved=True, activated=False)
        try:
            return ChangeResult(True, (await self._reload(saved)).activated)
        except SettingsConflictError:
            return ChangeResult(True, False, "The file was changed again meanwhile.")
        except SettingsRefusedError as err:
            return ChangeResult(True, False, str(err))

    async def _reload(self, file: str) -> ChangeResult:
        active, previous = self._active, self._runtime.tuning

        def prepare() -> tuple[Settings, VoiceTuning, Callable[[], None] | None]:
            if _identify(_read(self._source.config_file)) != file:
                raise SettingsConflictError
            pending = self._load()
            if _identify(_read(self._source.config_file)) != file:
                raise SettingsConflictError  # It may have been read half changed.
            merged = _with_reloadable(active, pending)
            tuning = create_tuning(merged, previous.revision + 1)
            # Read here, so that a recording that cannot be used changes nothing.
            use_answers = None
            if (merged.voice.tts, merged.skills) != (active.voice.tts, active.skills) or (
                merged.voice.languages != active.voice.languages
            ):
                use_answers = self._runtime.prepare_answers(merged)
            # A revision says how voice listens, which neither voices nor diagnostics change.
            same = tuning.values == previous.values
            return merged, previous if same else tuning, use_answers

        try:
            merged, tuning, use_answers = await asyncio.to_thread(prepare)
        except SettingsConflictError:
            _LOGGER.warning("Settings were not reloaded: the file has changed meanwhile")
            raise
        except (ConfigurationError, InferenceActivationError, VoiceActivationError) as err:
            # Their messages contain no configured values.
            _LOGGER.error("Settings were not reloaded, and the active ones stay: %s", err)
            raise SettingsRefusedError(("", str(err))) from err
        if merged == active:
            return ChangeResult(saved=False, activated=False)
        # From here on, nothing waits: all new turns see the new values, and no turn a mixture.
        self._active = merged
        self._runtime.tuning = tuning
        if use_answers is not None:
            use_answers()
            _LOGGER.info("The voices, their volumes and the policies of the skills were replaced")
        diagnostics = create_diagnostics_policy(merged)
        self._runtime.diagnostics.configure(diagnostics)
        changed = [name for name, value in tuning.values.items() if previous.values[name] != value]
        _LOGGER.info(
            "Settings were reloaded from file %s: %s; changed: %s",
            file[:12],
            tuning.describe(),
            ", ".join(f"{name} (was {previous.values[name]})" for name in changed),
        )
        # Permitting that content is stored is worth a line of its own.
        voice_changed = merged.voice.diagnostics != active.voice.diagnostics
        if voice_changed:
            _LOGGER.info(
                "Voice diagnostics are %s: %s",
                "on, and store what is said" if diagnostics.enabled else "off",
                merged.voice.diagnostics,
            )
        inference_changed = (
            merged.observability.inference_diagnostics != active.observability.inference_diagnostics
        )
        if inference_changed:
            _LOGGER.info(
                "Inference diagnostics are %s",
                "on, and store what models are sent and answer" if diagnostics.inference else "off",
            )
        changed_any = voice_changed or inference_changed
        if changed_any and not await self._runtime.diagnostics.settle():
            _LOGGER.warning("The disk does not answer, and may still finish one record")
        return ChangeResult(saved=False, activated=True)

    def _load(self, copy: Path | None = None) -> Settings:
        """Load and check the settings as the next start would."""
        try:
            settings = self._source.load(copy)
        except FileNotFoundError:
            pass  # Raised below, without the path.
        else:
            self._check(settings)
            return settings
        raise ConfigurationError("the configuration file is missing")

    def _check(self, settings: Settings) -> None:
        check_skills(settings, self._runtime.skills)
        check_activation(settings)

    # Showing

    def _describe(self, active: Settings, revision: int) -> SettingsState:
        problem: str | None = None
        file: str | None = None
        pending: Settings | None = None
        saved: Settings | None = None
        try:
            file = _identify(_read(self._source.config_file))
            pending = self._source.load()
        except FileNotFoundError:
            problem = "the configuration file is missing"
        except ConfigurationError as err:
            problem = str(err)
        if pending is not None:
            try:
                self._check(pending)
            except (ConfigurationError, InferenceActivationError, VoiceActivationError) as err:
                problem = str(err)
            # Without the variables, the file alone may be incomplete.
            with suppress(ConfigurationError, FileNotFoundError):
                saved = load_settings(self._source.config_file, environment=False)
        return SettingsState(
            file,
            revision,
            problem,
            tuple(self._list(active, pending, saved)),
            voice_still_active=bool(pending and active.voice.enabled and not pending.voice.enabled),
            skills=tuple(SkillDescription(s.name, s.description) for s in self._runtime.skills),
        )

    def _list(
        self, active: Settings, pending: Settings | None, saved: Settings | None
    ) -> Iterator[Setting]:
        skills = [skill.name for skill in self._runtime.skills]
        automatic_only = {
            f"skills.{skill.name}.language_mode"
            for skill in self._runtime.skills
            if isinstance(skill, LanguageDecidingSkill)
        }
        now = _flatten(active, skills)
        # An unknown file differs in nothing that could be named.
        later = now if pending is None else _flatten(pending, skills)
        in_file = None if saved is None else _flatten(saved, skills)
        try:
            variables = read_variables(self._source.env_file)
        except ConfigurationError:
            variables = {}
        # Every language can get a voice, so those without one are listed too.
        possible = {
            f"{_LANGUAGE_VOICES}{code}.{name}"
            for code in LANGUAGES
            for name in ("reference_audio", "volume_db")
            if "voice.tts.base_url" in later
        }
        for path in dict.fromkeys([*now, *later, *sorted(possible)]):
            section, _, last = path.rpartition(".")
            if last == "reference_text":
                continue  # Shown together with the first one.
            is_voice = last == "reference_audio"
            files = (path, f"{section}.reference_text") if is_voice else (path,)
            override = next(filter(None, (self._find_override(p, variables) for p in files)), None)
            values = in_file if in_file is not None else ({} if override else later)
            differs = any(now.get(p) != later.get(p) for p in files)
            name = f"{section}.reference_voice" if is_voice else path
            model = _find_model(path)
            # Without its section, a setting has nothing to belong to.
            exists = (path in later or path in possible) and pending is not None
            reloads = (
                (path in RELOADABLE or model is not None and model[0] is SkillConfig)
                and path in now
                and path in later
            )
            if _is_voice(name) or _LANGUAGE_SETTING.fullmatch(name):
                # A language may get or lose its voice, but synthesis must exist.
                reloads = "voice.tts.base_url" in now and "voice.tts.base_url" in later
            applies = "reload" if reloads else "restart"
            limits = _limits(*model) if model else None
            if limits is not None and path in automatic_only:
                limits = {**limits, "choices": ["automatic"]}
            yield Setting(
                name,
                _group(path),
                applies,
                editable=exists and override is None and (model is not None or _is_voice(name)),
                saved=None if pending is None else self._show(name, values),
                active=self._show(name, now),
                differs=differs,
                override=override,
                default=_default(*model) if model else None,
                required=name == _REFERENCE_VOICE
                or (model is not None and model[0].model_fields[model[1]].is_required()),
                limits=limits,
            )

    def _show(self, name: str, values: Mapping[str, Json]) -> Json:
        if _is_voice(name):
            return _name_voice(*(values.get(path) for path in _reference_files(name)))
        value = values.get(name)
        if value is None:
            return None
        if name.endswith("api_key_env"):
            # A key may have been entered in place of its name.
            available = is_key_available(str(value), self._source.env_file)
            return "available" if available else "missing"
        if name in _PATHS:
            return "default" if value == _flatten_defaults()[name] else CUSTOM
        return value

    def _find_override(
        self, path: str, variables: Mapping[str, tuple[str, str]]
    ) -> Override | None:
        options = {"backend.host": self._source.host, "backend.port": self._source.port}
        if options.get(path) is not None:
            return Override("option", "--lan" if path == "backend.host" else "--port")
        parts = path.split(".")
        for length in range(1, len(parts) + 1):
            name = "nexus_" + "__".join(parts[:length])
            if name not in variables:
                continue
            source, content = variables[name]
            if _sets(content, parts[length:]):
                return Override(source, name.upper())
        return None

    # Saving

    def _save(self, file: str, changes: Mapping[str, Json]) -> str:
        """Replace the file, and return the identity of the new one."""
        path = self._source.config_file.resolve()
        original = _read(path)
        if _identify(original) != file:
            raise SettingsConflictError
        self._check_editable(changes)
        text = _edit(original, _resolve_voice(changes))
        try:
            with _temporary_copy(path, text.encode()) as copy:
                self._load(copy)
                if _read(path) != original:
                    raise SettingsConflictError
                _write_backup(path, original)
                os.replace(copy, path)
        except ConfigurationError as err:
            raise SettingsRefusedError(*(err.problems or (("", str(err)),))) from err
        except (InferenceActivationError, VoiceActivationError) as err:
            raise SettingsRefusedError(("", str(err))) from err
        except OSError as err:
            # Its message has the path.
            reason = f"the file cannot be written: {type(err).__name__}"
            raise SettingsRefusedError(("", reason)) from None
        return _identify(text.encode())

    def _check_editable(self, changes: Mapping[str, Json]) -> None:
        known = {setting.path: setting for setting in self._describe(self._active, 0).settings}
        problems: list[tuple[str, str]] = []
        for name, value in changes.items():
            setting = known.get(name)
            if setting is None or not setting.editable:
                # Unknown names are not repeated.
                problems.append((name if setting else "", "this setting cannot be changed here"))
            elif value is None and setting.required:
                problems.append((name, "missing"))
            elif value is not None and not _has_type(value, setting.limits):
                problems.append((name, "wrong_type"))
        if problems:
            raise SettingsRefusedError(*problems)


def list_voices() -> list[str]:
    """Return the names of the recordings that have a text beside them."""
    return sorted(find_voices())


def _is_voice(name: str) -> bool:
    """Whether a setting is a voice by its name, which stands for two files."""
    return name == _REFERENCE_VOICE or (
        name.endswith(".reference_voice") and _LANGUAGE_SETTING.fullmatch(name) is not None
    )


def _reference_files(name: str) -> tuple[str, str]:
    section = name.removesuffix("voice")
    return f"{section}audio", f"{section}text"


def _name_voice(audio: Json, text: Json) -> str | None:
    if audio is None or text is None:
        return None
    recording, words = Path(str(audio)), Path(str(text))
    folders = [folder.resolve() for folder in VOICES]
    managed = (
        recording.parent.resolve() in folders
        and recording.suffix == ".wav"
        and words == recording.with_suffix(".txt")
    )
    # Its name may belong to a recording in another folder.
    known = find_voices().get(recording.stem) if managed else None
    if not managed or (known is not None and known.resolve() != recording.resolve()):
        return CUSTOM
    return recording.stem


def _resolve_voice(changes: Mapping[str, Json]) -> dict[str, Json]:
    """Replace the name of a voice by its two files.

    Without a name, a language loses its section, and so uses the default voice.
    """
    result = dict(changes)
    voices = find_voices()
    for setting in filter(_is_voice, changes):
        name = result.pop(setting)
        if name is None:
            section = setting.removesuffix(".reference_voice")
            result.pop(f"{section}.volume_db", None)
            result[section] = None
            continue
        # Only a known name becomes a path.
        recording = voices.get(str(name))
        if recording is None:
            raise SettingsRefusedError((setting, "unknown voice"))
        audio, text = _reference_files(setting)
        result[audio] = recording.as_posix()
        result[text] = recording.with_suffix(".txt").as_posix()
    return result


# Settings and models


def _flatten(settings: Settings, skills: Iterable[str] = ()) -> dict[str, Json]:
    """Return all settings by their path; those in a list have its position.

    Each of ``skills`` has its defaults if there is no section for it. A section for any other
    skill is left out: the file cannot be used then, and its problem says why.
    """
    content = settings.model_dump(mode="json")
    defaults = SkillConfig().model_dump(mode="json")
    content["skills"] = {name: content["skills"].get(name, defaults) for name in skills}
    return dict(_leaves("", content))


def _leaves(path: str, value: Any) -> Iterator[tuple[str, Json]]:
    if isinstance(value, list) and any(isinstance(item, dict) for item in value):
        value = {str(position): item for position, item in enumerate(value)}
    if isinstance(value, dict):
        for name, item in value.items():
            yield from _leaves(f"{path}.{name}" if path else name, item)
    elif not (path in _OPTIONAL_SECTIONS and value is None) and not (
        path == "devices" and value == []
    ):
        yield path, value


def _flatten_defaults() -> dict[str, Json]:
    # Without the environment, which ``Settings()`` would read.
    return dict(
        _leaves(
            "",
            {
                name: Settings.model_fields[name].default.model_dump(mode="json")
                for name in ("backend", "observability")
            },
        )
    )


def _group(path: str) -> Group:
    parts = path.split(".")
    # The longest one that is listed.
    names = (".".join(parts[:length]) for length in range(len(parts), 0, -1))
    return next(_GROUPS[name] for name in names if name in _GROUPS)


def _with_reloadable(active: Settings, pending: Settings) -> Settings:
    """Return ``active`` with the reloadable settings of ``pending``."""
    update: dict[str, object] = {
        "languages": pending.voice.languages,
        "min_language_probability": pending.voice.min_language_probability,
        "listening": pending.voice.listening,
        "diagnostics": pending.voice.diagnostics,
    }
    # A detector cannot appear or disappear without a restart.
    if active.voice.vad is not None and pending.voice.vad is not None:
        update["vad"] = active.voice.vad.model_copy(update={"webrtc": pending.voice.vad.webrtc})
    if active.voice.tts is not None and pending.voice.tts is not None:
        names = ("reference_audio", "reference_text", "volume_db", "language_voices")
        voices = {name: getattr(pending.voice.tts, name) for name in names}
        update["tts"] = active.voice.tts.model_copy(update=voices)
    voice = active.voice.model_copy(update=update)
    observability = active.observability.model_copy(
        update={"inference_diagnostics": pending.observability.inference_diagnostics}
    )
    return active.model_copy(
        update={"voice": voice, "skills": pending.skills, "observability": observability}
    )


def _find_model(path: str) -> tuple[type[BaseModel], str] | None:
    """Return where an editable setting is defined."""
    if path.endswith(".volume_db") and _LANGUAGE_SETTING.fullmatch(path):
        return ReferenceVoiceConfig, "volume_db"
    if (match := _SKILL_SETTING.fullmatch(path)) and match[1] in SkillConfig.model_fields:
        return SkillConfig, match[1]
    return EDITABLE.get(path)


def _default(model: type[BaseModel], name: str) -> Json:
    field = model.model_fields[name]
    if field.is_required():
        return None
    return list(field.default) if isinstance(field.default, tuple) else field.default


def _limits(model: type[BaseModel], name: str) -> dict[str, object]:
    """Return what the model says about valid values, so that the page repeats no rule."""
    schema: dict[str, Any] = model.model_json_schema()["properties"][name]
    # An optional setting is described as one of two.
    schema |= next((item for item in schema.get("anyOf", []) if item.get("type") != "null"), {})
    names = {
        "type": "type",
        "minimum": "minimum",
        "exclusiveMinimum": "above",
        "maximum": "maximum",
    }
    limits: dict[str, object] = {ours: schema[key] for key, ours in names.items() if key in schema}
    # Of the setting, or of each entry in a list. Names of voices have none.
    for values in (schema, schema.get("items", {})):
        if "enum" in values:
            limits["choices"] = values["enum"]
    return limits


def _has_type(value: Json, limits: Mapping[str, object] | None) -> bool:
    """Refuse what Pydantic would convert, because the value is written as it is."""
    match limits["type"] if limits else "string":
        case "integer":
            return isinstance(value, int) and not isinstance(value, bool)
        case "number":
            return isinstance(value, int | float) and not isinstance(value, bool)
        case "boolean":
            return isinstance(value, bool)
        case "array":
            return isinstance(value, list)
        case _:
            return isinstance(value, str)


def _sets(content: str, rest: list[str]) -> bool:
    """Whether a variable sets the part ``rest`` of its setting."""
    if not rest:
        return True
    try:
        value = json.loads(content)
    except ValueError:
        return False  # Refused by ``load_settings``.
    for part in rest:
        if not isinstance(value, dict):
            return True  # Such as a list, which replaces all devices.
        if part not in value:
            return False
        value = value[part]
    return True


# The file


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        pass
    except OSError:
        raise ConfigurationError("the configuration file cannot be read") from None
    raise ConfigurationError("the configuration file is missing")


def _identify(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _edit(original: bytes, changes: Mapping[str, Json]) -> str:
    """Return the file with ``changes``, and everything else as it was."""
    try:
        text = original.decode()
        expected = tomllib.loads(text)
        changes = dict(changes)
        for section in [path for path in changes if _LANGUAGE_SECTION.fullmatch(path)]:
            del changes[section]
            text = _remove_section(text, section)
            _set(expected, section, None, dict)
        voices = expected.get("voice", {}).get("tts", {})
        if (
            not voices.get("language_voices", True)
            and "language_voices" not in (tomllib.loads(text)["voice"]["tts"])
        ):
            del voices["language_voices"]  # The last one had the only header.
        document = tomlkit.parse(text)
        for path, value in changes.items():
            _set(expected, path, value, dict)
            _set(document, path, value, tomlkit.table)
        result = tomlkit.dumps(document)
        # The library is trusted with the comments, but not with the values.
        if tomllib.loads(result) == expected:
            return result
    except (ValueError, TOMLKitError, KeyError, TypeError, AttributeError):
        pass  # Their messages may quote the file.
    raise SettingsRefusedError(("", "the file cannot be changed safely; edit it by hand"))


def _remove_section(text: str, section: str) -> str:
    """Remove the lines of a section, but no comments that follow its last setting.

    They may belong to the next section, and the library would remove them too.
    """
    lines = text.splitlines(keepends=True)
    header = re.compile(rf"\s*\[{re.escape(section)}\]\s*(#.*)?")
    start = next((i for i, line in enumerate(lines) if header.fullmatch(line.rstrip())), None)
    if start is None:
        return text
    end = start + 1
    for position in range(start + 1, len(lines)):
        line = lines[position].strip()
        if line.startswith("["):
            break
        if line and not line.startswith("#"):
            end = position + 1
    return "".join(lines[:start] + lines[end:])


def _set(document: Any, path: str, value: Json, create_table: Any) -> None:
    *tables, name = path.split(".")
    for table in tables:
        if table not in document:
            if value is None:
                return
            document[table] = create_table()
        document = document[table]
    if value is not None:
        document[name] = value
    elif name in document:
        del document[name]


@contextmanager
def _temporary_copy(path: Path, content: bytes) -> Generator[Path]:
    """Provide ``content`` as a file beside ``path``, which may then replace something."""
    copy = _write_copy(path, content)
    try:
        yield copy
    finally:
        copy.unlink(missing_ok=True)


def _write_copy(path: Path, content: bytes) -> Path:
    """Write ``content`` completely to a new file beside ``path``, with its permissions."""
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".nexus-", suffix=".tmp")
    copy = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            os.fchmod(file.fileno(), stat.S_IMODE(path.stat().st_mode))
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
    except BaseException:
        copy.unlink(missing_ok=True)
        raise
    return copy


def _write_backup(path: Path, content: bytes) -> None:
    with _temporary_copy(path, content) as copy:
        os.replace(copy, path.with_name(f"{path.name}.bak"))
