"""The sound that says: you were heard, but there will be no answer.

It is calculated here, so it also works when speech synthesis is what failed, and it needs
no language.
"""

import array
import math
import sys

from hic_svnt_nexus.core.audio import AudioFormat

TONE_FORMAT = AudioFormat(rate=24_000, width=2, channels=1)
"""The format of synthesized replies, which the device is known to play."""

# Falling, so that it does not sound like a confirmation.
_NOTES_HZ = (440.0, 330.0)
_NOTE_SECONDS = 0.22
# Of the loudest possible level.
_LEVEL = 0.15
# Without it, the beginning and the end of a note would click.
_FADE_SECONDS = 0.02


def _create() -> bytes:
    samples = array.array("h")
    count = round(_NOTE_SECONDS * TONE_FORMAT.rate)
    fade = _FADE_SECONDS * TONE_FORMAT.rate
    for frequency in _NOTES_HZ:
        for position in range(count):
            volume = _LEVEL * min(1.0, position / fade, (count - 1 - position) / fade)
            angle = 2 * math.pi * frequency * position / TONE_FORMAT.rate
            samples.append(round(32767 * volume * math.sin(angle)))
    if sys.byteorder == "big":
        samples.byteswap()
    return samples.tobytes()


FAILURE_TONE = _create()
