"""What the API needs from speech, whichever backend serves it."""

import io
import wave
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

AUDIO_SUFFIXES = frozenset({".webm", ".mp4", ".wav"})
WAV_SUFFIX = ".wav"
WAV_MEDIA_TYPE = "audio/wav"
LANGUAGE = "en"
MONO = 1
PCM = np.dtype("<i2")


class VoiceError(RuntimeError):
    """A speech backend failed. The message never contains a secret."""


@dataclass(frozen=True)
class Transcript:
    text: str
    ms: float


class SpeechToText(Protocol):
    def transcribe(self, audio: bytes, suffix: str) -> Transcript: ...


class TextToSpeech(Protocol):
    def speak(self, text: str) -> bytes:
        """Return the spoken text as WAV bytes."""


def check_suffix(suffix: str) -> None:
    if suffix not in AUDIO_SUFFIXES:
        raise VoiceError(f"unsupported audio {suffix!r}, expected one of {sorted(AUDIO_SUFFIXES)}")


def wav_bytes(samples: NDArray[np.float32], sample_rate: int) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * np.iinfo(PCM).max).astype(PCM)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(MONO)
        out.setsampwidth(PCM.itemsize)
        out.setframerate(sample_rate)
        out.writeframes(pcm.tobytes())
    return buffer.getvalue()
