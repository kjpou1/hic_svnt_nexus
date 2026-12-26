"""Application health."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from hic_svnt_nexus.backend.dependencies import RuntimeDependency
from hic_svnt_nexus.devices.base import DeviceState

router = APIRouter(tags=["health"])


class DeviceCounts(BaseModel):
    """Connectivity summary; does not influence application health."""

    configured: int
    connected: int


class HealthResponse(BaseModel):
    status: Literal["ok"]
    name: str
    version: str
    started_at: datetime | None
    devices: DeviceCounts


@router.get("/health")
async def get_health(runtime: RuntimeDependency) -> HealthResponse:
    """Report that the backend is serving, regardless of device connectivity."""
    statuses = runtime.devices.statuses()
    return HealthResponse(
        status="ok",
        name=runtime.settings.app_name,
        version=runtime.settings.app_version,
        started_at=runtime.started_at,
        devices=DeviceCounts(
            configured=len(statuses),
            connected=sum(s.state is DeviceState.CONNECTED for s in statuses),
        ),
    )
