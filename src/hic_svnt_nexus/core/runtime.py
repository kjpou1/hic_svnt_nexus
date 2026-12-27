"""Application runtime: owns components and their lifecycle."""

import logging
from datetime import UTC, datetime

from hic_svnt_nexus.core.config import Settings
from hic_svnt_nexus.core.events import EventBus
from hic_svnt_nexus.core.supervisor import TaskSupervisor
from hic_svnt_nexus.devices.manager import DeviceManager
from hic_svnt_nexus.harness.engine import AgentEngine
from hic_svnt_nexus.harness.router import PhraseRouter
from hic_svnt_nexus.memory.conversations import InMemoryConversationStore
from hic_svnt_nexus.skills.datetime.phrases import PHRASES
from hic_svnt_nexus.skills.datetime.skill import DateTimeSkill
from hic_svnt_nexus.skills.registry import SkillRegistry

_LOGGER = logging.getLogger(__name__)


class InferenceActivationError(RuntimeError):
    """Inference is enabled but cannot be provided."""


class NexusRuntime:
    """Coordinates startup and shutdown of all long-lived components."""

    def __init__(self, settings: Settings) -> None:
        # Every entry point needs a runtime, so none can bypass this. Checked before
        # anything is created, and before any credential would be needed.
        if settings.inference.enabled:
            raise InferenceActivationError(
                "inference is enabled, but no inference adapter is implemented yet; "
                "set inference.enabled to false"
            )
        self.settings = settings
        self.events = EventBus()
        self._supervisor = TaskSupervisor()
        self.devices = DeviceManager(settings.devices, self.events, self._supervisor)
        assistant = settings.assistant
        self.conversations = InMemoryConversationStore(
            max_conversations=assistant.max_conversations, max_turns=assistant.max_turns
        )
        self.agent = AgentEngine(
            PhraseRouter(PHRASES),
            SkillRegistry([DateTimeSkill(assistant.timezone)]),
            self.conversations,
            step_timeout=assistant.step_timeout,
            max_text_length=assistant.max_message_length,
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
        self._started_at = datetime.now(UTC)
        self._supervisor.start("event-log", self._log_events)
        self.devices.start()
        _LOGGER.info("Runtime started with %d device(s)", len(self.settings.devices))

    async def stop(self) -> None:
        """Cancel all tasks and wait for connections to close."""
        await self._supervisor.stop()
        self._started_at = None
        _LOGGER.info("Runtime stopped")

    async def _log_events(self) -> None:
        with self.events.subscribe() as queue:
            while True:
                _LOGGER.info("%s", await queue.get())
