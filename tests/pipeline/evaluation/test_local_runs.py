import subprocess
from pathlib import Path
from typing import Any

import pytest

from pipeline.evaluation.local_runs import local_models, quantise, quantised_file
from pipeline.evaluation.sources import sha256


def test_every_local_run_has_its_own_name_and_the_shipped_f16_and_q8_0_are_scored(
        tmp_path: Path) -> None:
    models = local_models(tmp_path)
    names = [m.name for m in models]
    assert len(names) == len(set(names))
    assert {"activity-f16", "activity-q8_0", "problem-f16", "problem-q8_0", "activity-base",
            "problem-base", "problem-q4_k_m", "activity-it2-q4_k_m", "activity-gemma4b",
            "problem-gemma1b", "problem-it1q08-q8_0"} <= set(names)
    by_name = {m.name: m.model for m in models}
    assert by_name["problem-q4_k_m"] == quantised_file(tmp_path, "problem", "Q4_K_M")
    assert by_name["activity-it2-q4_k_m"].name == "fm-activity-q4_k_m.gguf"


def test_a_failed_quantisation_is_raised_with_its_error(tmp_path: Path,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="unknown type")

    monkeypatch.setattr(subprocess, "run", failing)
    with pytest.raises(RuntimeError, match="unknown type"):
        quantise(tmp_path / "in.gguf", tmp_path / "gguf" / "out.gguf", "Q4_K_M")


def test_sha256_of_a_file(tmp_path: Path) -> None:
    path = tmp_path / "f"
    path.write_bytes(b"abc")
    assert sha256(path) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
