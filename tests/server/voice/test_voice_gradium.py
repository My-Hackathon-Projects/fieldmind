import io
import json
import wave
from collections.abc import Callable

import av
import httpx
import numpy as np
import pytest

from server.voice.base import SAMPLE_RATE, UnusableRecordingError, VoiceError, wav_bytes
from server.voice.gradium import GradiumClient

KEY = "not-a-real-key"
VOICE_ID = "voice-everly"
TIMEOUT_S = 2.0
MAX_AUDIO_S = 3.0
WAV = b"RIFF\x24\x00\x00\x00WAVEfmt "
OPUS_RATE = 48000
TONE_HZ = 440
TONE_LEVEL = 8000
RECORDING = wav_bytes(np.zeros(SAMPLE_RATE, np.float32), SAMPLE_RATE)


def client(handler: Callable[[httpx.Request], httpx.Response]) -> GradiumClient:
    return GradiumClient(KEY, VOICE_ID, TIMEOUT_S, MAX_AUDIO_S,
                         transport=httpx.MockTransport(handler))


def ndjson(*messages: dict[str, object]) -> str:
    return "\n".join(json.dumps(m) for m in messages) + "\n"


def test_transcription_posts_wav_with_the_key_header_and_joins_text() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = ndjson({"type": "text", "text": "Pulled out of hole", "start_s": 0.1},
                      {"type": "end_text", "stop_s": 1.0},
                      {"type": "text", "text": "to the shoe.", "start_s": 1.1})
        return httpx.Response(200, text=body)

    transcript = client(handler).transcribe(RECORDING, ".wav")

    assert transcript.text == "Pulled out of hole to the shoe."
    request = seen[0]
    assert request.url.path == "/api/speech/asr"
    assert request.headers["x-api-key"] == KEY
    assert request.headers["content-type"] == "audio/wav"
    assert json.loads(request.url.params["json_config"]) == {"language": "en"}
    assert request.content == RECORDING


def test_speech_requests_wav_for_the_configured_voice() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=WAV, headers={"content-type": "audio/wav"})

    assert client(handler).speak("Circulated bottoms up.") == WAV
    assert seen[0].url.path == "/api/speech/tts"
    assert json.loads(seen[0].content) == {
        "text": "Circulated bottoms up.", "voice_id": VOICE_ID, "output_format": "wav",
        "only_audio": True}


def test_shorthand_is_sent_as_spoken_words() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=WAV, headers={"content-type": "audio/wav"})

    client(handler).speak("POOH at 1.50 sg")
    assert seen[0]["text"] == "pull out of hole at 1 point five zero specific gravity"


def test_a_rejected_key_is_reported_without_the_key() -> None:
    with pytest.raises(VoiceError, match="rejected the API key") as raised:
        client(lambda request: httpx.Response(401, text=f"bad key {KEY}")).speak("hi")
    assert KEY not in str(raised.value)


def test_a_server_error_body_is_redacted() -> None:
    body = f"error from server 1008: API key {KEY} is revoked or expired"
    with pytest.raises(VoiceError, match="HTTP 500") as raised:
        client(lambda request: httpx.Response(500, text=body)).transcribe(RECORDING, ".wav")
    assert KEY not in str(raised.value)
    assert "revoked or expired" in str(raised.value)


def test_a_timeout_is_a_voice_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    with pytest.raises(VoiceError, match="timed out"):
        client(handler).speak("hi")


def test_a_network_failure_is_a_voice_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host", request=request)

    with pytest.raises(VoiceError, match="not reachable"):
        client(handler).transcribe(RECORDING, ".wav")


def test_an_error_message_in_the_stream_is_a_voice_error() -> None:
    body = ndjson({"type": "error", "message": "worker crashed"})
    with pytest.raises(VoiceError, match="worker crashed"):
        client(lambda request: httpx.Response(200, text=body)).transcribe(RECORDING, ".wav")


def test_a_reply_that_is_not_wav_is_a_voice_error() -> None:
    reply = httpx.Response(200, json={"type": "error", "message": "nope"})
    with pytest.raises(VoiceError, match="not WAV"):
        client(lambda request: reply).speak("hi")


def test_an_empty_key_is_refused() -> None:
    with pytest.raises(ValueError, match="API key"):
        GradiumClient("", VOICE_ID, TIMEOUT_S, MAX_AUDIO_S)


def webm_tone() -> bytes:
    samples = (np.sin(np.linspace(0, TONE_HZ * 2 * np.pi, OPUS_RATE)) * TONE_LEVEL).astype("<i2")
    buffer = io.BytesIO()
    with av.open(buffer, "w", format="webm") as container:
        stream = container.add_stream("libopus", rate=OPUS_RATE, layout="mono")
        frame = av.AudioFrame.from_ndarray(samples[np.newaxis, :], format="s16", layout="mono")
        frame.sample_rate = OPUS_RATE
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            container.mux(packet)
    return buffer.getvalue()


def test_phone_webm_is_sent_as_wav() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=ndjson({"type": "text", "text": "tone"}))

    assert client(handler).transcribe(webm_tone(), ".webm").text == "tone"
    with wave.open(io.BytesIO(seen[0].content)) as sent:
        assert sent.getnchannels() == 1
        assert sent.getnframes() > 0


def test_a_recording_past_the_limit_is_refused_before_it_is_sent() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=ndjson({"type": "text", "text": "tone"}))

    long = wav_bytes(np.zeros(int((MAX_AUDIO_S + 1) * SAMPLE_RATE), np.float32), SAMPLE_RATE)
    with pytest.raises(UnusableRecordingError, match="longer than 3 seconds"):
        client(handler).transcribe(long, ".wav")
    assert seen == []
