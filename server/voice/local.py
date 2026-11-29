"""Offline speech on the laptop: faster-whisper hears, Phonon speaks. Models load on first use."""

import logging
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Protocol

import numpy as np
import ptts
from faster_whisper import WhisperModel
from numpy.typing import NDArray

from pipeline.config import GLOSSARY_FILE
from pipeline.paths import owner_only
from server.prompts import read_glossary
from server.settings import ROOT
from server.timing import elapsed_ms
from server.voice.base import (
    LANGUAGE,
    Transcript,
    UnusableRecordingError,
    VoiceError,
    check_suffix,
    decode,
    wav_bytes,
)
from server.voice.spoken import expansion, spoken

log = logging.getLogger(__name__)

VOICE_CATALOG = ROOT / "models" / "hf" / "phonon-voices" / "voices.jsonl"
WHISPER_DEVICE = "cpu"
# Whisper keeps only the last 223 prompt tokens; twelve terms with their expansions are 92.
PROMPT_TERMS = 12
NO_SPEECH = "no speech was heard in the recording; record again closer to the microphone"
PHONON_QUANT = "q8_0"
# The console script installed next to this interpreter, not whatever is first on PATH.
PHONON_COMMAND = Path(sys.executable).parent / "ptts"


class Segment(Protocol):
    @property
    def text(self) -> str: ...


class Whisper(Protocol):
    def transcribe(self, audio: NDArray[np.float32], *, language: str, initial_prompt: str,
                   vad_filter: bool) -> tuple[Iterable[Segment], object]: ...


def hotword_prompt() -> str:
    terms = read_glossary(GLOSSARY_FILE)[:PROMPT_TERMS]
    hints = ", ".join(f"{t.term} ({expansion(t)})" for t in terms)
    return f"Drilling report: {hints}."


class WhisperSTT:
    def __init__(self, load: Callable[[], Whisper], prompt: str, max_audio_s: float) -> None:
        self._load = load
        self._prompt = prompt
        self._max_audio_s = max_audio_s
        self._model: Whisper | None = None
        self._lock = threading.Lock()

    @classmethod
    def from_settings(cls, model: str, compute_type: str, max_audio_s: float) -> "WhisperSTT":
        return cls(lambda: WhisperModel(model, device=WHISPER_DEVICE, compute_type=compute_type),
                   hotword_prompt(), max_audio_s)

    def _whisper(self) -> Whisper:
        with self._lock:
            if self._model is None:
                try:
                    self._model = self._load()
                except (OSError, ValueError, RuntimeError) as err:
                    raise VoiceError(f"the speech-to-text model could not load: {err}") from err
            return self._model

    def transcribe(self, audio: bytes, suffix: str) -> Transcript:
        check_suffix(suffix)
        samples = decode(audio, suffix, self._max_audio_s)
        model = self._whisper()
        start = time.perf_counter()
        try:
            # Voice detection drops silence and noise, which Whisper otherwise fills with words
            # from the prompt ("POOH, POOH, POOH!" for 2 s of noise).
            segments, _ = model.transcribe(samples, language=LANGUAGE,
                                           initial_prompt=self._prompt, vad_filter=True)
            text = " ".join(segment.text.strip() for segment in segments).strip()
        except (OSError, ValueError, RuntimeError) as err:
            raise VoiceError(
                f"could not transcribe {len(audio)} bytes of {suffix} audio: {err}") from err
        if not text:
            raise UnusableRecordingError(NO_SPEECH)
        return Transcript(text, elapsed_ms(start))


class PhononTTS:
    def __init__(self, voice: str, catalog: Path, timeout_s: float,
                 command: Path = PHONON_COMMAND) -> None:
        self._voice = voice
        self._catalog = catalog
        self._timeout_s = timeout_s
        self._command = command
        self._speaker: Callable[[str], bytes] | None = None
        self._lock = threading.Lock()

    def speak(self, text: str) -> bytes:
        with self._lock:
            if self._speaker is None:
                self._speaker = self._load()
            speaker = self._speaker
        return speaker(spoken(text))

    def _load(self) -> Callable[[str], bytes]:
        try:
            tts = ptts.TTS(lang=LANGUAGE, quant=PHONON_QUANT, voice=self._voice,
                           voice_catalog=self._catalog)
        except Exception as err:
            try:
                command = str(owner_only(self._command))
            except OSError as unusable:
                raise VoiceError(f"Phonon could not load ({err}) and {self._command} cannot be "
                                 f"used: {unusable}") from unusable
            # ptts is a native extension that documents no exception types, so any failure to
            # load falls back to the command, with the traceback logged.
            log.warning("Phonon could not load in process, using %s: %s", command, err,
                        exc_info=True, extra={"command": command, "reason": str(err)})
            return lambda text: self._speak_with_command(command, text)
        # ptts does not document whether one model may synthesize on two threads at once.
        synth_lock = threading.Lock()

        def speak(text: str) -> bytes:
            with synth_lock:
                try:
                    samples = tts.synth(text)
                except (OSError, ValueError, RuntimeError) as err:
                    raise VoiceError(
                        f"Phonon could not speak {len(text)} characters: {err}") from err
            return wav_bytes(samples, tts.sample_rate)

        return speak

    def _speak_with_command(self, command: str, text: str) -> bytes:
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "speech.wav"
            try:
                subprocess.run(
                    [command, "--lang", LANGUAGE, "--quant", PHONON_QUANT, "--voice", self._voice,
                     "--voice-catalog", str(self._catalog), "-o", str(output), "--", text],
                    check=True, capture_output=True, text=True, timeout=self._timeout_s)
            except subprocess.CalledProcessError as err:
                raise VoiceError(f"{command} exited with {err.returncode}: "
                                 f"{err.stderr.strip()}") from err
            except subprocess.TimeoutExpired as err:
                raise VoiceError(f"{command} took longer than {self._timeout_s} s") from err
            return output.read_bytes()
