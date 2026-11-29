import pytest

from pipeline.evaluation.scored_rows import (
    ScoredSet,
    agreement,
    comparison,
    fragile_labels,
    holdout_scores,
    lift,
    method_scores,
    rows_digest,
    synthetic_top_up,
    teacher_errors,
)

LABELS = ["a", "b", "c"]
GOLD = ["a"] * 6 + ["b"] * 4 + ["c"]
PREDICTIONS = {
    "base": ["a"] * 11,
    "student": ["a"] * 6 + ["b"] * 3 + ["a", "c"],
    "teacher_1": ["b", "b"] + ["a"] * 4 + ["b"] * 2 + ["c", "c", "a"],
    "teacher_2": ["b", "c"] + ["a"] * 4 + ["b"] * 2 + ["c", "c", "b"],
    "reference": ["b"] + ["a"] * 5 + ["b"] * 4 + ["prose"],
}


def scored() -> ScoredSet:
    return ScoredSet("activity", LABELS, GOLD, PREDICTIONS)


def test_method_scores_give_point_values_inside_their_intervals() -> None:
    result = method_scores(scored(), "student")
    assert result["accuracy"] == pytest.approx(10 / 11)
    low, high = result["ci"]["accuracy"]
    assert low <= result["accuracy"] <= high
    assert "per_class" not in result
    assert method_scores(scored(), "reference")["invalid"] == 1


def test_problem_scores_carry_mcc_and_counts() -> None:
    problem = ScoredSet("problem", ["problem", "ok"], ["problem", "ok", "ok", "problem"],
                        {"m": ["problem", "ok", "problem", "ok"]})
    result = method_scores(problem, "m")
    assert (result["tp"], result["fp"], result["fn"], result["tn"]) == (1, 1, 1, 1)
    assert set(result["ci"]) == {"precision", "recall", "f1", "mcc", "accuracy"}


def test_comparison_and_lift_use_paired_rows() -> None:
    result = comparison(scored(), "student", "base")
    assert result["differences"]["accuracy"]["difference"] == pytest.approx(4 / 11)
    assert (result["mcnemar"]["a_only"], result["mcnemar"]["b_only"]) == (4, 0)
    headline = lift(scored(), "base", "student", ["teacher_1", "teacher_2"])
    assert headline["metric"] == "accuracy"
    assert headline["base"] == pytest.approx(6 / 11)
    assert headline["teacher"] == pytest.approx(6 / 11)
    assert headline["relative"] == pytest.approx((10 - 6) / 6)
    assert headline["difference"] == pytest.approx(4 / 11)


def test_agreement_is_the_share_of_equal_labels() -> None:
    assert agreement(["a", "b", "c", "c"], ["a", "b", "b", "c"]) == 0.75
    with pytest.raises(ValueError, match="row counts differ"):
        agreement(["a"], [])


def test_teacher_errors_use_the_rows_both_teacher_runs_get_wrong_the_same_way() -> None:
    result = teacher_errors(scored(), ["teacher_1", "teacher_2"], "student", ["reference"])
    # rows 0, 8 and 9: both runs give the same wrong label
    assert result["teacher_wrong_rows"] == 3
    assert result["student_matches_crew"] == pytest.approx(2 / 3)
    assert result["student_repeats_teacher"] == 0.0
    reference = result["references"]["reference"]
    assert reference["repeats_teacher"] == 1
    assert reference["repeat_mcnemar_student_vs_reference"]["b_only"] == 1
    assert result["per_teacher_run"]["teacher_1"]["teacher_wrong_rows"] == 5


def test_fragile_labels_and_the_synthetic_top_up_score_without_the_thin_labels() -> None:
    fragile = fragile_labels(scored(), ["student"])
    assert fragile["labels_below_min_support"] == {"c": 1}
    assert fragile["macro_f1_supported_labels"]["student"] == pytest.approx((12 / 13 + 6 / 7) / 2)
    top_up = synthetic_top_up(scored(), ["base"], ["student"])
    assert top_up["rare_labels"] == ["c"]
    assert top_up["real_plus_500"]["student"]["f1_rare_labels"] == {"c": 1.0}
    assert top_up["mean_real"]["accuracy"] == pytest.approx(6 / 11)


def test_rows_digest_ignores_order_and_changes_with_the_rows() -> None:
    assert rows_digest([3, 1, 2]) == rows_digest([1, 2, 3])
    assert rows_digest([1, 2, 3]) != rows_digest([1, 2, 4])
    assert len(rows_digest([1])) == 64


def test_a_subset_keeps_every_method_on_the_chosen_rows() -> None:
    part = scored().subset([0, 6, 10])
    assert part.gold == ["a", "b", "c"]
    assert part.predictions["student"] == ["a", "b", "c"]


def test_holdout_scores_lift_the_student_over_the_base_without_a_teacher() -> None:
    result = holdout_scores(scored(), "base", "student", ["reference"])
    assert set(result["methods"]) == {"student", "base", "reference"}
    assert result["lift"]["teacher"] is None
    assert result["lift"]["difference"] == pytest.approx(4 / 11)
    assert "student_vs_reference" in result["comparisons"]
