"""Pick the speech backends from settings: local unless Gradium is chosen and has a key."""

import json
import logging
from pathlib import Path

from server.settings import Settings
from server.voice.base import SpeechToText, TextToSpeech, Transcript, VoiceError
from server.voice.gradium import GradiumClient
from server.voice.local import VOICE_CATALOG, PhononTTS, WhisperSTT

log = logging.getLogger(__name__)

LOCAL = "local"
GRADIUM = "gradium"


def backend_name(settings: Settings) -> str:
    """The backend that serves speech first, as /api/health reports it."""
    return GRADIUM if settings.voice_backend == GRADIUM and settings.gradium_api_key else LOCAL


def catalog_voice_id(name: str, catalog: Path) -> str:
    """The catalog ID of a voice name; Phonon's catalog voices share their IDs with Gradium."""
    for line in catalog.read_text().splitlines():
        voice = json.loads(line)
        if name.casefold() in (voice["name"].casefold(), voice["voice_id"].casefold()):
            return str(voice["voice_id"])
    raise VoiceError(f"voice {name!r} is not in {catalog}")


def _fall_back(operation: str, err: VoiceError) -> None:
    log.warning("Gradium %s failed, using the local backend: %s", operation, err,
                extra={"voice_backend": GRADIUM, "operation": operation, "reason": str(err)})


class FallbackSTT:
    def __init__(self, cloud: SpeechToText, local: SpeechToText) -> None:
        self._cloud = cloud
        self._local = local

    def transcribe(self, audio: bytes, suffix: str) -> Transcript:
        try:
            return self._cloud.transcribe(audio, suffix)
        except VoiceError as err:
            _fall_back("speech to text", err)
        return self._local.transcribe(audio, suffix)


class FallbackTTS:
    def __init__(self, cloud: TextToSpeech, local: TextToSpeech) -> None:
        self._cloud = cloud
        self._local = local

    def speak(self, text: str) -> bytes:
        try:
            return self._cloud.speak(text)
        except VoiceError as err:
            _fall_back("text to speech", err)
        return self._local.speak(text)


def voice_backends(settings: Settings,
                   catalog: Path = VOICE_CATALOG) -> tuple[SpeechToText, TextToSpeech]:
    """Build the backends without loading a model or opening a connection."""
    stt = WhisperSTT.from_settings(settings.whisper_model, settings.whisper_compute,
                                   settings.max_audio_s)
    tts = PhononTTS(settings.voice, catalog, settings.model_timeout_s)
    if backend_name(settings) == LOCAL:
        if settings.voice_backend == GRADIUM:
            log.warning("FM_VOICE_BACKEND is gradium but GRADIUM_API_KEY is empty, using local",
                        extra={"voice_backend": LOCAL})
        return stt, tts
    cloud = GradiumClient(settings.gradium_api_key, catalog_voice_id(settings.voice, catalog),
                          settings.voice_cloud_timeout_s, settings.max_audio_s)
    return FallbackSTT(cloud, stt), FallbackTTS(cloud, tts)
