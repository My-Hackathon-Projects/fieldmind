from pathlib import Path

import pytest

from pipeline.evaluation.report import evaluate, rounded
from pipeline.evaluation.sources import MissingInputsError


def test_scores_are_rounded_and_p_values_keep_significant_digits() -> None:
    result = rounded({"accuracy": 0.654999, "mcnemar": {"p_value": 1.0812e-06},
                      "ci": [0.60812, 0.70049], "mcnemar_p": 0.00012345, "rows": 400})
    assert result == {"accuracy": 0.655, "mcnemar": {"p_value": 1.08e-06},
                      "ci": [0.6081, 0.7005], "mcnemar_p": 0.000123, "rows": 400}


def test_missing_laptop_runs_stop_the_report_and_are_named(tmp_path: Path) -> None:
    with pytest.raises(MissingInputsError) as error:
        evaluate(tmp_path)
    message = str(error.value)
    assert str(tmp_path / "activity-q8_0.jsonl") in message
    assert str(tmp_path / "test-probabilities.jsonl") in message
    assert "pipeline.evaluation.local_runs" in message
