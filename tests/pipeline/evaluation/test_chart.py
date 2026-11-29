from typing import Any

from pipeline.evaluation.chart import bars, clean_bars

RESULT: dict[str, Any] = {
    "contestants": [
        {"key": "keyword", "name": "Keyword rules", "activity": None,
         "problem": {"f1": 0.29, "mcc": 0.17}, "laptop": None},
        {"key": "laptop", "name": "FieldMind", "activity": {"macro_f1": 0.63},
         "problem": {"f1": 0.39, "mcc": 0.35}, "laptop": {"activity": {"median_ms": 39.2},
                                                           "problem": {"median_ms": 24.4}}},
    ],
    "methods": {"activity": {"laptop": {"ci": {"macro_f1": [0.54, 0.69]}}},
                "problem": {"keyword": {"ci": {"f1": [0.18, 0.39], "mcc": [0.05, 0.28]}},
                            "laptop": {"ci": {"f1": [0.23, 0.51], "mcc": [0.19, 0.49]}}}},
    "clean_holdout": {
        "rows": 2638,
        "activity": {"methods": {
            "laptop": {"macro_f1": 0.58, "ci": {"macro_f1": [0.55, 0.60]}},
            "base": {"macro_f1": 0.09, "ci": {"macro_f1": [0.085, 0.098]}}}},
        "problem": {"methods": {
            "laptop": {"mcc": 0.39, "ci": {"mcc": [0.34, 0.45]}},
            "base": {"mcc": 0.01, "ci": {"mcc": [-0.02, 0.05]}}}},
    },
}


def test_bars_skip_contestants_without_a_score_and_mark_fieldmind_with_its_latency() -> None:
    activity = bars(RESULT, "activity")
    assert [b.name for b in activity] == ["FieldMind, 39 ms per entry"]
    assert activity[0].highlight
    assert (activity[0].low, activity[0].high) == (0.54, 0.69)
    problem = bars(RESULT, "problem")
    assert [b.highlight for b in problem] == [False, True]
    assert problem[1].name == "FieldMind, 24 ms per entry"


def test_the_problem_panel_plots_mcc() -> None:
    problem = bars(RESULT, "problem")

    assert [(b.value, b.low, b.high) for b in problem] == [(0.17, 0.05, 0.28),
                                                           (0.35, 0.19, 0.49)]


def test_clean_bars_show_fieldmind_and_the_base_model_on_the_entries_that_informed_no_choice(
        ) -> None:
    problem = clean_bars(RESULT, "problem")

    assert [b.name for b in problem] == [
        "FieldMind, 2,638 entries that informed no choice",
        "Qwen3-0.6B before training, 2,638 entries that informed no choice"]
    assert [(b.value, b.low, b.high, b.highlight) for b in problem] == [
        (0.39, 0.34, 0.45, True), (0.01, -0.02, 0.05, False)]
    assert all(b.clean for b in problem)
