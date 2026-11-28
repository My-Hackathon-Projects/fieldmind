import pytest

from pipeline.evaluation.teacher_bias import consistent_errors, error_copying

GOLD = ["a", "a", "b", "b", "c", "c"]
TEACHER = ["b", "a", "a", "b", "a", "b"]


def test_consistent_errors_are_rows_where_every_teacher_run_gives_the_same_wrong_label() -> None:
    second_run = ["b", "a", "c", "b", "a", "c"]
    assert consistent_errors(GOLD, [TEACHER, second_run]) == [0, 4]


def test_consistent_errors_refuse_runs_of_another_length() -> None:
    with pytest.raises(ValueError, match="rows"):
        consistent_errors(GOLD, [TEACHER, ["a"]])


def test_on_teacher_errors_a_model_repeats_it_follows_the_crew_or_gives_another_label() -> None:
    student = ["b", "a", "b", "b", "b", "b"]
    result = error_copying(GOLD, TEACHER, student, rows=[0, 2, 4, 5])
    assert result.teacher_wrong_rows == 4
    assert (result.repeats_teacher, result.matches_crew, result.other_label) == (2, 1, 1)
    assert result.repeats_teacher_share == pytest.approx(0.5)
    assert result.matches_crew_share == pytest.approx(0.25)
    assert result.other_share == pytest.approx(0.25)


def test_no_teacher_errors_give_zero_shares() -> None:
    result = error_copying(["a"], ["a"], ["a"], rows=[])
    assert (result.teacher_wrong_rows, result.repeats_teacher_share) == (0, 0.0)


def test_a_row_where_the_teacher_is_right_is_refused() -> None:
    with pytest.raises(ValueError, match="teacher is right"):
        error_copying(GOLD, TEACHER, TEACHER, rows=[1])
