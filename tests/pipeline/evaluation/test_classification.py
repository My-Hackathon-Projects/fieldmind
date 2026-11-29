import numpy as np
import pytest
from sklearn.metrics import f1_score

from pipeline.evaluation.classification import (
    INVALID,
    activity_scores,
    macro_f1,
    per_class,
    problem_scores,
    within_labels,
)

LABELS = ["a", "b", "c"]
GOLD = ["a", "a", "b", "b", "c", "a", "b", "a"]
PRED = ["a", "b", "b", "b", "a", "a", "c", "prose"]


def test_answers_outside_the_label_set_become_one_invalid_label() -> None:
    assert within_labels(["a", "prose", "c"], LABELS) == ["a", INVALID, "c"]


def test_macro_f1_matches_sklearn_over_the_labels_in_the_gold_set() -> None:
    gold, pred = np.array(GOLD), np.array(within_labels(PRED, LABELS))
    expected = f1_score(GOLD, list(pred), labels=sorted(set(GOLD)), average="macro",
                        zero_division=0)
    assert macro_f1(gold, pred) == pytest.approx(expected)


def test_a_label_missing_from_gold_does_not_count_in_the_macro_average() -> None:
    assert macro_f1(np.array(["a", "a"]), np.array(["a", "b"])) == pytest.approx(2 / 3)


def test_activity_scores_count_invalid_answers_as_wrong() -> None:
    scores = activity_scores(GOLD, PRED, LABELS)
    assert scores.n == len(GOLD)
    assert scores.accuracy == pytest.approx(4 / 8)
    assert scores.invalid == 1
    assert scores.per_class["a"].support == 4


def test_per_class_precision_recall_f1_and_support() -> None:
    result = per_class(GOLD, within_labels(PRED, LABELS), LABELS)
    assert result["a"].precision == pytest.approx(2 / 3)
    assert result["a"].recall == pytest.approx(2 / 4)
    assert result["a"].f1 == pytest.approx(2 * 2 / 3 * 2 / 4 / (2 / 3 + 2 / 4))
    assert result["c"].precision == 0.0
    assert result["c"].support == 1


def test_problem_scores_with_an_invalid_answer_unflagged_and_wrong() -> None:
    gold = ["problem", "problem", "ok", "ok", "ok", "problem"]
    pred = ["problem", "ok", "problem", "ok", "ok", "Problem"]
    scores = problem_scores(gold, pred)
    assert (scores.tp, scores.fp, scores.fn, scores.tn) == (1, 1, 2, 2)
    assert scores.invalid == 1
    assert scores.accuracy == pytest.approx(3 / 6)
    assert scores.precision == pytest.approx(0.5)
    assert scores.recall == pytest.approx(1 / 3)
    assert scores.f1 == pytest.approx(2 / 5)


def test_mcc_from_the_confusion_counts() -> None:
    gold = ["problem"] * 3 + ["ok"] * 5
    pred = ["problem", "problem", "ok", "problem", "ok", "ok", "ok", "ok"]
    # tp 2, fn 1, fp 1, tn 4: (2 * 4 - 1 * 1) / sqrt(3 * 3 * 5 * 5)
    assert problem_scores(gold, pred).mcc == pytest.approx(7 / 15)


def test_a_constant_detector_has_zero_mcc_and_no_division_error() -> None:
    scores = problem_scores(["problem", "ok", "ok"], ["problem", "problem", "problem"])
    assert scores.mcc == 0.0
    nothing = problem_scores(["problem", "ok"], ["ok", "ok"])
    assert (nothing.precision, nothing.f1, nothing.mcc) == (0.0, 0.0, 0.0)
