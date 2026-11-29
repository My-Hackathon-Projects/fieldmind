import json
from pathlib import Path

import pytest

from pipeline.config import ROOT
from pipeline.evaluation.sources import (
    MissingInputsError,
    methods,
    read_predictions,
    relative,
    require,
)


def test_both_prediction_formats_are_read_in_file_order(tmp_path: Path) -> None:
    distil = tmp_path / "distil.jsonl"
    distil.write_text(json.dumps({"completion": {"content": " ok "},
                                  "prediction": "problem"}) + "\n")
    laptop = tmp_path / "laptop.jsonl"
    laptop.write_text(json.dumps({"gold": "ok", "prediction": "ok", "ms": 21.5}) + "\n")
    assert read_predictions(distil).gold == ["ok"]
    assert read_predictions(distil).predictions == ["problem"]
    assert read_predictions(distil).latencies_ms is None
    assert read_predictions(laptop).latencies_ms == [21.5]


def test_a_row_without_a_prediction_names_the_file_and_line(tmp_path: Path) -> None:
    path = tmp_path / "broken.jsonl"
    path.write_text(json.dumps({"gold": "ok"}) + "\n")
    with pytest.raises(ValueError, match=r"broken\.jsonl:1 has no 'prediction'"):
        read_predictions(path)


def test_every_missing_input_is_named(tmp_path: Path) -> None:
    present = tmp_path / "present.jsonl"
    present.write_text("")
    with pytest.raises(MissingInputsError) as error:
        require([present, tmp_path / "a.jsonl", tmp_path / "b.jsonl"], "run the laptop runs")
    message = str(error.value)
    assert "a.jsonl" in message
    assert "b.jsonl" in message
    assert "present" not in message
    assert "run the laptop runs" in message


@pytest.mark.parametrize("task", ["activity", "problem"])
def test_methods_have_unique_keys_and_include_base_teacher_and_shipped(task: str) -> None:
    keys = [m.key for m in methods(task)]
    assert len(keys) == len(set(keys))
    assert {"base", "glm_v2_r1", "glm_v2_r2", "gpt", "kimi", "claude", "laptop",
            "platform"} <= set(keys)


def test_paths_are_shown_relative_to_the_repository_or_the_laptop_runs(tmp_path: Path) -> None:
    assert relative(ROOT / "data" / "labels.json") == "data/labels.json"
    assert relative(tmp_path / "runs.json", tmp_path) == "<local runs>/runs.json"
    assert relative(tmp_path / "elsewhere" / "model.gguf") == "model.gguf"
