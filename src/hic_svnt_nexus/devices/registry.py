"""Lookup of device sessions by identifier."""

from collections.abc import Iterator

from hic_svnt_nexus.devices.base import DeviceSession


class DeviceRegistry:
    """Holds one session per device, in registration order."""

    def __init__(self) -> None:
        self._sessions: dict[str, DeviceSession] = {}

    def register(self, session: DeviceSession) -> None:
        if session.device_id in self._sessions:
            raise ValueError(f"device already registered: {session.device_id}")
        self._sessions[session.device_id] = session

    def get(self, device_id: str) -> DeviceSession | None:
        return self._sessions.get(device_id)

    def __iter__(self) -> Iterator[DeviceSession]:
        return iter(self._sessions.values())
