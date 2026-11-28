from collections.abc import Iterable
from typing import BinaryIO

import numpy as np
from numpy.typing import NDArray

class Segment:
    text: str

class TranscriptionInfo: ...

class WhisperModel:
    def __init__(
        self, model_size_or_path: str, device: str = ..., compute_type: str = ...
    ) -> None: ...
    def transcribe(
        self,
        audio: str | BinaryIO | NDArray[np.float32],
        language: str | None = ...,
        *,
        initial_prompt: str | None = ...,
        vad_filter: bool = ...,
    ) -> tuple[Iterable[Segment], TranscriptionInfo]: ...

def decode_audio(input_file: str | BinaryIO, sampling_rate: int = ...) -> NDArray[np.float32]: ...
