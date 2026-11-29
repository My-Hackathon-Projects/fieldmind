import json
import logging
from pathlib import Path

import httpx
import numpy as np
import pytest

from server.settings import TRAVIS_VOICE, load_settings
from server.voice import select
from server.voice.base import SAMPLE_RATE, Transcript, VoiceError, wav_bytes
from server.voice.gradium import GradiumClient
from server.voice.local import PhononTTS, WhisperSTT
from server.voice.select import (
    FallbackSTT,
    FallbackTTS,
    backend_name,
    catalog_voice_id,
    voice_backends,
)

KEY = "not-a-real-key"
TIMEOUT_S = 2.0
MAX_AUDIO_S = 3.0
RECORDING = wav_bytes(np.zeros(SAMPLE_RATE, np.float32), SAMPLE_RATE)
LOCAL_WAV = b"RIFFlocal"
GRADIUM = {"FM_VOICE_BACKEND": "gradium", "GRADIUM_API_KEY": KEY}


class LocalVoice:
    def transcribe(self, audio: bytes, suffix: str) -> Transcript:
        return Transcript("local transcript", 1.0)

    def speak(self, text: str) -> bytes:
        return LOCAL_WAV


def catalog(tmp_path: Path) -> Path:
    path = tmp_path / "voices.jsonl"
    voices = [{"name": "Everly", "voice_id": "voice-everly",
               "filename": "voices/voice-everly.safetensors"},
              {"name": TRAVIS_VOICE, "voice_id": "voice-travis",
               "filename": "voices/voice-travis.safetensors"}]
    path.write_text("".join(json.dumps(voice) + "\n" for voice in voices))
    return path


def cloud(response: httpx.Response | Exception) -> GradiumClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    return GradiumClient(KEY, "voice-everly", TIMEOUT_S, MAX_AUDIO_S,
                         transport=httpx.MockTransport(handler))


def refuse_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the network client was used")

    monkeypatch.setattr(select, "GradiumClient", refuse)
    monkeypatch.setattr(httpx.Client, "__init__", refuse)
    monkeypatch.setattr(httpx.Client, "send", refuse)


@pytest.mark.parametrize("env", [{}, {"FM_VOICE_BACKEND": "local", "GRADIUM_API_KEY": KEY},
                                 {"FM_VOICE_BACKEND": "gradium"}])
def test_local_voice_never_builds_or_calls_the_cloud_client(
        env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    refuse_network(monkeypatch)
    settings = load_settings(env)

    stt, tts = voice_backends(settings)

    assert backend_name(settings) == "local"
    assert isinstance(stt, WhisperSTT)
    assert isinstance(tts, PhononTTS)


def test_gradium_with_a_key_wraps_the_cloud_with_a_local_fallback(tmp_path: Path) -> None:
    settings = load_settings(GRADIUM)

    stt, tts = voice_backends(settings, catalog(tmp_path))

    assert backend_name(settings) == "gradium"
    assert isinstance(stt, FallbackSTT)
    assert isinstance(tts, FallbackTTS)


def test_the_cloud_client_uses_the_short_cloud_timeout_and_the_audio_limit(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    limits: list[tuple[float, float]] = []

    def record(api_key: str, voice_id: str, timeout_s: float,
               max_audio_s: float) -> GradiumClient:
        limits.append((timeout_s, max_audio_s))
        return cloud(httpx.Response(200))

    monkeypatch.setattr(select, "GradiumClient", record)
    settings = load_settings({**GRADIUM, "FM_VOICE_CLOUD_TIMEOUT_S": "3.5"})

    voice_backends(settings, catalog(tmp_path))

    assert limits == [(3.5, settings.max_audio_s)]
    assert settings.model_timeout_s != 3.5


def test_a_cloud_timeout_falls_back_to_local_and_logs_the_reason(
        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    stt = FallbackSTT(cloud(httpx.ReadTimeout("read timed out")), LocalVoice())

    assert stt.transcribe(RECORDING, ".wav").text == "local transcript"

    assert "timed out" in caplog.text
    assert KEY not in caplog.text


def test_a_rejected_key_falls_back_to_local_without_logging_the_key(
        caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    tts = FallbackTTS(cloud(httpx.Response(401, text=f"invalid key {KEY}")), LocalVoice())

    assert tts.speak("hello") == LOCAL_WAV

    assert "rejected the API key" in caplog.text
    assert KEY not in caplog.text
    assert all(KEY not in str(record.__dict__) for record in caplog.records)


def test_the_voice_name_resolves_to_its_catalog_id(tmp_path: Path) -> None:
    assert catalog_voice_id("everly", catalog(tmp_path)) == "voice-everly"
    with pytest.raises(VoiceError, match="Nobody"):
        catalog_voice_id("Nobody", catalog(tmp_path))
