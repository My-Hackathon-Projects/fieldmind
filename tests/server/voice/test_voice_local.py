import os
import re
import stat
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path

import numpy as np
import ptts
import pytest
from numpy.typing import NDArray

from server.settings import load_settings
from server.voice.base import (
    SAMPLE_RATE,
    UNDECODABLE,
    Transcript,
    UnusableRecordingError,
    VoiceError,
    wav_bytes,
)
from server.voice.local import (
    PHONON_COMMAND,
    VOICE_CATALOG,
    PhononTTS,
    WhisperSTT,
    hotword_prompt,
)

SENTENCE = "Pulled out of hole to the casing shoe and circulated bottoms up."
TIMEOUT_S = 10.0
MAX_AUDIO_S = 3.0


class Segment:
    def __init__(self, text: str) -> None:
        self.text = text


HEARD = [Segment(" Pulled out of hole"), Segment(" to the shoe. ")]


class FakeWhisper:
    def __init__(self, error: Exception | None = None,
                 segments: list[Segment] | None = None) -> None:
        self.error = error
        self.segments = HEARD if segments is None else segments
        self.calls: list[tuple[int, str, bool]] = []

    def transcribe(self, audio: NDArray[np.float32], *, language: str, initial_prompt: str,
                   vad_filter: bool) -> tuple[Iterable[Segment], object]:
        self.calls.append((audio.size, initial_prompt, vad_filter))
        if self.error is not None:
            raise self.error
        return self.segments, None


def recording(seconds: float = 1.0) -> bytes:
    return wav_bytes(np.zeros(int(seconds * SAMPLE_RATE), np.float32), SAMPLE_RATE)


def test_the_prompt_expands_drilling_abbreviations() -> None:
    prompt = hotword_prompt()
    assert "POOH (pull out of hole)" in prompt
    assert "RIH (run in hole)" in prompt


def test_transcription_joins_segments_of_the_decoded_recording_with_voice_detection() -> None:
    model = FakeWhisper()
    stt = WhisperSTT(lambda: model, "Drilling report: POOH.", MAX_AUDIO_S)

    transcript = stt.transcribe(recording(), ".wav")

    assert transcript.text == "Pulled out of hole to the shoe."
    assert transcript.ms >= 0
    assert model.calls == [(SAMPLE_RATE, "Drilling report: POOH.", True)]


def test_a_recording_without_speech_is_rejected_for_the_user() -> None:
    stt = WhisperSTT(lambda: FakeWhisper(segments=[]), "prompt", MAX_AUDIO_S)
    with pytest.raises(UnusableRecordingError, match="no speech was heard"):
        stt.transcribe(recording(), ".wav")


def test_audio_that_cannot_be_decoded_is_rejected_before_the_model_loads() -> None:
    loads: list[FakeWhisper] = []

    def load() -> FakeWhisper:
        loads.append(FakeWhisper())
        return loads[-1]

    with pytest.raises(UnusableRecordingError,
                       match=re.escape("could not decode 4 bytes of .webm")) as raised:
        WhisperSTT(load, "prompt", MAX_AUDIO_S).transcribe(b"junk", ".webm")
    assert tempfile.gettempdir() not in str(raised.value)
    assert raised.value.reason == UNDECODABLE
    assert loads == []


def test_a_recording_past_the_limit_is_refused_before_the_model_loads() -> None:
    loads: list[FakeWhisper] = []

    def load() -> FakeWhisper:
        loads.append(FakeWhisper())
        return loads[-1]

    with pytest.raises(UnusableRecordingError, match="longer than 3 seconds"):
        WhisperSTT(load, "prompt", MAX_AUDIO_S).transcribe(recording(MAX_AUDIO_S + 1), ".wav")
    assert loads == []


def test_a_transcription_failure_is_a_voice_error() -> None:
    stt = WhisperSTT(lambda: FakeWhisper(RuntimeError("decoder failed")), "prompt", MAX_AUDIO_S)
    with pytest.raises(VoiceError, match="decoder failed"):
        stt.transcribe(recording(), ".wav")


def test_the_model_loads_once() -> None:
    loads: list[FakeWhisper] = []

    def load() -> FakeWhisper:
        loads.append(FakeWhisper())
        return loads[-1]

    stt = WhisperSTT(load, "prompt", MAX_AUDIO_S)
    stt.transcribe(recording(), ".wav")
    stt.transcribe(recording(), ".wav")
    assert len(loads) == 1


def test_an_unknown_audio_suffix_is_rejected_before_the_model_runs() -> None:
    model = FakeWhisper()
    with pytest.raises(VoiceError, match="unsupported audio"):
        WhisperSTT(lambda: model, "prompt", MAX_AUDIO_S).transcribe(b"a", "/../escape")
    assert model.calls == []


def broken_phonon(*args: object, **kwargs: object) -> None:
    raise RuntimeError("no Metal device")


def fake_ptts(folder: Path) -> tuple[Path, Path]:
    """A ptts command that records each output path it is given and writes a fake WAV there."""
    outputs = folder / "outputs.txt"
    script = folder / "ptts"
    script.write_text(
        "#!/bin/sh\n"
        'while [ "$1" != "-o" ]; do shift; done\n'
        f'printf "%s\\n" "$2" >> "{outputs}"\n'
        "printf RIFFfake > \"$2\"\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script, outputs


def test_the_environment_command_is_the_phonon_fallback() -> None:
    assert Path(sys.executable).parent / "ptts" == PHONON_COMMAND


def test_phonon_falls_back_to_the_command_line_when_the_api_cannot_load(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script, outputs = fake_ptts(tmp_path)
    monkeypatch.setattr(ptts, "TTS", broken_phonon)

    tts = PhononTTS("Everly", tmp_path / "voices.jsonl", timeout_s=TIMEOUT_S, command=script)

    assert tts.speak("-starts with a dash") == b"RIFFfake"
    written = Path(outputs.read_text().strip())
    assert written.name.endswith(".wav")
    assert not written.exists()


def test_phonon_without_api_or_command_line_names_the_cause_and_the_path(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ptts, "TTS", broken_phonon)
    missing = tmp_path / "ptts"

    with pytest.raises(VoiceError, match=f"no Metal device.*{missing}"):
        PhononTTS("Everly", tmp_path / "voices.jsonl", timeout_s=TIMEOUT_S,
                  command=missing).speak("hello")


def test_a_command_other_accounts_can_change_is_never_run(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script, outputs = fake_ptts(tmp_path)
    script.chmod(script.stat().st_mode | stat.S_IWGRP)
    monkeypatch.setattr(ptts, "TTS", broken_phonon)

    with pytest.raises(VoiceError, match="writable by other accounts"):
        PhononTTS("Everly", tmp_path / "voices.jsonl", timeout_s=TIMEOUT_S,
                  command=script).speak("hello")
    assert not outputs.exists()


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def test_a_whisper_model_that_cannot_load_is_a_voice_error() -> None:
    def missing() -> FakeWhisper:
        raise RuntimeError("model.bin not found in the offline cache")

    stt = WhisperSTT(missing, "prompt", MAX_AUDIO_S)
    with pytest.raises(VoiceError, match=r"speech-to-text model could not load.*offline cache"):
        stt.transcribe(recording(), ".wav")


def test_a_phonon_synthesis_failure_is_a_voice_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class BrokenSynth:
        sample_rate = 24000

        def __init__(self, **_options: object) -> None:
            pass

        def synth(self, text: str) -> list[float]:
            raise RuntimeError("synthesis failed")

    monkeypatch.setattr(ptts, "TTS", BrokenSynth)
    tts = PhononTTS("Everly", VOICE_CATALOG, TIMEOUT_S)
    with pytest.raises(VoiceError, match="could not speak 5 characters: synthesis failed"):
        tts.speak("hello")


def test_phonon_speaks_shorthand_as_words(monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[str] = []

    class RecordingSynth:
        sample_rate = 24000

        def __init__(self, **_options: object) -> None:
            pass

        def synth(self, text: str) -> list[float]:
            said.append(text)
            return [0.0]

    monkeypatch.setattr(ptts, "TTS", RecordingSynth)
    PhononTTS("Everly", VOICE_CATALOG, TIMEOUT_S).speak('Circ B/U, M/U 8 1/2" BHA')
    assert said == ["circulate bottoms up, make up eight and a half inch bottom hole assembly"]


@pytest.mark.models
@pytest.mark.skipif(os.environ.get("HF_HUB_OFFLINE") != "1" or not VOICE_CATALOG.exists(),
                    reason="needs the voice models and HF_HUB_OFFLINE=1 (source tools/offline.sh)")
def test_phonon_speaks_and_whisper_hears_a_drilling_sentence() -> None:
    settings = load_settings({})
    stt = WhisperSTT.from_settings(settings.whisper_model, settings.whisper_compute,
                                   settings.max_audio_s)
    tts = PhononTTS(settings.voice, VOICE_CATALOG, settings.model_timeout_s)

    transcript = stt.transcribe(tts.speak(SENTENCE), ".wav")

    assert isinstance(transcript, Transcript)
    assert words(transcript.text) == words(SENTENCE)
