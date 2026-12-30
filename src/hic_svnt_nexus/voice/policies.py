"""Which voice speaks the answers of a skill. The harness and the skills know nothing of it."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal

from hic_svnt_nexus.harness.policies import Choose, choose_randomly

VoiceMode = Literal["default", "fixed", "random"]


@dataclass(frozen=True, slots=True)
class VoicePolicy:
    """The approved voices of one skill."""

    mode: VoiceMode = "default"
    # By the language that they speak, and only for languages the skill may answer in.
    voices: Mapping[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])

    def select(self, language: str, choose: Choose = choose_randomly) -> str | None:
        """Return the name of a voice for ``language``, or ``None`` for its default voice.

        No voice is approved for an unexpected language, such as that of a phrase in a
        language that is turned off. The default voice is right for it, and any other
        voice of the skill would be wrong.
        """
        approved = self.voices.get(language, ())
        if self.mode == "default" or not approved:
            return None
        return choose(approved) if self.mode == "random" else approved[0]


type VoicePolicies = Callable[[str], VoicePolicy]
"""Returns the current policy of a skill, by its name."""


def speak_with_default_voices(_: str) -> VoicePolicy:
    return VoicePolicy()
