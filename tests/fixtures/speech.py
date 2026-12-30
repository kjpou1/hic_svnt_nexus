"""Scripted speech services. No network is used, and no real speech."""

import json
import struct
from collections.abc import Callable
from contextlib import aclosing
from dataclasses import dataclass

import httpx
from fixtures.ollama import Body, Step

from hic_svnt_nexus.inference.stt.whisper import WhisperTranscriber
from hic_svnt_nexus.inference.tts.qwen import QwenSynthesizer, ReferenceVoice, Voices

# Each may appear in a request or an answer, and nowhere else.
RECORDING = b"rec-0rd1ng-mark" * 400
TRANSCRIPT = "tr4nscript mark"
REPLY = "r3ply mark"
VOICE = ReferenceVoice(b"v0ice-aud1o-mark" * 40, "v0ice w0rds mark")
VOICES = Voices(VOICE)
TTS_HEADERS = {"X-Audio-Format": "pcm_f32le", "X-Sample-Rate": "24000", "X-Audio-Channels": "1"}

type Transport = Callable[[httpx.Request], httpx.Response]


def floats(*values: float) -> bytes:
    return struct.pack(f"<{len(values)}f", *values)


def samples(pcm: bytes) -> tuple[int, ...]:
    return struct.unpack(f"<{len(pcm) // 2}h", pcm)


def answer(**fields: object) -> bytes:
    return json.dumps({"text": TRANSCRIPT, "language": "en"} | fields).encode()


@dataclass(frozen=True)
class Kind:
    """One adapter, used in the same way as the other."""

    name: str
    good: tuple[bytes, ...]
    headers: dict[str, str]

    def build(self, client: httpx.AsyncClient, timeout: float = 10.0) -> "Adapter":
        return Adapter(self, client, timeout)


STT = Kind("stt", (answer(),), {})
TTS = Kind("tts", (floats(0.5), floats(-0.5)), TTS_HEADERS)
KINDS = [STT, TTS]


class Adapter:
    def __init__(self, kind: Kind, client: httpx.AsyncClient, timeout: float) -> None:
        self.stt = WhisperTranscriber(client, "http://localhost:1", timeout)
        self.tts = QwenSynthesizer(client, "http://localhost:1", timeout, VOICES)
        self._kind = kind

    async def use(self) -> object:
        """Run one exchange to its end."""
        if self._kind is STT:
            return await self.stt.transcribe(RECORDING)
        async with aclosing(self.tts.synthesize(REPLY, "en")) as pieces:
            return b"".join([piece async for piece in pieces])


class SpeechHttp:
    """Answers every request with the same response, and records the requests."""

    def __init__(
        self,
        kind: Kind,
        body: Body | None = None,
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.body = body or Body(*kind.good)
        self.requests: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(status, stream=self.body, headers=kind.headers | (headers or {}))

        # Following redirects by default, to show that the adapters do not depend on it.
        self.client = httpx.AsyncClient(
            transport=httpx.MockTransport(handle), follow_redirects=True, trust_env=False
        )
        self.adapter = kind.build(self.client)
        self.kind = kind

    def replace(self, *steps: Step) -> None:
        self.body = Body(*(steps or self.kind.good))
