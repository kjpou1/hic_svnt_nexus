"""Reading, saving and reloading the configuration while Nexus runs.

The file stays the only place where settings are kept. Only a few settings of voice can
be activated without a restart: by replacing ``NexusRuntime.tuning``, and the policy of the
voice diagnostics.
"""

import asyncio
import hashlib
import json
import logging
import os
import stat
import tempfile
import tomllib
from collections.abc import Coroutine, Generator, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import tomlkit
from pydantic import BaseModel
from tomlkit.exceptions import TOMLKitError

from hic_svnt_nexus.core.config import (
    ConfigurationError,
    ListeningConfig,
    ReferenceVoiceConfig,
    Settings,
    SettingsSource,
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
    create_diagnostics_policy,
)
from hic_svnt_nexus.core.speech import VoiceActivationError, create_tuning
from hic_svnt_nexus.voice.speech import Speech, SpeechError, TextToSpeech, collect_speech
from hic_svnt_nexus.voice.texts import PREVIEWS

_LOGGER = logging.getLogger(__name__)

# Voices are offered by name from here, relative to where Nexus is started.
VOICES = Path("assets")
CUSTOM = "custom"
_REFERENCE_VOICE = "voice.tts.reference_voice"
# Voices are shown by name only. Except for their volume, they are changed in the file for now.
_LANGUAGE_VOICES = "voice.tts.language_voices."
_REFERENCE_FILES = ("voice.tts.reference_audio", "voice.tts.reference_text")

type Group = Literal[
    "general", "devices", "voice", "diagnostics", "speech", "inference", "observability", "advanced"
]
_GROUPS: dict[str, Group] = {
    "app_name": "general",
    "app_version": "general",
    "assistant": "general",
    "devices": "devices",
    "voice": "voice",
    "voice.diagnostics": "diagnostics",
    "voice.stt": "speech",
    "voice.tts": "speech",
    "inference": "inference",
    "observability": "observability",
    "backend": "advanced",
}

# Used only through ``VoiceTuning`` or ``DiagnosticsPolicy``. They own nothing and do not
# decide where data is sent.
RELOADABLE: dict[str, tuple[type[BaseModel], str]] = {
    "voice.languages": (VoiceConfig, "languages"),
    "voice.min_language_probability": (VoiceConfig, "min_language_probability"),
    "voice.listening.end_silence": (ListeningConfig, "end_silence"),
    "voice.listening.lead_in": (ListeningConfig, "lead_in"),
    "voice.listening.lead_in_pause": (ListeningConfig, "lead_in_pause"),
    "voice.vad.webrtc.mode": (WebRtcConfig, "mode"),
    "voice.diagnostics.enabled": (VoiceDiagnosticsConfig, "enabled"),
    "voice.diagnostics.retention_hours": (VoiceDiagnosticsConfig, "retention_hours"),
    "voice.diagnostics.max_megabytes": (VoiceDiagnosticsConfig, "max_megabytes"),
}
EDITABLE: dict[str, tuple[type[BaseModel], str]] = RELOADABLE | {
    "voice.stt.base_url": (SpeechToTextConfig, "base_url"),
    "voice.stt.timeout": (SpeechToTextConfig, "timeout"),
    "voice.tts.base_url": (TextToSpeechConfig, "base_url"),
    "voice.tts.timeout": (TextToSpeechConfig, "timeout"),
    "voice.tts.seed": (TextToSpeechConfig, "seed"),
    "voice.tts.volume_db": (TextToSpeechConfig, "volume_db"),
}
# These are left out while they are not configured, so all others below them are too.
_OPTIONAL_SECTIONS = {"voice.vad", "voice.stt", "voice.tts"}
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
class SettingsState:
    # Identifies the content of the file. None if it cannot be read.
    file: str | None
    revision: int
    # Why Nexus could not use the file. The active settings are not affected.
    problem: str | None
    settings: tuple[Setting, ...]
    # The file turns voice off, but only a restart does so.
    voice_still_active: bool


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
        self, language: str | None, volume_db: float, name: str | None = None
    ) -> Speech:
        """Speak with a voice of the file at another volume. Saves and activates nothing.

        Without ``language``, it is the voice of all languages that have none of their own,
        or the one called ``name``.
        Raises ``SettingsRefusedError`` or ``SpeechError``.
        """

        def prepare() -> tuple[TextToSpeech, str]:
            settings = self._load()
            tts = settings.voice.tts
            if tts is None:
                raise SettingsRefusedError(("", "speech synthesis is not configured"))
            config: TextToSpeechConfig | ReferenceVoiceConfig | None = tts
            if language is not None:
                config = tts.language_voices.get(language)
            if config is None:
                raise SettingsRefusedError(("", "this language has no voice of its own"))
            update: dict[str, object] = {"volume_db": volume_db}
            if language is None and name is not None:
                if name not in list_voices():
                    raise SettingsRefusedError((_REFERENCE_VOICE, "unknown voice"))
                update["reference_audio"] = VOICES / f"{name}.wav"
                update["reference_text"] = VOICES / f"{name}.txt"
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
        names = ", ".join(sorted(n for n in changes if _find_model(n) or n == _REFERENCE_VOICE))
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

        def prepare() -> tuple[Settings, Any]:
            if _identify(_read(self._source.config_file)) != file:
                raise SettingsConflictError
            pending = self._load()
            if _identify(_read(self._source.config_file)) != file:
                raise SettingsConflictError  # It may have been read half changed.
            merged = _with_reloadable(active, pending)
            tuning = create_tuning(merged, previous.revision + 1)
            # A revision says how voice behaves, which diagnostics do not change.
            return merged, previous if tuning.values == previous.values else tuning

        try:
            merged, tuning = await asyncio.to_thread(prepare)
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
        diagnostics = create_diagnostics_policy(merged)
        self._runtime.diagnostics.configure(diagnostics)
        changed = [name for name, value in tuning.values.items() if previous.values[name] != value]
        _LOGGER.info(
            "Settings were reloaded from file %s: %s; changed: %s",
            file[:12],
            tuning.describe(),
            ", ".join(f"{name} (was {previous.values[name]})" for name in changed),
        )
        if merged.voice.diagnostics != active.voice.diagnostics:
            # Permitting that speech is stored is worth a line of its own.
            _LOGGER.info(
                "Voice diagnostics are %s: %s",
                "on, and store what is said" if diagnostics.enabled else "off",
                merged.voice.diagnostics,
            )
            if not await self._runtime.diagnostics.settle():
                _LOGGER.warning("The disk does not answer, and may still finish one record")
        return ChangeResult(saved=False, activated=True)

    def _load(self, copy: Path | None = None) -> Settings:
        """Load and check the settings as the next start would."""
        try:
            settings = self._source.load(copy)
        except FileNotFoundError:
            pass  # Raised below, without the path.
        else:
            check_activation(settings)
            return settings
        raise ConfigurationError("the configuration file is missing")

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
                check_activation(pending)
            except (InferenceActivationError, VoiceActivationError) as err:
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
        )

    def _list(
        self, active: Settings, pending: Settings | None, saved: Settings | None
    ) -> Iterator[Setting]:
        now = _flatten(active)
        # An unknown file differs in nothing that could be named.
        later = now if pending is None else _flatten(pending)
        in_file = None if saved is None else _flatten(saved)
        try:
            variables = read_variables(self._source.env_file)
        except ConfigurationError:
            variables = {}
        for path in [*now, *(path for path in later if path not in now)]:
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
            exists = path in later and pending is not None
            applies = (
                "reload" if path in RELOADABLE and path in now and path in later else "restart"
            )
            yield Setting(
                name,
                _group(path),
                applies,
                editable=exists
                and override is None
                and (model is not None or name == _REFERENCE_VOICE),
                saved=None if pending is None else self._show(name, values),
                active=self._show(name, now),
                differs=differs,
                override=override,
                default=_default(*model) if model else None,
                required=name == _REFERENCE_VOICE
                or (model is not None and model[0].model_fields[model[1]].is_required()),
                limits=_limits(*model) if model else None,
            )

    def _show(self, name: str, values: Mapping[str, Json]) -> Json:
        if name == _REFERENCE_VOICE:
            return _name_voice(*(values.get(path) for path in _REFERENCE_FILES))
        if name.startswith(_LANGUAGE_VOICES) and name.endswith(".reference_voice"):
            audio = values.get(name.removesuffix("voice") + "audio")
            return None if audio is None else Path(str(audio)).stem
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
    return sorted(
        file.stem
        for file in VOICES.glob("*.wav")
        if file.is_file() and file.with_suffix(".txt").is_file()
    )


def _name_voice(audio: Json, text: Json) -> str | None:
    if audio is None or text is None:
        return None
    recording, words = Path(str(audio)), Path(str(text))
    managed = (
        recording.parent.resolve() == VOICES.resolve()
        and recording.suffix == ".wav"
        and words == recording.with_suffix(".txt")
    )
    return recording.stem if managed else CUSTOM


def _resolve_voice(changes: Mapping[str, Json]) -> dict[str, Json]:
    """Replace the name of a voice by its two files."""
    result = dict(changes)
    if _REFERENCE_VOICE in result:
        name = result.pop(_REFERENCE_VOICE)
        # Only a known name becomes a path.
        if name not in list_voices():
            raise SettingsRefusedError((_REFERENCE_VOICE, "unknown voice"))
        for path, suffix in zip(_REFERENCE_FILES, (".wav", ".txt"), strict=True):
            result[path] = (VOICES / f"{name}{suffix}").as_posix()
    return result


# Settings and models


def _flatten(settings: Settings) -> dict[str, Json]:
    """Return all settings by their path; those in a list have its position."""
    return dict(_leaves("", settings.model_dump(mode="json")))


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
    return active.model_copy(update={"voice": active.voice.model_copy(update=update)})


def _find_model(path: str) -> tuple[type[BaseModel], str] | None:
    """Return where an editable setting is defined."""
    if path.startswith(_LANGUAGE_VOICES) and path.endswith(".volume_db"):
        return ReferenceVoiceConfig, "volume_db"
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
    if "items" in schema:
        limits["choices"] = schema["items"].get("enum") or [schema["items"]["const"]]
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
