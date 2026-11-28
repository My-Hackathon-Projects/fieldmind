import os
import re
import shutil
import stat
from collections.abc import Iterable
from pathlib import Path

import ptts
import pytest

from server.settings import load_settings
from server.voice.base import Transcript, VoiceError
from server.voice.local import VOICE_CATALOG, PhononTTS, WhisperSTT, hotword_prompt

SENTENCE = "Pulled out of hole to the casing shoe and circulated bottoms up."
TIMEOUT_S = 10.0


class Segment:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeWhisper:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.paths: list[Path] = []
        self.prompts: list[str] = []

    def transcribe(self, audio: str, *, language: str,
                   initial_prompt: str) -> tuple[Iterable[Segment], object]:
        path = Path(audio)
        assert path.exists()
        self.paths.append(path)
        self.prompts.append(initial_prompt)
        if self.error is not None:
            raise self.error
        return [Segment(" Pulled out of hole"), Segment(" to the shoe. ")], None


def test_the_prompt_expands_drilling_abbreviations() -> None:
    prompt = hotword_prompt()
    assert "POOH (pull out of hole)" in prompt
    assert "RIH" in prompt


def test_transcription_joins_segments_and_removes_the_temporary_file() -> None:
    model = FakeWhisper()
    stt = WhisperSTT(lambda: model, "Drilling report: POOH.")

    transcript = stt.transcribe(b"audio", ".webm")

    assert transcript.text == "Pulled out of hole to the shoe."
    assert transcript.ms >= 0
    assert model.prompts == ["Drilling report: POOH."]
    assert model.paths[0].suffix == ".webm"
    assert not model.paths[0].exists()


def test_the_temporary_file_is_removed_when_transcription_raises() -> None:
    model = FakeWhisper(RuntimeError("decoder failed"))
    stt = WhisperSTT(lambda: model, "prompt")

    with pytest.raises(VoiceError, match="decoder failed"):
        stt.transcribe(b"audio", ".mp4")

    assert len(model.paths) == 1
    assert not model.paths[0].exists()


def test_the_model_loads_once() -> None:
    loads: list[FakeWhisper] = []

    def load() -> FakeWhisper:
        loads.append(FakeWhisper())
        return loads[-1]

    stt = WhisperSTT(load, "prompt")
    stt.transcribe(b"a", ".wav")
    stt.transcribe(b"b", ".wav")
    assert len(loads) == 1


def test_an_unknown_audio_suffix_is_rejected_before_the_model_runs() -> None:
    model = FakeWhisper()
    with pytest.raises(VoiceError, match="unsupported audio"):
        WhisperSTT(lambda: model, "prompt").transcribe(b"a", "/../escape")
    assert model.paths == []


def broken_phonon(*args: object, **kwargs: object) -> None:
    raise RuntimeError("no Metal device")


def test_phonon_falls_back_to_the_command_line_when_the_api_cannot_load(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    outputs = tmp_path / "outputs.txt"
    script = tmp_path / "ptts"
    script.write_text(
        "#!/bin/sh\n"
        'while [ "$1" != "-o" ]; do shift; done\n'
        f'printf "%s\\n" "$2" >> "{outputs}"\n'
        "printf RIFFfake > \"$2\"\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(ptts, "TTS", broken_phonon)
    monkeypatch.setattr(shutil, "which", lambda name: str(script))

    tts = PhononTTS("Everly", tmp_path / "voices.jsonl", timeout_s=TIMEOUT_S)

    assert tts.speak("-starts with a dash") == b"RIFFfake"
    written = Path(outputs.read_text().strip())
    assert written.name.endswith(".wav")
    assert not written.exists()


def test_phonon_without_api_or_command_line_names_the_cause(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ptts, "TTS", broken_phonon)
    monkeypatch.setattr(shutil, "which", lambda name: None)

    with pytest.raises(VoiceError, match="no Metal device"):
        PhononTTS("Everly", tmp_path / "voices.jsonl", timeout_s=TIMEOUT_S).speak("hello")


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def test_a_whisper_model_that_cannot_load_is_a_voice_error() -> None:
    def missing() -> FakeWhisper:
        raise RuntimeError("model.bin not found in the offline cache")

    stt = WhisperSTT(missing, "prompt")
    with pytest.raises(VoiceError, match="speech-to-text model could not load.*offline cache"):
        stt.transcribe(b"RIFF", ".wav")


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
    stt = WhisperSTT.from_settings(settings.whisper_model, settings.whisper_compute)
    tts = PhononTTS(settings.voice, VOICE_CATALOG, settings.model_timeout_s)

    transcript = stt.transcribe(tts.speak(SENTENCE), ".wav")

    assert isinstance(transcript, Transcript)
    assert words(transcript.text) == words(SENTENCE)
