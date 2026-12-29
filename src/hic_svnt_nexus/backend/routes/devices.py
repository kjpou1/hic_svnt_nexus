"""Device status, served from runtime state."""

from datetime import datetime
from typing import Self

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict

from hic_svnt_nexus.backend.dependencies import RuntimeDependency, require_this_computer
from hic_svnt_nexus.devices.base import DeviceState, DeviceStatus
from hic_svnt_nexus.observability.devices import PastEvent

router = APIRouter(prefix="/devices", tags=["devices"])


class _FromAttributes(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CapabilitiesResponse(_FromAttributes):
    """Capabilities as reported by the device; null where not reported."""

    name: str
    description: str | None
    version: str | None
    wake_words: list[str] | None
    max_active_wake_words: int | None
    has_vad: bool | None
    supports_trigger: bool | None


class AudioFormatResponse(_FromAttributes):
    rate: int
    width: int
    channels: int


class AudioResponse(_FromAttributes):
    """Audio observed from the device, separate from its connectivity."""

    capturing: bool
    pipeline_requests: int
    last_pipeline_request: datetime | None
    captures_with_audio: int
    last_format: AudioFormatResponse | None
    last_capture_seconds: float | None


class DeviceResponse(BaseModel):
    id: str
    name: str
    protocol: str
    host: str
    port: int
    state: DeviceState
    capabilities: CapabilitiesResponse | None
    """Last known capabilities; null until the device first connects."""
    last_communication: datetime | None
    last_error: str | None
    last_error_at: datetime | None
    audio: AudioResponse
    borrowed: bool
    """Whether an experiment of the Lab has the device for itself."""

    @classmethod
    def from_status(cls, status: DeviceStatus) -> Self:
        config = status.config
        return cls(
            id=config.id,
            name=config.name,
            protocol=config.protocol,
            host=config.host,
            port=config.port,
            state=status.state,
            capabilities=(
                CapabilitiesResponse.model_validate(status.capabilities)
                if status.capabilities
                else None
            ),
            last_communication=status.last_communication,
            last_error=status.last_error,
            last_error_at=status.last_error_at,
            audio=AudioResponse.model_validate(status.audio),
            borrowed=status.borrowed,
        )


@router.get("")
async def list_devices(runtime: RuntimeDependency) -> list[DeviceResponse]:
    """Return the current status of every configured device."""
    return [DeviceResponse.from_status(status) for status in runtime.devices.statuses()]


@router.get("/{device_id}", responses={404: {"description": "Unknown device"}})
async def get_device(device_id: str, runtime: RuntimeDependency) -> DeviceResponse:
    """Return the current status of one device."""
    status = runtime.devices.status(device_id)
    if status is None:
        raise HTTPException(status_code=404, detail=f"unknown device: {device_id}")
    return DeviceResponse.from_status(status)


# They show when somebody speaks with Nexus, so they stay on this computer.
@router.get(
    "/{device_id}/events",
    dependencies=[Depends(require_this_computer)],
    responses={403: {"description": "Not requested from this computer"}, 404: {}},
)
async def list_device_events(
    device_id: str, runtime: RuntimeDependency, response: Response
) -> list[PastEvent]:
    """Return the latest events of a device since Nexus was started, latest first."""
    events = runtime.device_history.latest(device_id)
    if events is None:
        raise HTTPException(status_code=404, detail=f"unknown device: {device_id}")
    response.headers["Cache-Control"] = "no-store"
    return events
