"""Typed application configuration.

Values come from, in order of precedence: explicit arguments, ``NEXUS_*``
environment variables (nested with ``__``) and a TOML file.
"""

from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    StringConstraints,
    model_validator,
)
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

DEFAULT_CONFIG_FILE = Path("config/nexus.toml")

DeviceId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]*$", max_length=64)]
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Port = Annotated[int, Field(ge=1, le=65535)]
Seconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class _ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BackendConfig(_ConfigModel):
    """HTTP server binding and static frontend location."""

    host: NonEmptyStr = "127.0.0.1"
    port: Port = 8000
    frontend_dir: Path = Path("frontend")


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
            raise ValueError("max_delay must not be smaller than initial_delay")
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


class Settings(BaseSettings):
    """Root configuration."""

    model_config = SettingsConfigDict(
        env_prefix="NEXUS_",
        env_nested_delimiter="__",
        extra="forbid",
        frozen=True,
    )

    app_name: NonEmptyStr = "Hic Svnt Nexus"
    app_version: NonEmptyStr = Field(default_factory=lambda: version("hic-svnt-nexus"))
    backend: BackendConfig = BackendConfig()
    assistant: AssistantConfig = AssistantConfig()
    devices: tuple[DeviceConfig, ...] = ()

    @model_validator(mode="after")
    def _check_unique_device_ids(self) -> Self:
        ids = [device.id for device in self.devices]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate device ids: {', '.join(duplicates)}")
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
        return init_settings, env_settings, TomlConfigSettingsSource(settings_cls)


def load_settings(config_file: Path) -> Settings:
    """Load settings from ``config_file`` and the environment."""
    if not config_file.is_file():
        raise FileNotFoundError(f"configuration file not found: {config_file}")

    class FileSettings(Settings):
        model_config = SettingsConfigDict(toml_file=config_file)

    return FileSettings()
