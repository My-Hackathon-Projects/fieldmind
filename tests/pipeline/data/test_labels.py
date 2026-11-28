import pandas as pd
import pytest

from pipeline.data.labels import (
    OK,
    OTHER,
    PROBLEM,
    activity_labels,
    choose_activity_labels,
    label_list,
    low_test_support,
    problem_labels,
    slug,
)

# Every stateDetailActivity value seen in the Volve data.
DETAILS = {"success": OK, "equipment failure": PROBLEM, "operation failed": PROBLEM,
           "stuck equipment": PROBLEM, "circulation loss": PROBLEM, "mud loss": PROBLEM,
           "injury": PROBLEM}


@pytest.mark.parametrize(("detail", "expected"), DETAILS.items())
def test_problem_label_for_every_observed_detail(detail: str, expected: str) -> None:
    assert problem_labels(pd.Series(["ok"]), pd.Series([detail])).iloc[0] == expected


def test_failed_state_is_a_problem_even_when_detail_says_success() -> None:
    labels = problem_labels(pd.Series(["fail", "ok"]), pd.Series(["success", None]))
    assert list(labels) == [PROBLEM, OK]


@pytest.mark.parametrize(("code", "expected"), [
    ("drilling -- trip", "drilling_trip"),
    ("drilling -- bop/wellhead equipment", "drilling_bop_wellhead_equipment"),
    ("Interruption -- waiting on weather", "interruption_waiting_on_weather"),
    ("--", "unknown"),
])
def test_slug(code: str, expected: str) -> None:
    assert slug(code) == expected


def test_label_choice_uses_train_frequency_only() -> None:
    train = pd.Series(["a"] * 5 + ["b"] * 4 + ["c"] * 3 + ["d"])
    assert choose_activity_labels(train, top_k=3) == {"a": "a", "b": "b", "c": "c"}


def test_low_test_support_lists_thin_labels_without_changing_them() -> None:
    test = pd.Series(["a"] * 3 + ["b"])
    assert low_test_support(test, ["a", "b", "c"], min_rows=2) == {"b": 1, "c": 0}


def test_codes_outside_the_mapping_become_other() -> None:
    labels = activity_labels(pd.Series(["drilling -- trip", "rare"]),
                             {"drilling -- trip": "drilling_trip"})
    assert list(labels) == ["drilling_trip", OTHER]
    assert label_list({"x": "b_label", "y": "a_label"}) == ["a_label", "b_label", OTHER]
