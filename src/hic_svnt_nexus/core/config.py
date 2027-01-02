"""Typed application configuration.

Values come from, in order of precedence: explicit arguments, ``NEXUS_*``
environment variables (nested with ``__``), ``NEXUS_*`` entries of a ``.env``
file and a TOML file.

Settings never contain credentials, only the names of the variables that hold
them. ``resolve_api_key`` resolves the one that a provider needs, on activation.
"""

import hashlib
import json
import os
import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from importlib.metadata import version
from ipaddress import ip_address
from pathlib import Path
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from dotenv import dotenv_values
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    NonNegativeInt,
    PositiveInt,
    SecretStr,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    SettingsError,
    TomlConfigSettingsSource,
)

from hic_svnt_nexus.core.prompts import CHAT
from hic_svnt_nexus.harness.generation import GenerationPolicy
from hic_svnt_nexus.harness.policies import LanguageMode
from hic_svnt_nexus.voice.policies import VoiceMode

DEFAULT_CONFIG_FILE = Path("config/nexus.toml")
DEFAULT_ENV_FILE = Path(".env")
# Reserved for settings; credentials use other names.
ENV_PREFIX = "NEXUS_"
# Makes Pydantic log every source's raw content, before anything is validated.
SETTINGS_DEBUG_VARIABLE = "PYDANTIC_SETTINGS_DEBUG"

DeviceId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]*$", max_length=64)]
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
# Those that Nexus has its own sentences for.
Language = Literal["en", "it", "es"]
SkillName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)]
Port = Annotated[int, Field(ge=1, le=65535)]
Seconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]
# Of a million tokens.
Price = Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)]
# For one exchange with a speech service. The device itself gives up after 30 s.
MAX_SPEECH_TIMEOUT = 60.0
SpeechTimeout = Annotated[float, Field(gt=0, le=MAX_SPEECH_TIMEOUT, allow_inf_nan=False)]
# Single underscores only: "__" separates the parts of an environment variable.
ProfileName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")]
ToolName = Annotated[str, StringConstraints(min_length=1, max_length=128)]
Credits = Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)]
McpServerName = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$", max_length=32)
]
EnvVarName = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]*$")]


class ConfigurationError(ValueError):
    """Configuration that cannot be used; the message contains no configured values.

    ``problems`` has the setting and the reason of each problem, if they are known.
    """

    def __init__(self, message: str, problems: tuple[tuple[str, str], ...] = ()) -> None:
        super().__init__(message)
        self.problems = problems


class _RuleError(ValueError):
    """A broken rule of ours. Its message is shown to users, so it must be a fixed text."""


class _ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class BackendConfig(_ConfigModel):
    """HTTP server binding and static frontend location."""

    host: NonEmptyStr = "127.0.0.1"
    port: Port = 8000
    frontend_dir: Path = Path("frontend")
    # How long a client may take to accept the next piece of a streamed response.
    # A policy, not a measured optimum; see ADR 0005.
    send_timeout: Seconds = 10.0


class WorkspaceConfig(_ConfigModel):
    """Where workspaces are. Which one is used is not a setting, because this file is copied
    between checkouts; see ADR 0017."""

    root: Path = Path("~/.nexus/workspaces")

    @field_validator("root")
    @classmethod
    def _check_root(cls, root: Path) -> Path:
        # A relative one would depend on where Nexus is started.
        if not root.is_absolute() and root.parts[:1] != ("~",):
            raise _RuleError("root must be an absolute path, or begin with ~/")
        return root


class AssistantConfig(_ConfigModel):
    """Behavior and limits of conversations."""

    # Checked at startup; needs the timezone database of the operating system.
    timezone: ZoneInfo = ZoneInfo("Europe/Luxembourg")
    # Applies to choosing a skill and to executing it, separately.
    step_timeout: Seconds = 30.0
    max_message_length: PositiveInt = 4000
    # Conversations are kept in memory only.
    max_conversations: PositiveInt = 100
    max_turns: PositiveInt = 50


class ReconnectConfig(_ConfigModel):
    """Exponential backoff bounds between connection attempts."""

    initial_delay: Seconds = 1.0
    max_delay: Seconds = 30.0
    multiplier: Annotated[float, Field(ge=1, allow_inf_nan=False)] = 2.0

    @model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if self.max_delay < self.initial_delay:
            raise _RuleError("max_delay must not be smaller than initial_delay")
        return self

    def next_delay(self, delay: float) -> float:
        """Return the delay that follows ``delay``."""
        return min(delay * self.multiplier, self.max_delay)


class DeviceConfig(_ConfigModel):
    """One configured device."""

    id: DeviceId
    name: NonEmptyStr
    protocol: Literal["wyoming"] = "wyoming"
    host: NonEmptyStr
    port: Port
    # Applies to establishing the link and to each reply awaited on it.
    connect_timeout: Seconds = 5.0
    heartbeat_interval: Seconds = 10.0
    # How much audio to accept per pipeline request before ending it.
    capture_limit: Seconds = 5.0
    reconnect: ReconnectConfig = ReconnectConfig()


class OllamaOptions(_ConfigModel):
    """Settings that only Ollama's native API has; ``None`` leaves the choice to Ollama."""

    # Without it, a model that can think may do so by default.
    think: bool | None = None
    # The context window in tokens, shared by the prompt and the answer.
    num_ctx: PositiveInt | None = None

    # Variables supply text, so strict types are not possible. These rules refuse
    # what Pydantic would otherwise convert, such as think = 1 or num_ctx = true.
    @field_validator("think", mode="before")
    @classmethod
    def _check_think(cls, value: object) -> object:
        if value is not None and not isinstance(value, bool | str):
            raise _RuleError("think must be true or false")
        return value

    @field_validator("num_ctx", mode="before")
    @classmethod
    def _check_num_ctx(cls, value: object) -> object:
        if isinstance(value, bool | float):
            raise _RuleError("num_ctx must be a positive integer")
        return value


def _check_key_name(name: str) -> str:
    # Otherwise one variable could be both a setting, which may be shown, and a key.
    if name.startswith(ENV_PREFIX):
        raise _RuleError(f"{ENV_PREFIX}* variables are reserved for settings, not keys")
    return name


class CostConfig(_ConfigModel):
    """What the calls of a model cost; see ADR 0018. Without it, nobody knows."""

    # Nobody counts its tokens, such as for a local model. It does not mean free.
    basis: Literal["zero_metered", "estimated"]
    # The others are for "estimated" only: a list of prices, as somebody has read it.
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None
    input_per_million: Price | None = None
    # Without it, cached tokens cost as much as all others.
    cached_input_per_million: Price | None = None
    output_per_million: Price | None = None
    # The day on which these prices were read. Stored with each cost.
    prices_of: date | None = None

    @model_validator(mode="after")
    def _check_basis(self) -> Self:
        needed = (self.currency, self.input_per_million, self.output_per_million, self.prices_of)
        if self.basis == "estimated" and None in needed:
            raise _RuleError(
                "basis estimated needs currency, input_per_million, output_per_million "
                "and prices_of"
            )
        if self.basis == "zero_metered" and (*needed, self.cached_input_per_million) != (None,) * 5:
            raise _RuleError("basis zero_metered has no prices")
        return self


class InferenceProfile(_ConfigModel):
    """One named connection to a model provider.

    A valid profile does not imply that its adapter is implemented.
    """

    # Who provides the service; several profiles may share a provider.
    provider: ProfileName
    # Which wire protocol to speak; several providers may share an adapter.
    adapter: Literal["ollama_native", "openai_compatible", "anthropic_native"]
    # Includes any version prefix, such as "/v1".
    base_url: HttpUrl
    # Only the active profile needs a model, and only when inference is enabled.
    model: NonEmptyStr | None = None
    # The name of the variable that holds the key, never the key itself.
    api_key_env: EnvVarName | None = None
    # Further requests are refused, not queued. One is safe for an unmeasured service.
    max_concurrent_generations: PositiveInt = 1
    # Longest silence of the service, including the time it needs to load a model.
    read_timeout: Seconds = 30.0
    # For a whole invocation, even if data keeps arriving. Not a hard limit for a run: it
    # goes unnoticed while a client holds an event, which send_timeout limits.
    overall_timeout: Seconds = 120.0
    # For releasing the resources of an invocation, in addition to its deadline.
    cleanup_timeout: Seconds = 5.0
    # Only for the "ollama_native" adapter.
    ollama_options: OllamaOptions | None = None
    # Only recorded and shown. It limits nothing.
    cost: CostConfig | None = None

    @field_validator("api_key_env")
    @classmethod
    def _check_api_key_env(cls, name: str | None) -> str | None:
        return None if name is None else _check_key_name(name)

    @model_validator(mode="after")
    def _check_ollama_options(self) -> Self:
        # Refused rather than ignored: other adapters could not honor them.
        if self.ollama_options is not None and self.adapter != "ollama_native":
            raise _RuleError("ollama_options needs the ollama_native adapter")
        return self

    @model_validator(mode="after")
    def _check_base_url(self) -> Self:
        # Judged by the endpoint alone: provider and adapter are labels, and say
        # nothing about where the service runs.
        url = _check_plain_url(self.base_url)
        if url.scheme == "http":
            host = (url.host or "").strip("[]")
            if self.api_key_env is not None and not is_loopback(host):
                raise _RuleError("a profile with api_key_env must use https, except on loopback")
            if not _is_local_form(host):
                raise _RuleError("base_url must use https unless its host has a local form")
        return self


def _check_plain_url(url: HttpUrl, name: str = "base_url") -> HttpUrl:
    if url.username is not None or url.password is not None:
        raise _RuleError(f"{name} must not contain credentials")
    if url.query is not None or url.fragment is not None:
        raise _RuleError(f"{name} must not contain a query or fragment")
    return url


def is_loopback(host: str) -> bool:
    """Whether ``host`` names this machine. A proxy could still carry the traffic elsewhere."""
    host = host.strip("[]")
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _is_local_form(host: str) -> bool:
    """Whether ``host`` is written like a local address.

    This catches public endpoints configured without TLS. It looks at the text
    only, without DNS, so it does not establish that the network is trusted.
    """
    try:
        return ip_address(host).is_private
    except ValueError:
        return "." not in host or host.endswith((".local", ".home.arpa"))


_GENERATION = GenerationPolicy(CHAT)


class InferenceConfig(_ConfigModel):
    """Provider profiles for general conversation, and which of them to use."""

    enabled: bool = False
    active_profile: ProfileName | None = None
    profiles: dict[ProfileName, InferenceProfile] = {}
    system_prompt: NonEmptyStr = _GENERATION.system_prompt
    # Counted by the service, and may include tokens that are not visible.
    max_output_tokens: PositiveInt = _GENERATION.max_output_tokens
    # Earlier turns sent with a message; 0 sends none.
    max_history_characters: NonNegativeInt = _GENERATION.max_history_characters

    @model_validator(mode="after")
    def _check_active_profile(self) -> Self:
        if self.active_profile is None:
            if self.enabled:
                raise _RuleError("active_profile is required when inference is enabled")
            return self
        profile = self.profiles.get(self.active_profile)
        if profile is None:
            raise _RuleError("active_profile must name a configured profile")
        if self.enabled and profile.model is None:
            raise _RuleError("the active profile needs a model when inference is enabled")
        return self


class LlmRoutingConfig(_ConfigModel):
    """Lets the model of the active profile choose a skill if no phrase matches."""

    # Off until its choices have been evaluated.
    enabled: bool = False
    # For one decision, including the time that the service needs to load the model.
    timeout: Seconds = 10.0


class RoutingConfig(_ConfigModel):
    """How a skill is chosen. Phrases always come first."""

    llm: LlmRoutingConfig = LlmRoutingConfig()


class SpeechToTextConfig(_ConfigModel):
    """The Whisper service. It decides itself which model it uses."""

    # Must be this computer for now, which is checked on activation.
    base_url: Annotated[HttpUrl, AfterValidator(_check_plain_url)]
    # For a whole exchange. Longer waits are refused, not queued.
    timeout: SpeechTimeout = 10.0


# In decibels: 6 is clearly louder, and 0 leaves the voice as it is. The speech service has
# the same limits.
VolumeDb = Annotated[float, Field(ge=-20, le=12)]


class ReferenceVoiceConfig(_ConfigModel):
    """A recording of a voice, and a text file with its exact words. Read at startup."""

    reference_audio: Path
    reference_text: Path
    # The speech service applies it to what it has synthesized, not to the recording.
    volume_db: VolumeDb = 0


class TextToSpeechConfig(_ConfigModel):
    """The Qwen3-TTS service, and the voices to speak with."""

    base_url: Annotated[HttpUrl, AfterValidator(_check_plain_url)]
    timeout: SpeechTimeout = 20.0
    # The voice of all languages that have none of their own below.
    reference_audio: Path
    reference_text: Path
    volume_db: VolumeDb = 0
    # By the language of the answer, such as "it", which may differ from that of the question.
    language_voices: dict[
        Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}$")], ReferenceVoiceConfig
    ] = Field(default_factory=dict[str, ReferenceVoiceConfig])
    # The same text then gives the same audio. The service accepts no other numbers.
    seed: Annotated[int, Field(ge=1, le=1000)] | None = None


class WebRtcConfig(_ConfigModel):
    """Settings of the WebRTC detector."""

    # From 0, which takes most for speech, to 3.
    mode: Annotated[int, Field(ge=0, le=3)] = 2


class VoiceActivityConfig(_ConfigModel):
    """Which detector tells speech from silence. Only that one's section is used."""

    # Never replaced by another one automatically, because they behave differently.
    detector: Literal["webrtc"]
    webrtc: WebRtcConfig = WebRtcConfig()


class ListeningConfig(_ConfigModel):
    """When a request begins and ends, in seconds of audio."""

    # A request has ended after this much without speech.
    end_silence: Annotated[float, Field(ge=0.2, le=3)] = 0.8
    # Speech that ends before this may be only a sound of the device, so more may follow.
    # The audio of a Donkey begins with 0.8 s of silence. 0 turns this off.
    lead_in: Annotated[float, Field(ge=0, le=3)] = 1.8
    # How long to wait for more in that case.
    lead_in_pause: Annotated[float, Field(ge=0, le=4)] = 2.0

    @model_validator(mode="after")
    def _check_sum(self) -> Self:
        # Listening without any speech ends after 5 s, and would forget the first sound.
        if self.lead_in + self.lead_in_pause > 4.5:
            raise _RuleError("lead_in and lead_in_pause must not exceed 4.5 seconds together")
        return self


class VoiceDiagnosticsConfig(_ConfigModel):
    """Storage of voice turns with what was said, on this computer; see ADR 0008."""

    enabled: bool = False
    # Files are deleted by the hour, so the last ones may stay for about an hour longer.
    retention_hours: Annotated[int, Field(ge=1, le=168)] = 24
    # For all files together, in units of 1024 * 1024 bytes.
    max_megabytes: Annotated[int, Field(ge=1, le=50)] = 10


class VoiceConfig(_ConfigModel):
    """Speech detection and speech services; each is used if it is configured."""

    # Permits that the microphone's audio reaches the speech services. Nothing else does.
    enabled: bool = False
    # Requests in any other language are refused with the failure tone.
    languages: Annotated[tuple[Language, ...], Field(min_length=1)] = (
        "en",
        "it",
        "es",
    )
    # A request is refused if speech recognition is less sure of its language, because it
    # invents words for sounds without speech: with the failure tone, or quietly if it was
    # probably only the wake sound. 0 accepts everything.
    min_language_probability: Annotated[float, Field(ge=0, le=1)] = 0.85
    listening: ListeningConfig = ListeningConfig()
    diagnostics: VoiceDiagnosticsConfig = VoiceDiagnosticsConfig()
    vad: VoiceActivityConfig | None = None
    stt: SpeechToTextConfig | None = None
    tts: TextToSpeechConfig | None = None


class SkillConfig(_ConfigModel):
    """In which language a skill answers, and which voice speaks its answers.

    Whether each language has a voice is checked on activation, which knows the recordings.
    """

    # The language of the question, always the same one, or one of several by chance.
    language_mode: LanguageMode = "automatic"
    languages: tuple[Language, ...] = ()
    # The voice of the language in [voice.tts], always the same one, or one of several.
    voice_mode: VoiceMode = "default"
    # Names of recordings, such as "it-IT-anna".
    voices: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _check_choices(self) -> Self:
        for values, mode, name in (
            (self.languages, self.language_mode, "languages"),
            (self.voices, self.voice_mode, "voices"),
        ):
            if len(set(values)) < len(values):
                raise _RuleError(f"{name} must not repeat an entry")
            if mode == "fixed" and len(values) != 1:
                raise _RuleError(f"{name} needs exactly one entry in the mode fixed")
            if mode == "random" and not values:
                raise _RuleError(f"{name} needs at least one entry in the mode random")
            if mode in ("automatic", "default") and values:
                raise _RuleError(f"{name} must be empty in the mode {mode}")
        if self.voice_mode == "fixed" and self.language_mode != "fixed":
            raise _RuleError("a fixed voice needs a fixed language")
        return self


class JsonlConfig(_ConfigModel):
    """Storage of one record for each request, without text of conversations."""

    enabled: bool = False
    # In the workspace. Elsewhere, two of them could write to the same file.
    path: Path = Path("data/requests.jsonl")
    # For each file, so all of them take at most max_bytes * max_files.
    max_bytes: Annotated[int, Field(ge=10_000)] = 5_000_000
    max_files: Annotated[int, Field(ge=2)] = 4

    @field_validator("path")
    @classmethod
    def _check_path(cls, path: Path) -> Path:
        if len(path.parts) != 2 or path.parts[0] != "data" or path.suffix != ".jsonl":
            raise _RuleError(
                "path must be data/NAME.jsonl, which is in the workspace; "
                "to store on another disk, set workspace.root"
            )
        return path


class LangSmithConfig(_ConfigModel):
    """Export of the same records to LangSmith's European cloud service."""

    enabled: bool = False
    # The name of the variable that holds a tracing-only key, never the key itself.
    api_key_env: EnvVarName = "LANGSMITH_API_KEY"
    # Must have been registered in LangSmith.
    agent_id: Annotated[str, StringConstraints(pattern=r"^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$")] = (
        "hic-svnt-nexus"
    )
    environment: Literal["local", "development", "staging", "production"] = "local"

    @field_validator("api_key_env")
    @classmethod
    def _check_api_key_env(cls, name: str) -> str:
        return _check_key_name(name)


class InferenceDiagnosticsConfig(_ConfigModel):
    """Storage of what models are sent and answer, on this computer; see ADR 0013.

    Also of what is said to a device, whether or not voice turns are stored. It shares the
    folder, the time and the size of ``voice.diagnostics``.
    """

    enabled: bool = False


class ObservabilityConfig(_ConfigModel):
    """Optional destinations for request records, and diagnostics of model calls. The log is
    always written."""

    jsonl: JsonlConfig = JsonlConfig()
    langsmith: LangSmithConfig = LangSmithConfig()
    inference_diagnostics: InferenceDiagnosticsConfig = InferenceDiagnosticsConfig()


class McpAuthConfig(_ConfigModel):
    """How Nexus identifies itself to an MCP server."""

    type: Literal["none", "bearer"] = "none"
    # The name of a variable in .env that holds the key, never the key itself.
    api_key_env: EnvVarName | None = None

    @field_validator("api_key_env")
    @classmethod
    def _check_api_key_env(cls, name: str | None) -> str | None:
        return None if name is None else _check_key_name(name)

    @model_validator(mode="after")
    def _check_type(self) -> Self:
        if self.type == "bearer" and self.api_key_env is None:
            raise _RuleError("api_key_env is needed for type bearer")
        if self.type == "none" and self.api_key_env is not None:
            raise _RuleError("api_key_env needs type bearer")
        return self


class McpToolsConfig(_ConfigModel):
    """What an agent may use. A tool needs the first three."""

    include: tuple[ToolName, ...] = ()
    # Which definition of each a person has permitted. Written by the page. Without one that
    # fits, a name in ``include`` permits nothing.
    fingerprints: dict[ToolName, Annotated[str, StringConstraints(max_length=200)]] = {}
    # Permitted since a permission has an effect, also written by the page. Earlier ones were
    # given to something else, so each needs a new confirmation; see ADR 0016.
    active: tuple[ToolName, ...] = ()
    # Those of them that may also be used by voice. It adds to the permission, and is none.
    voice: tuple[ToolName, ...] = ()
    # What one call of a tool uses, as somebody has written it. It permits nothing. A tool
    # without an entry is not configured, which is not 0.
    credits_per_call: dict[ToolName, Credits] = {}


class McpServerConfig(_ConfigModel):
    """One remote MCP server; see ADR 0015."""

    url: Annotated[HttpUrl, Field(max_length=2000)]
    transport: Literal["streamable-http"] = "streamable-http"
    enabled: bool = False
    # Which address and which key a person has confirmed; see ``McpServerConfig.fingerprint``.
    # Any text is accepted, because one that does not fit only needs a new confirmation.
    association: Annotated[str, StringConstraints(max_length=200)] | None = None
    # Until the protocol is agreed.
    connection_timeout: Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)] = 5.0
    # For everything after that, together.
    request_timeout: Annotated[float, Field(gt=0, le=300, allow_inf_nan=False)] = 20.0
    auth: McpAuthConfig = McpAuthConfig()
    tools: McpToolsConfig = McpToolsConfig()

    @field_validator("url")
    @classmethod
    def _check_url(cls, url: HttpUrl) -> HttpUrl:
        _check_plain_url(url, "url")
        if url.scheme != "https" and not is_loopback(url.host or ""):
            raise _RuleError("url must use https, except on this computer")
        return url

    @property
    def origin(self) -> str:
        """Scheme, host and port: the only place that may get the key."""
        default = {"http": 80, "https": 443}[self.url.scheme]
        port = "" if self.url.port in (None, default) else f":{self.url.port}"
        return f"{self.url.scheme}://{self.url.host}{port}"

    def fingerprint(self, name: str) -> str:
        """Identify the association of this server called ``name``: where which key is sent.

        It is made of names and addresses, and never of the value of a key. It finds changes
        by mistake. It is no signature: whoever edits the file on purpose can calculate it.
        """
        parts = [name, str(self.url), self.auth.type, self.auth.api_key_env]
        return f"sha256:{hashlib.sha256(json.dumps(parts).encode()).hexdigest()}"

    def is_confirmed(self, name: str) -> bool:
        return self.association == self.fingerprint(name)


class McpConfig(_ConfigModel):
    """The content of ``mcp.toml``. No variable and no option changes it."""

    servers: dict[McpServerName, McpServerConfig] = {}

    @model_validator(mode="after")
    def _check_keys_are_not_shared(self) -> Self:
        names = [server.auth.api_key_env for server in self.servers.values()]
        used = [name for name in names if name is not None]
        if len(set(used)) < len(used):
            raise _RuleError("two servers use the same variable; each needs its own")
        return self


class Settings(BaseSettings):
    """Root configuration."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_nested_delimiter="__",
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )

    app_name: NonEmptyStr = "Hic Svnt Nexus"
    app_version: NonEmptyStr = Field(default_factory=lambda: version("hic-svnt-nexus"))
    backend: BackendConfig = BackendConfig()
    workspace: WorkspaceConfig = WorkspaceConfig()
    assistant: AssistantConfig = AssistantConfig()
    devices: tuple[DeviceConfig, ...] = ()
    inference: InferenceConfig = InferenceConfig()
    routing: RoutingConfig = RoutingConfig()
    voice: VoiceConfig = VoiceConfig()
    # By the name of the skill. One without a section answers like the question.
    skills: dict[SkillName, SkillConfig] = {}
    observability: ObservabilityConfig = ObservabilityConfig()

    @model_validator(mode="after")
    def _check_unique_device_ids(self) -> Self:
        ids = [device.id for device in self.devices]
        if len(set(ids)) < len(ids):
            raise _RuleError("duplicate device ids")
        return self

    @model_validator(mode="after")
    def _check_skill_languages(self) -> Self:
        used = {language for skill in self.skills.values() for language in skill.languages}
        if not used <= set(self.voice.languages):
            raise _RuleError(
                "a skill answers in a language that is turned off; turn it on in "
                "voice.languages, or choose another one for the skill"
            )
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Pydantic calls this before it combines or logs the sources.
        _refuse_settings_debugging()
        return init_settings, env_settings, TomlConfigSettingsSource(settings_cls)


def _refuse_settings_debugging() -> None:
    # Any value is refused, so that this does not depend on which ones Pydantic accepts.
    if os.environ.get(SETTINGS_DEBUG_VARIABLE):
        raise ConfigurationError(f"unset {SETTINGS_DEBUG_VARIABLE}: it logs raw settings")


def load_settings(
    config_file: Path, env_file: Path | None = None, *, environment: bool = True
) -> Settings:
    """Load settings from ``config_file``, the environment and an optional ``env_file``.

    Without ``environment``, only the file and the defaults count.

    Raises ``FileNotFoundError`` without a configuration file, and
    ``ConfigurationError`` if any source is unreadable or invalid, or if
    Pydantic's debugging would log them.
    """
    _refuse_settings_debugging()
    if not config_file.is_file():
        raise FileNotFoundError(f"configuration file not found: {config_file}")
    try:
        return _read_settings(config_file, env_file, environment)
    except ConfigurationError:
        raise
    except (ValueError, OSError) as err:
        message = _describe(err)
        problems = _list_problems(err) if isinstance(err, ValidationError) else ()
    # Raised here, not in the handler, so that the original error is not attached:
    # it holds the rejected values.
    raise ConfigurationError(message, problems)


@dataclass(frozen=True, slots=True)
class SettingsSource:
    """Everything that the settings of a process come from."""

    config_file: Path
    env_file: Path | None = None
    # The options of the command line, which win over everything else.
    host: str | None = None
    port: int | None = None

    def load(self, config_file: Path | None = None) -> Settings:
        """Load the settings as a start would, optionally from a copy of the file."""
        settings = load_settings(config_file or self.config_file, self.env_file)
        options = {"host": self.host, "port": self.port}
        changes = {name: value for name, value in options.items() if value is not None}
        if not changes:
            return settings
        backend = settings.backend.model_copy(update=changes)
        return settings.model_copy(update={"backend": backend})


def read_variables(env_file: Path | None) -> dict[str, tuple[str, str]]:
    """Return the variables that set settings, by their name in lower case.

    Each has the name of its source and its content, which must not be shown.
    """
    sources = ((".env", _read_dotenv(env_file)), ("environment", os.environ))
    return {
        name.lower(): (source, value or "")
        for source, variables in sources  # The later one wins.
        for name, value in variables.items()
        if name.upper().startswith(ENV_PREFIX)
    }


def is_key_available(name: str, env_file: Path | None) -> bool:
    """Whether the variable ``name`` holds anything. Says nothing about its validity."""
    return bool(_read_variable(name, env_file))


def resolve_api_key(
    profile: InferenceProfile | LangSmithConfig, env_file: Path | None
) -> SecretStr | None:
    """Return the key that ``profile`` refers to, or ``None`` if it needs no key.

    Meant for activating a service, not for validating configuration. The
    process environment wins over ``env_file``, even with an empty value.
    """
    if profile.api_key_env is None:
        return None
    key = _read_variable(profile.api_key_env, env_file)
    # The variable is not named, in case a key was entered in place of its name.
    if not key:
        raise ConfigurationError("the variable named by api_key_env is missing or empty")
    if not is_usable_key(key):
        raise ConfigurationError(
            "the variable named by api_key_env must hold printable ASCII without spaces"
        )
    return key


def list_key_names(settings: Settings) -> set[str]:
    """Return the variables of all keys that ``settings`` name, used or not."""
    names = {profile.api_key_env for profile in settings.inference.profiles.values()}
    names.add(settings.observability.langsmith.api_key_env)
    return {name for name in names if name is not None}


def find_secrets(settings: Settings, env_file: Path | None) -> list[str]:
    """Return every key that the configuration names, used or not, to keep them out of files."""
    keys = [_read_variable(name, env_file) for name in list_key_names(settings)]
    return [key.get_secret_value() for key in keys if key]


def parse_mcp_config(content: bytes) -> McpConfig:
    """Read the content of ``mcp.toml``.

    Raises ``ConfigurationError``, whose message contains no configured values.
    """
    try:
        return McpConfig.model_validate(tomllib.loads(content.decode()))
    except ValueError as err:
        message = _describe(err)
        problems = _list_problems(err) if isinstance(err, ValidationError) else ()
    raise ConfigurationError(message, problems)


def create_mcp_server(values: Mapping[str, object]) -> McpServerConfig:
    """Check what somebody entered for one server. Raises ``ConfigurationError``, as above."""
    try:
        return McpServerConfig.model_validate(values)
    except ValidationError as err:
        message, problems = _describe(err), _list_problems(err)
    raise ConfigurationError(message, problems)


def read_mcp_keys(names: Iterable[str], env_file: Path | None) -> dict[str, SecretStr]:
    """Return the keys of MCP servers that ``env_file`` holds; empty ones are left out.

    Unlike ``resolve_api_key``, this never asks the environment of the process: a page chooses
    these names, and the environment may hold the keys of other programs. See ADR 0015.
    """
    variables = _read_dotenv(env_file)
    return {name: SecretStr(value) for name in names if (value := variables.get(name))}


def is_usable_key(key: SecretStr) -> bool:
    """HTTP libraries quote other characters in their errors, which would reveal the key."""
    return all("!" <= character <= "~" for character in key.get_secret_value())


def _read_settings(config_file: Path, env_file: Path | None, environment: bool) -> Settings:
    # The whole file is parsed, but only our own entries go further, so that
    # provider keys never reach Pydantic.
    # Its names are in lower case.
    entries = {
        name.lower(): value
        for name, value in _read_dotenv(env_file).items()
        if name.upper().startswith(ENV_PREFIX)
    }

    class FileSettings(Settings):
        model_config = SettingsConfigDict(toml_file=config_file)

        @classmethod
        def settings_customise_sources(
            cls,
            settings_cls: type[BaseSettings],
            init_settings: PydanticBaseSettingsSource,
            env_settings: PydanticBaseSettingsSource,
            dotenv_settings: PydanticBaseSettingsSource,
            file_secret_settings: PydanticBaseSettingsSource,
        ) -> tuple[PydanticBaseSettingsSource, ...]:
            if not environment:
                return (TomlConfigSettingsSource(settings_cls),)
            # Pydantic's source cannot turn interpolation off, so it reads no file
            # and is given the entries instead. "match_prefix" reports unknown names.
            literal = DotEnvSettingsSource(
                settings_cls, env_file=None, dotenv_filtering="match_prefix"
            )
            literal.env_vars = entries
            return init_settings, env_settings, literal, TomlConfigSettingsSource(settings_cls)

    return FileSettings()


def _read_dotenv(env_file: Path | None) -> dict[str, str | None]:
    """Read ``env_file`` literally, without changing the process environment."""
    if env_file is None:
        return {}
    try:
        return dotenv_values(env_file, interpolate=False)
    except (OSError, UnicodeDecodeError):
        pass  # Raised below, without the original error, which holds the file's content.
    raise ConfigurationError("the .env file cannot be read as UTF-8 text")


def _read_variable(name: str, env_file: Path | None) -> SecretStr | None:
    value = os.environ[name] if name in os.environ else _read_dotenv(env_file).get(name)
    return None if value is None else SecretStr(value)


def _describe(error: ValueError | OSError) -> str:
    """Describe ``error`` without any text that comes from the configuration."""
    if isinstance(error, ValidationError):
        return "; ".join(f"{location}: {reason}" for location, reason in _list_problems(error))
    if isinstance(error, tomllib.TOMLDecodeError):
        position = re.search(r"\(at (line \d+, column \d+|end of document)\)$", str(error))
        return f"invalid TOML at {position[1]}" if position else "invalid TOML"
    if isinstance(error, SettingsError):
        return f"a {ENV_PREFIX}* variable contains invalid JSON"
    if isinstance(error, OSError | UnicodeDecodeError):
        return "the configuration file cannot be read as UTF-8 text"
    return "the configuration cannot be interpreted"


def _list_problems(error: ValidationError) -> tuple[tuple[str, str], ...]:
    return tuple(
        (
            _describe_location(detail["loc"]),
            _describe_reason(detail["type"], detail.get("ctx", {}).get("error")),
        )
        for detail in error.errors(include_url=False, include_input=False)
    )


def _describe_location(location: tuple[int | str, ...]) -> str:
    """Join the parts of ``location``, hiding names that are not ours.

    Profile names and unknown fields are typed by users, who may have entered
    a key in the wrong place.
    """
    models = (Settings, *_ConfigModel.__subclasses__())
    known = {name for model in models for name in model.model_fields}
    known.add("[key]")  # Pydantic's marker for an invalid name in a table.
    parts = [str(part) if isinstance(part, int) or part in known else "<name>" for part in location]
    return ".".join(parts) or "settings"


def _describe_reason(error_type: str, cause: object) -> str:
    # Pydantic's messages may quote the value; its error types never do.
    return str(cause) if isinstance(cause, _RuleError) else error_type
