"""What the API needs from speech, whichever backend serves it."""

import io
import itertools
import logging
import wave
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

import av
import numpy as np
from numpy.typing import NDArray

log = logging.getLogger(__name__)

AUDIO_SUFFIXES = frozenset({".webm", ".mp4", ".wav"})
WAV_MEDIA_TYPE = "audio/wav"
LANGUAGE = "en"
MONO = 1
PCM = np.dtype("<i2")
PCM_FORMAT = "s16"
MONO_LAYOUT = "mono"
PCM_FULL_SCALE = -float(np.iinfo(PCM).min)
SAMPLE_RATE = 16000
UNDECODABLE = "the recording could not be decoded; record again"


class VoiceError(RuntimeError):
    """A speech backend failed. The message never contains a secret."""


class UnusableRecordingError(VoiceError):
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


def _readable_frames(frames: Iterator[av.AudioFrame]) -> Iterator[av.AudioFrame]:
    """The frames the decoder can read, as faster_whisper.decode_audio keeps them."""
    while True:
        try:
            frame = next(frames)
        except StopIteration:
            return
        except av.InvalidDataError as err:
            log.info("skipped an audio frame the decoder could not read: %s", err,
                     extra={"reason": str(err)})
            continue
        frame.pts = None
        yield frame


def decode(audio: bytes, suffix: str, max_s: float) -> NDArray[np.float32]:
    """The recording as mono float samples at SAMPLE_RATE, the same as faster_whisper's
    decode_audio gives, refused as soon as it runs past max_s seconds."""
    max_samples = int(max_s * SAMPLE_RATE)
    resampler = av.AudioResampler(format=PCM_FORMAT, layout=MONO_LAYOUT, rate=SAMPLE_RATE)
    chunks: list[NDArray[np.int16]] = []
    decoded = 0
    try:
        with av.open(io.BytesIO(audio), mode="r", metadata_errors="ignore") as container:
            frames = _readable_frames(container.decode(audio=0))
            # None flushes the samples the resampler still holds.
            for frame in itertools.chain(frames, [None]):
                for resampled in resampler.resample(frame):
                    chunk = resampled.to_ndarray().reshape(-1).astype(np.int16, copy=False)
                    decoded += chunk.size
                    if decoded > max_samples:
                        raise UnusableRecordingError(
                            f"the recording is longer than {max_s:g} seconds; "
                            "record a shorter one",
                            f"{len(audio)} bytes of {suffix} audio decode to more than "
                            f"{max_samples} samples")
                    chunks.append(chunk)
    except (av.FFmpegError, OSError, ValueError) as err:
        raise UnusableRecordingError(
            UNDECODABLE, f"could not decode {len(audio)} bytes of {suffix} audio: {err}") from err
    pcm = np.concatenate(chunks) if chunks else np.zeros(0, PCM)
    return pcm.astype(np.float32) / PCM_FULL_SCALE


def wav_bytes(samples: NDArray[np.float32], sample_rate: int) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * np.iinfo(PCM).max).astype(PCM)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(MONO)
        out.setsampwidth(PCM.itemsize)
        out.setframerate(sample_rate)
        out.writeframes(pcm.tobytes())
    return buffer.getvalue()
