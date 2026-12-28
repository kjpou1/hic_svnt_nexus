"""The latest events of each device, in memory. No audio, and nothing that was said."""

from collections import deque
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from hic_svnt_nexus.core.events import DeviceEvent
from hic_svnt_nexus.voice.models import VoiceTurnRecord

MAX_EVENTS = 200


@dataclass(frozen=True, slots=True)
class PastEvent:
    # When it was noted here, which is directly after it happened.
    at: datetime
    # The name of the event's class, or "VoiceTurnEnded".
    type: str
    details: dict[str, object]


class DeviceHistory:
    """Answers what a device just did. It has one subscriber, as the log has."""

    def __init__(self, device_ids: Iterable[str]) -> None:
        self._events = {device_id: deque[PastEvent](maxlen=MAX_EVENTS) for device_id in device_ids}

    def add(self, event: DeviceEvent) -> None:
        details = asdict(event)
        self._add(details.pop("device_id"), type(event).__name__, details)

    def add_turn(self, record: VoiceTurnRecord) -> None:
        """Note the end of a turn; a ``VoiceTurnObserver``."""
        details: dict[str, object] = {
            "turn_id": record.turn_id,
            "outcome": record.outcome,
            "reason": record.failure,
        }
        self._add(record.device_id, "VoiceTurnEnded", details)

    def latest(self, device_id: str) -> list[PastEvent] | None:
        """Return the events, latest first, or ``None`` for an unknown device."""
        events = self._events.get(device_id)
        return None if events is None else list(reversed(events))

    def _add(self, device_id: str, name: str, details: dict[str, object]) -> None:
        if (events := self._events.get(device_id)) is not None:
            events.append(PastEvent(datetime.now(UTC), name, details))
