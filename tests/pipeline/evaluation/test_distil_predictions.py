import json
from pathlib import Path

from pipeline.evaluation.distil_predictions import score_file


def write(tmp_path: Path, pairs: list[tuple[str, str]]) -> Path:
    path = tmp_path / "predictions.jsonl"
    rows = [{"prompt": [], "completion": {"role": "assistant", "content": gold},
             "prediction": {"role": "assistant", "content": f" {pred}\n",
                            "reasoning_content": "thinking"}} for gold, pred in pairs]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def test_score_file_reports_problem_precision_and_recall(tmp_path: Path) -> None:
    pairs = [("ok", "problem"), ("problem", "problem"), ("problem", "ok"), ("ok", "ok")]
    path = write(tmp_path, pairs)
    result = score_file(path, positive="problem")
    assert result["accuracy"] == 0.5
    assert result["precision"] == 0.5
    assert result["recall"] == 0.5
