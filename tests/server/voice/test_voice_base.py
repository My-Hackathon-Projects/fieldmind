import io

import av
import numpy as np
import pytest
from faster_whisper import decode_audio

from server.voice.base import SAMPLE_RATE, UnusableRecordingError, decode

MAX_S = 2.0
TONE_HZ = 440
TONE_LEVEL = 8000


def tone(container_format: str, codec: str, rate: int, layout: str, seconds: float) -> bytes:
    samples = np.sin(2 * np.pi * TONE_HZ * np.arange(int(rate * seconds)) / rate) * TONE_LEVEL
    channels = len(av.AudioLayout(layout).channels)
    interleaved = np.repeat(samples.astype("<i2"), channels)[np.newaxis, :]
    buffer = io.BytesIO()
    with av.open(buffer, "w", format=container_format) as container:
        stream = container.add_stream(codec, rate=rate, layout=layout)
        assert isinstance(stream, av.AudioStream)
        frame = av.AudioFrame.from_ndarray(interleaved, format="s16", layout=layout)
        frame.sample_rate = rate
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            container.mux(packet)
    return buffer.getvalue()


@pytest.mark.parametrize(("container_format", "codec", "rate", "layout", "suffix"), [
    ("wav", "pcm_s16le", 44100, "stereo", ".wav"),
    ("webm", "libopus", 48000, "mono", ".webm"),
])
def test_a_recording_decodes_as_faster_whisper_decodes_it(
        container_format: str, codec: str, rate: int, layout: str, suffix: str) -> None:
    audio = tone(container_format, codec, rate, layout, MAX_S / 2)

    samples = decode(audio, suffix, MAX_S)

    assert samples.dtype == np.float32
    assert np.array_equal(samples, decode_audio(io.BytesIO(audio), sampling_rate=SAMPLE_RATE))


def test_a_short_recording_decodes_to_its_length_at_the_sample_rate() -> None:
    audio = tone("wav", "pcm_s16le", 44100, "mono", MAX_S / 2)

    assert decode(audio, ".wav", MAX_S).size == int(MAX_S / 2 * SAMPLE_RATE)


def test_a_recording_past_the_limit_is_refused_with_the_limit_for_the_user() -> None:
    audio = tone("webm", "libopus", 48000, "mono", 2 * MAX_S)

    with pytest.raises(UnusableRecordingError) as raised:
        decode(audio, ".webm", MAX_S)

    assert raised.value.reason == "the recording is longer than 2 seconds; record a shorter one"
