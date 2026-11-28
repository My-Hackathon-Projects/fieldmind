"""What the API needs from speech, whichever backend serves it."""

import io
import wave
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from faster_whisper import decode_audio
from numpy.typing import NDArray

AUDIO_SUFFIXES = frozenset({".webm", ".mp4", ".wav"})
WAV_SUFFIX = ".wav"
WAV_MEDIA_TYPE = "audio/wav"
LANGUAGE = "en"
MONO = 1
PCM = np.dtype("<i2")
SAMPLE_RATE = 16000
UNDECODABLE = "the recording could not be decoded; record again"


class VoiceError(RuntimeError):
    """A speech backend failed. The message never contains a secret."""


class UnusableRecording(VoiceError):
    """The recording holds nothing to transcribe; the user should record again.

    reason is a fixed message for the user. The diagnostic, such as a size or a decoder error,
    is only in the message the server logs.
    """

    def __init__(self, reason: str, diagnostic: str = "") -> None:
        super().__init__(f"{reason}: {diagnostic}" if diagnostic else reason)
        self.reason = reason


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


def decode(audio: bytes, suffix: str) -> NDArray[np.float32]:
    """The recording as mono float samples at SAMPLE_RATE."""
    try:
        return decode_audio(io.BytesIO(audio), sampling_rate=SAMPLE_RATE)
    except (OSError, ValueError) as err:
        raise UnusableRecording(
            UNDECODABLE, f"could not decode {len(audio)} bytes of {suffix} audio: {err}") from err


def wav_bytes(samples: NDArray[np.float32], sample_rate: int) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * np.iinfo(PCM).max).astype(PCM)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(MONO)
        out.setsampwidth(PCM.itemsize)
        out.setframerate(sample_rate)
        out.writeframes(pcm.tobytes())
    return buffer.getvalue()
