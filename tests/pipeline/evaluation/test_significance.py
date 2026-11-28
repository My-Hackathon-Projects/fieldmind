import numpy as np
import pytest

from pipeline.evaluation.significance import (
    bootstrap_intervals,
    interval,
    mcnemar,
    paired_difference,
    resample_indices,
)


def test_resamples_are_repeatable_and_drawn_one_resample_at_a_time() -> None:
    first, second = resample_indices(5, resamples=3), resample_indices(5, resamples=3)
    assert first.shape == (3, 5)
    assert (first == second).all()
    rng = np.random.default_rng(20261128)
    assert (first[1] == [rng.integers(0, 5, 5) for _ in range(2)][1]).all()


def test_interval_holds_the_mean_of_a_sample() -> None:
    values = np.array([0.0] * 30 + [1.0] * 70)
    low, high = interval(lambda i: float(values[i].mean()), len(values))
    assert low < 0.7 < high
    assert 0.55 < low and high < 0.85


def test_bootstrap_intervals_score_several_statistics_on_the_same_resamples() -> None:
    values = np.arange(10, dtype=float)
    result = bootstrap_intervals(lambda i: {"mean": float(values[i].mean()),
                                            "max": float(values[i].max())}, len(values))
    assert set(result) == {"mean", "max"}
    assert result["max"][1] == 9.0
    assert result["mean"] == interval(lambda i: float(values[i].mean()), len(values))


def test_paired_difference_resamples_both_methods_on_the_same_rows() -> None:
    gold = np.array([1, 1, 1, 1, 0, 0, 0, 0])
    better = gold.copy()
    worse = np.array([1, 0, 1, 0, 0, 1, 0, 1])

    def accuracy(pred: np.ndarray, rows: np.ndarray) -> float:
        return float((pred[rows] == gold[rows]).mean())

    diff, (low, high) = paired_difference(lambda i: accuracy(better, i),
                                          lambda i: accuracy(worse, i), len(gold))
    assert diff == pytest.approx(0.5)
    assert 0 < low <= 0.5 <= high <= 1


def test_mcnemar_is_the_exact_two_sided_binomial_test_on_discordant_rows() -> None:
    a = [True] * 10 + [False] * 2 + [True] * 5
    b = [False] * 10 + [True] * 2 + [True] * 5
    result = mcnemar(a, b)
    assert (result.a_only, result.b_only) == (10, 2)
    # 2 * P(X <= 2) for X ~ Binomial(12, 0.5) = 2 * 79 / 4096
    assert result.p_value == pytest.approx(2 * 79 / 4096)


def test_mcnemar_without_discordant_rows_or_with_a_tie_gives_one() -> None:
    assert mcnemar([True, False], [True, False]).p_value == 1.0
    assert mcnemar([True, False], [False, True]).p_value == 1.0


def test_mcnemar_refuses_lists_of_different_length() -> None:
    with pytest.raises(ValueError, match="different lengths"):
        mcnemar([True], [True, False])
