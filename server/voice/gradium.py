"""Gradium cloud speech over its REST API, used only when FM_VOICE_BACKEND=gradium with a key.

API reference: https://docs.gradium.ai/api-reference/endpoint/stt-post and
https://docs.gradium.ai/api-reference/endpoint/tts-post
"""

import io
import json
import time
from collections.abc import Iterator
from typing import Any

import httpx
from faster_whisper import decode_audio

from server.timing import elapsed_ms
from server.voice.base import (
    LANGUAGE,
    WAV_MEDIA_TYPE,
    WAV_SUFFIX,
    Transcript,
    VoiceError,
    check_suffix,
    wav_bytes,
)
from server.voice.spoken import spoken

API_URL = "https://api.gradium.ai/api"
STT_PATH = "/speech/asr"
TTS_PATH = "/speech/tts"
KEY_HEADER = "x-api-key"
OUTPUT_FORMAT = "wav"
WAV_MAGIC = b"RIFF"
# The STT endpoint takes WAV, raw PCM or Ogg Opus, so phone WebM and MP4 recordings are decoded.
DECODE_SAMPLE_RATE = 16000
AUTH_FAILURES = frozenset({httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN})
ERROR_BODY_CHARS = 200
REDACTED = "[redacted]"


class GradiumClient:
    """Speech to text and text to speech; every failure is a VoiceError without the key."""

    def __init__(self, api_key: str, voice_id: str, timeout_s: float,
                 transport: httpx.BaseTransport | None = None) -> None:
        if not api_key:
            raise ValueError("Gradium needs an API key")
        self._key = api_key
        self._voice_id = voice_id
        self._timeout_s = timeout_s
        self._client = httpx.Client(base_url=API_URL, headers={KEY_HEADER: api_key},
                                    timeout=timeout_s, transport=transport)

    def transcribe(self, audio: bytes, suffix: str) -> Transcript:
        check_suffix(suffix)
        start = time.perf_counter()
        request = self._client.build_request(
            "POST", STT_PATH, content=self._wav(audio, suffix),
            params={"json_config": json.dumps({"language": LANGUAGE})},
            headers={"Content-Type": WAV_MEDIA_TYPE})
        texts = []
        for message in self._messages(self._send("speech to text", request)):
            if message.get("type") == "error":
                raise VoiceError(self._redact(
                    f"Gradium speech to text failed: {message.get('message')}"))
            if message.get("type") == "text":
                texts.append(str(message.get("text", "")).strip())
        return Transcript(" ".join(texts).strip(), elapsed_ms(start))

    def speak(self, text: str) -> bytes:
        request = self._client.build_request("POST", TTS_PATH, json={
            "text": spoken(text), "voice_id": self._voice_id, "output_format": OUTPUT_FORMAT,
            "only_audio": True})
        audio = self._send("text to speech", request).content
        if not audio.startswith(WAV_MAGIC):
            raise VoiceError(
                f"Gradium text to speech returned {len(audio)} bytes that are not WAV")
        return audio

    @staticmethod
    def _wav(audio: bytes, suffix: str) -> bytes:
        if suffix == WAV_SUFFIX:
            return audio
        try:
            samples = decode_audio(io.BytesIO(audio), sampling_rate=DECODE_SAMPLE_RATE)
        except (OSError, ValueError) as err:
            raise VoiceError(
                f"could not decode {len(audio)} bytes of {suffix} audio: {err}") from err
        return wav_bytes(samples, DECODE_SAMPLE_RATE)

    def _send(self, operation: str, request: httpx.Request) -> httpx.Response:
        try:
            response = self._client.send(request)
        except httpx.TimeoutException as err:
            raise VoiceError(f"Gradium {operation} timed out after {self._timeout_s} s") from err
        except httpx.TransportError as err:
            raise VoiceError(self._redact(f"Gradium {operation} is not reachable: {err}")) from err
        if response.status_code in AUTH_FAILURES:
            raise VoiceError(
                f"Gradium rejected the API key for {operation} (HTTP {response.status_code})")
        if response.is_error:
            raise VoiceError(self._redact(
                f"Gradium {operation} failed with HTTP {response.status_code}: "
                f"{response.text[:ERROR_BODY_CHARS]}"))
        return response

    def _messages(self, response: httpx.Response) -> Iterator[dict[str, Any]]:
        for line in response.text.splitlines():
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError as err:
                raise VoiceError(self._redact(
                    f"Gradium sent a line that is not JSON: {line[:ERROR_BODY_CHARS]}")) from err
            if isinstance(message, dict):
                yield message

    def _redact(self, message: str) -> str:
        return message.replace(self._key, REDACTED)
