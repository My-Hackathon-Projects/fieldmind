from typing import Any

from pipeline.evaluation.chart import bars

RESULT: dict[str, Any] = {
    "contestants": [
        {"key": "keyword", "name": "Keyword rules", "activity": None,
         "problem": {"f1": 0.29}, "laptop": None},
        {"key": "laptop", "name": "FieldMind", "activity": {"macro_f1": 0.63},
         "problem": {"f1": 0.39}, "laptop": {"activity": {"median_ms": 39.2},
                                             "problem": {"median_ms": 24.4}}},
    ],
    "methods": {"activity": {"laptop": {"ci": {"macro_f1": [0.54, 0.69]}}},
                "problem": {"keyword": {"ci": {"f1": [0.18, 0.39]}},
                            "laptop": {"ci": {"f1": [0.23, 0.51]}}}},
}


def test_bars_skip_contestants_without_a_score_and_mark_fieldmind_with_its_latency() -> None:
    activity = bars(RESULT, "activity")
    assert [b.name for b in activity] == ["FieldMind, 39 ms per entry"]
    assert activity[0].highlight
    assert (activity[0].low, activity[0].high) == (0.54, 0.69)
    problem = bars(RESULT, "problem")
    assert [b.highlight for b in problem] == [False, True]
    assert problem[1].name == "FieldMind, 24 ms per entry"
