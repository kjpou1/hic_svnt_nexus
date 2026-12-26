"""Creation and lifecycle of device sessions."""

from collections.abc import Iterable

from hic_svnt_nexus.core.config import DeviceConfig
from hic_svnt_nexus.core.events import EventBus
from hic_svnt_nexus.core.supervisor import TaskSupervisor
from hic_svnt_nexus.devices.base import DeviceStatus
from hic_svnt_nexus.devices.registry import DeviceRegistry
from hic_svnt_nexus.devices.wyoming.session import WyomingSession


class DeviceManager:
    """Runs one independent, supervised session per configured device."""

    def __init__(
        self, configs: Iterable[DeviceConfig], events: EventBus, supervisor: TaskSupervisor
    ) -> None:
        self._supervisor = supervisor
        self._registry = DeviceRegistry()
        for config in configs:
            # Wyoming is the only protocol the configuration accepts so far.
            self._registry.register(WyomingSession(config, events))

    def start(self) -> None:
        """Start all sessions; the supervisor stops them."""
        for session in self._registry:
            self._supervisor.start(f"device:{session.device_id}", session.run)

    def statuses(self) -> list[DeviceStatus]:
        """Return a snapshot of every device."""
        return [session.status() for session in self._registry]

    def status(self, device_id: str) -> DeviceStatus | None:
        """Return a snapshot of one device, or ``None`` if unknown."""
        session = self._registry.get(device_id)
        return session.status() if session else None
