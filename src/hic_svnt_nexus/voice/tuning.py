"""The settings of voice that may change while Nexus runs."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from hic_svnt_nexus.voice.endpointing import LISTENING_LIMITS, ListeningLimits
from hic_svnt_nexus.voice.vad import DetectorFactory


@dataclass(frozen=True, slots=True)
class VoiceTuning:
    """One consistent set of values. It is never changed, only replaced by another one.

    A voice turn or an experiment takes it once and keeps it until its end, so it never
    mixes old and new values.
    """

    # None without a configured detector.
    create_detector: DetectorFactory | None
    languages: frozenset[str]
    limits: ListeningLimits = LISTENING_LIMITS
    min_language_probability: float = 0.0
    # Counts the reloads since Nexus was started, beginning with 1.
    revision: int = 1
    # The same values under the names of the settings, for logs and results.
    values: Mapping[str, object] = field(default_factory=dict[str, object])

    def describe(self) -> dict[str, object]:
        """Return what a result needs, so that it can be repeated. It holds no text of users."""
        return {"revision": self.revision, **self.values}
