"""What each speech adapter sends, and which answers it accepts."""

import base64
import io
import json
import math
import wave
from email import message_from_bytes

import httpx
import pytest
from fixtures.ollama import Body
from fixtures.speech import (
    RECORDING,
    REPLY,
    STT,
    TRANSCRIPT,
    TTS,
    TTS_HEADERS,
    VOICE,
    VOICES,
    SpeechHttp,
    answer,
    floats,
    samples,
)

from hic_svnt_nexus.inference.tts.qwen import (
    MAX_REFERENCE_AUDIO_BYTES,
    MAX_REFERENCE_TEXT_CHARACTERS,
    QwenSynthesizer,
    ReferenceVoice,
    Voices,
)
from hic_svnt_nexus.voice.speech import SpeechError, SpeechToText, TextToSpeech, Transcript

# Speech to text


async def transcribe(*chunks: bytes) -> Transcript:
    stt: SpeechToText = SpeechHttp(STT, Body(*chunks)).adapter.stt
    return await stt.transcribe(RECORDING)


async def test_recording_is_sent_as_wav() -> None:
    service = SpeechHttp(STT)
    await service.adapter.stt.transcribe(RECORDING)
    (request,) = service.requests
    assert request.method == "POST"
    assert str(request.url) == "http://localhost:1/v1/audio/transcriptions"
    head = b"Content-Type: " + request.headers["Content-Type"].encode() + b"\r\n\r\n"
    parts = {
        part.get_param("name", header="Content-Disposition"): part
        for part in message_from_bytes(head + request.content).walk()
        if not part.is_multipart()
    }
    assert set(parts) == {"file", "response_format"}
    assert parts["response_format"].get_payload(decode=True) == b"json"
    assert parts["file"].get_filename() == "speech.wav"
    assert parts["file"].get_content_type() == "audio/wav"
    # The email parser changes line ends within binary data, so the file is cut out.
    start = request.content.index(b"RIFF")
    with wave.open(io.BytesIO(request.content[start:])) as file:
        assert file.getparams()[:4] == (1, 2, 16_000, len(RECORDING) // 2)
        assert file.readframes(file.getnframes()) == RECORDING


async def test_transcript() -> None:
    for probability in (0.5, 1, None):
        data = answer(text=TRANSCRIPT, language="it", language_probability=probability)
        assert await transcribe(data) == Transcript(TRANSCRIPT, "it", probability)
    data = answer(text=f"  {TRANSCRIPT}\n", language="it")
    assert await transcribe(*(data[i : i + 1] for i in range(len(data)))) == Transcript(
        TRANSCRIPT, "it"
    )


async def test_language_probabilities() -> None:
    data = answer(all_language_probs=[["it", 0.9], ["en", 0.1], ["haw", 0]])
    transcript = await transcribe(data)
    assert transcript.language_probabilities == {"it": 0.9, "en": 0.1, "haw": 0}


@pytest.mark.parametrize("pairs", [None, []])
async def test_services_may_give_no_language_probabilities(
    pairs: object, caplog: pytest.LogCaptureFixture
) -> None:
    for data in (answer(), answer(all_language_probs=pairs)):
        assert (await transcribe(data)).language_probabilities is None
    assert "unusable" not in caplog.text


@pytest.mark.parametrize(
    "pairs",
    [
        "s3cret",
        {"en": 0.9},
        ["en", 0.9],
        [["en"]],
        [["en", 0.9, 1]],
        [["s3cret", 0.9]],
        [[1, 0.9]],
        [["en", "0.9"]],
        [["en", True]],
        [["en", None]],
        [["en", 1.1]],
        [["en", -0.1]],
        [["en", 0.4], ["en", 0.5]],
        [["en", 0.9], ["it", 0.9]],
        [[f"{a}{b}", 0.0] for a in "abcdefgh" for b in "abcdefghijklmnopqrstuvwxyz"],
    ],
    ids=range(15),
)
async def test_unusable_language_probabilities_do_not_cost_the_transcript(
    pairs: object, caplog: pytest.LogCaptureFixture
) -> None:
    data = answer(text=TRANSCRIPT, language_probability=0.9, all_language_probs=pairs)
    transcript = await transcribe(data)
    assert (transcript.text, transcript.language_probability) == (TRANSCRIPT, 0.9)
    assert transcript.language_probabilities is None
    assert "unusable" in caplog.text
    assert "s3cret" not in caplog.text


async def test_nothing_understood_is_a_result() -> None:
    assert (await transcribe(answer(text=" "))).text == ""


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not json",
        b"[]",
        answer() + b"{}",
        answer(text=None),
        answer(text=["a"]),
        answer(text="a\ud800"),
        answer(text="a" * 4001),
        answer(language=None),
        answer(language=""),
        answer(language="English"),
        b'{"text": "a"}',
        b'{"language": "en"}',
        b'{"text": "a", "text": "b", "language": "en"}',
        b'{"text": "a", "language": "en", "probability": NaN}',
        b'{"text": "a", "language": "en", "language_probability": 1.5}',
        b'{"text": "a", "language": "en", "language_probability": true}',
        b'{"text": "a", "language": "en", "language_probability": "0.9"}',
        '{"text": "è", "language": "en"}'.encode("latin-1"),
    ],
    ids=range(19),
)
async def test_invalid_transcript(data: bytes) -> None:
    with pytest.raises(SpeechError) as caught:
        await transcribe(data)
    assert caught.value.code == "invalid_response"
    assert caught.value.__context__ is None


async def test_size_of_an_answer_is_limited() -> None:
    data = answer()
    filled = data + b" " * (64 * 1024 - len(data))
    assert (await transcribe(filled)).text == TRANSCRIPT
    service = SpeechHttp(STT, Body(filled, b" ", b" "))
    with pytest.raises(SpeechError) as caught:
        await service.adapter.stt.transcribe(RECORDING)
    assert caught.value.code == "invalid_response"
    assert service.body.sent == 2
    assert service.body.closed


# Text to speech


async def synthesize(*chunks: bytes, headers: dict[str, str] | None = None) -> list[bytes]:
    tts: TextToSpeech = SpeechHttp(TTS, Body(*chunks), headers=headers).adapter.tts
    return [piece async for piece in tts.synthesize(REPLY, "it")]


async def test_request_for_a_reply() -> None:
    service = SpeechHttp(TTS)
    await service.adapter.use()
    (request,) = service.requests
    assert request.method == "POST"
    assert str(request.url) == "http://localhost:1/stream"
    content = json.loads(request.content)
    assert content.pop("audio_base64").startswith("djBpY2UtYXVk")
    assert content == {
        "text": REPLY,
        "language": "en",
        "reference_text": VOICE.text,
        "streaming_interval": 0.5,
    }


async def test_language_of_the_reply_selects_the_voice() -> None:
    """No language is special, and one without a voice of its own gets the default."""
    service = SpeechHttp(TTS)
    voices = Voices(
        ReferenceVoice(b"default", "Default words.", "one"),
        {"pt": ReferenceVoice(b"portuguese", "Palavras.", "two")},
    )
    tts = QwenSynthesizer(service.client, "http://localhost:1", 5, voices)
    for language in ("pt", "it", "pt"):
        assert [piece async for piece in tts.synthesize(REPLY, language)]
    sent = [json.loads(request.content) for request in service.requests]
    assert [
        (content["language"], base64.b64decode(content["audio_base64"]), content["reference_text"])
        for content in sent
    ] == [
        ("pt", b"portuguese", "Palavras."),
        ("it", b"default", "Default words."),
        ("pt", b"portuguese", "Palavras."),
    ]
    assert [tts.voice_for(language) for language in ("pt", "it")] == ["two", "one"]


async def test_seed_is_sent_if_there_is_one() -> None:
    service = SpeechHttp(TTS)
    tts = QwenSynthesizer(service.client, "http://localhost:1/", 5, VOICES, seed=1)
    assert [piece async for piece in tts.synthesize(REPLY, "en")]
    assert json.loads(service.requests[0].content)["seed"] == 1
    assert str(service.requests[0].url) == "http://localhost:1/stream"


@pytest.mark.parametrize("seed", [0, -1, 1001])
def test_seed_that_the_service_would_refuse(seed: int) -> None:
    with pytest.raises(ValueError, match="seed"):
        QwenSynthesizer(httpx.AsyncClient(), "http://localhost:1", 5, VOICES, seed)


async def test_samples_are_converted_and_limited() -> None:
    values = (0.0, 1.0, -1.0, 0.5, -0.5, 1.5, -7.0, 1e-9)
    (pcm,) = await synthesize(floats(*values))
    assert samples(pcm) == (0, 32767, -32767, 16384, -16384, 32767, -32767, 0)


async def test_samples_may_be_divided_anywhere() -> None:
    data = floats(0.25, -0.25, 1.0)
    whole = b"".join(await synthesize(data))
    for first in range(len(data) + 1):
        for second in range(first, len(data) + 1):
            pieces = await synthesize(data[:first], data[first:second], data[second:])
            assert b"".join(pieces) == whole
            assert all(piece and len(piece) % 2 == 0 for piece in pieces)
    assert b"".join(await synthesize(*(data[i : i + 1] for i in range(len(data))))) == whole


@pytest.mark.parametrize("extra", [1, 2, 3])
async def test_incomplete_last_sample(extra: int) -> None:
    with pytest.raises(SpeechError) as caught:
        await synthesize(floats(0.5), floats(0.5)[:extra])
    assert caught.value.code == "invalid_response"


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
async def test_value_that_is_not_finite(value: float) -> None:
    service = SpeechHttp(TTS, Body(floats(0.5, value, 0.5), floats(0.5)))
    with pytest.raises(SpeechError) as caught:
        await service.adapter.use()
    assert caught.value.code == "invalid_response"
    assert caught.value.__context__ is None
    assert service.body.sent == 1
    assert service.body.closed


@pytest.mark.parametrize("name", TTS_HEADERS)
@pytest.mark.parametrize("value", ["", "2"])
async def test_other_formats_are_refused(name: str, value: str) -> None:
    with pytest.raises(SpeechError) as caught:
        await synthesize(floats(0.5), headers={name: value})
    assert caught.value.code == "invalid_response"


# The reference voice


def test_bounds_of_the_reference_voice() -> None:
    ReferenceVoice(bytes(MAX_REFERENCE_AUDIO_BYTES), "a" * MAX_REFERENCE_TEXT_CHARACTERS)
    # What the service accepts.
    assert (MAX_REFERENCE_AUDIO_BYTES + 2) // 3 * 4 <= 10_000_000


@pytest.mark.parametrize(
    ("audio", "text", "name"),
    [
        (b"", "mark", "reference_audio"),
        (bytes(MAX_REFERENCE_AUDIO_BYTES + 1), "mark", "reference_audio"),
        (b"mark", " \n", "reference_text"),
        (b"mark", "mark" + "a" * MAX_REFERENCE_TEXT_CHARACTERS, "reference_text"),
    ],
)
def test_invalid_reference_voice(audio: bytes, text: str, name: str) -> None:
    with pytest.raises(ValueError, match=name) as caught:
        ReferenceVoice(audio, text)
    assert "mark" not in str(caught.value)


def test_reference_voice_is_not_shown() -> None:
    assert "mark" not in repr(VOICE)


# Volume

GAIN: dict[str, object] = {"name": "output_gain_db", "default": 0.0, "min": -20.0, "max": 12.0}
SUPPORTED = {"parameters": [{"name": "text", "min": None, "max": None}, GAIN]}


class GainService:
    """A synthesis service with these capabilities, or an error status instead."""

    def __init__(self, capabilities: object, status: int = 200) -> None:
        self.capabilities, self.status = capabilities, status
        self.asked = 0
        self.sent: list[dict[str, object]] = []
        voice = ReferenceVoice(b"italian", "Parole.", "two", gain_db=7)
        self.client = httpx.AsyncClient(transport=httpx.MockTransport(self._handle))
        self.tts = QwenSynthesizer(
            self.client, "http://localhost:1", 5, Voices(VOICE, {"it": voice})
        )

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/capabilities":
            self.asked += 1
            content = json.dumps(self.capabilities).encode()
            return httpx.Response(self.status, stream=Body(content))
        self.sent.append(json.loads(request.content))
        return httpx.Response(200, stream=Body(*TTS.good), headers=TTS_HEADERS)

    async def speak(self, language: str) -> list[bytes]:
        return [piece async for piece in self.tts.synthesize(REPLY, language)]


async def test_supported_volume_is_sent_with_the_unchanged_recording() -> None:
    service = GainService(SUPPORTED)
    await service.tts.prepare()
    for language in ("it", "en", "it"):
        assert await service.speak(language)
    italian, english, _ = service.sent
    assert italian["output_gain_db"] == 7
    assert base64.b64decode(str(italian["audio_base64"])) == b"italian"
    assert "output_gain_db" not in english
    assert service.asked == 1  # The answer is kept.


@pytest.mark.parametrize(
    ("capabilities", "status"),
    [
        ({"parameters": [{"name": "text"}]}, 200),
        ({}, 404),
        ([], 200),
        ({"parameters": [GAIN | {"max": 6.0}]}, 200),
    ],
)
async def test_unsupported_volume_is_found_before_anything_is_synthesized(
    capabilities: object, status: int
) -> None:
    service = GainService(capabilities, status)
    with pytest.raises(SpeechError, match="gain_unsupported"):
        await service.tts.prepare()
    with pytest.raises(SpeechError, match="gain_unsupported"):
        await service.speak("it")
    assert service.sent == []
    # A voice without a volume needs nothing.
    assert await service.speak("en")


@pytest.mark.parametrize(("status", "code"), [(500, "service_error"), (302, "service_error")])
async def test_unknown_capabilities_are_asked_for_again(status: int, code: str) -> None:
    service = GainService(SUPPORTED, status)
    with pytest.raises(SpeechError, match=code):
        await service.tts.prepare()
    service.status = 200
    assert await service.speak("it")
    assert service.asked == 2


async def test_unreachable_service_has_unknown_capabilities() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    tts = QwenSynthesizer(client, "http://localhost:1", 5, VOICES)
    with pytest.raises(SpeechError, match="unavailable"):
        await tts.prepare()


async def test_voices_are_replaced_between_replies() -> None:
    service = GainService(SUPPORTED)
    new = ReferenceVoice(b"new", "Nuove parole.", "three", gain_db=2)
    reply = service.tts.synthesize(REPLY, "it")
    first = await anext(reply)
    service.tts.use(Voices(VOICE, {"it": new}))
    # The reply that has begun goes on, and still takes the only place.
    with pytest.raises(SpeechError, match="busy"):
        await service.speak("it")
    assert first + b"".join([piece async for piece in reply])
    assert await service.speak("it")
    assert [content["output_gain_db"] for content in service.sent] == [7, 2]
    assert base64.b64decode(str(service.sent[1]["audio_base64"])) == b"new"
    assert service.tts.voice_for("it") == "three"
