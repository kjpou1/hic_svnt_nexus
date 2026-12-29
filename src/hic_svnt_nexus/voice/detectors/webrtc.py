"""WebRTC VAD. Needs the optional dependency ``vad-webrtc``."""

import webrtcvad

from hic_svnt_nexus.core.audio import SPEECH_FORMAT


class WebRtcDetector:
    """Implements ``VoiceActivityDetector``. It takes many noises for speech."""

    def __init__(self, mode: int) -> None:
        self._vad = webrtcvad.Vad(mode)

    @property
    def frame_ms(self) -> int:
        return 20

    def is_speech(self, frame: bytes) -> bool:
        return self._vad.is_speech(frame, SPEECH_FORMAT.rate)
