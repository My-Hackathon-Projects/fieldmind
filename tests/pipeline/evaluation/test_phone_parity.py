import pytest

from pipeline.evaluation.phone_parity import accuracy, compare, macro_f1, parse_runs

LAPTOP = [("a", "a"), ("a", "b"), ("b", "b"), ("c", "c")]
PHONE = [("a", "a"), ("a", "a"), ("b", "c"), ("c", "c")]


def test_scores_and_agreement_are_counted_row_by_row() -> None:
    result = compare({"laptop": LAPTOP, "phone": PHONE})

    assert result["rows"] == 4
    assert result["runs"]["laptop"]["accuracy"] == 0.75
    assert result["runs"]["phone"]["accuracy"] == 0.75
    assert result["runs"]["laptop"]["same_label_as_laptop"] == 4
    assert result["runs"]["phone"]["same_label_as_laptop"] == 2


def test_macro_f1_weighs_every_label_equally() -> None:
    assert macro_f1([("a", "a"), ("b", "b")]) == 1.0
    assert macro_f1([("a", "a"), ("a", "b")]) == pytest.approx((2 / 3 + 0.0) / 2)
    assert accuracy([("a", "a"), ("a", "b")]) == 0.5


def test_runs_over_different_rows_are_refused() -> None:
    with pytest.raises(ValueError, match="same rows"):
        compare({"laptop": LAPTOP, "phone": PHONE[:3]})


def test_a_run_needs_a_name_and_a_file() -> None:
    assert parse_runs(["laptop=/tmp/a.jsonl"])["laptop"].name == "a.jsonl"
    with pytest.raises(ValueError, match="name=path"):
        parse_runs(["laptop"])
