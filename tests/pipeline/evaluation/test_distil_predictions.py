import json
from pathlib import Path

from pipeline.data.distil_export import message_text
from pipeline.evaluation.distil_predictions import read_predictions, score_file


def write(tmp_path: Path, pairs: list[tuple[str, str]]) -> Path:
    path = tmp_path / "predictions.jsonl"
    rows = [{"prompt": [], "completion": {"role": "assistant", "content": gold},
             "prediction": {"role": "assistant", "content": f" {pred}\n",
                            "reasoning_content": "thinking"}} for gold, pred in pairs]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def test_message_text_accepts_objects_and_plain_text() -> None:
    assert message_text({"role": "assistant", "content": " ok "}) == "ok"
    assert message_text("problem") == "problem"
    assert message_text(None) == ""


def test_read_predictions_keeps_order_and_strips_answers(tmp_path: Path) -> None:
    gold, predicted = read_predictions(write(tmp_path, [("ok", "problem"), ("problem", "problem")]))
    assert gold == ["ok", "problem"]
    assert predicted == ["problem", "problem"]


def test_score_file_reports_problem_precision_and_recall(tmp_path: Path) -> None:
    pairs = [("ok", "problem"), ("problem", "problem"), ("problem", "ok"), ("ok", "ok")]
    path = write(tmp_path, pairs)
    result = score_file(path, positive="problem")
    assert result["accuracy"] == 0.5
    assert result["precision"] == 0.5 and result["recall"] == 0.5
