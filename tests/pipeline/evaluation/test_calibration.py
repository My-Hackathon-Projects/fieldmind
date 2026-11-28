import pytest

from pipeline.evaluation.calibration import expected_calibration_error, reliability

EDGES = (0.0, 0.25, 0.5, 1.0)


def test_reliability_bins_compare_mean_probability_with_the_observed_rate() -> None:
    probabilities = [0.1, 0.2, 0.3, 0.9, 0.8, 1.0]
    gold = [False, True, False, True, True, False]
    bins = reliability(probabilities, gold, EDGES)
    assert [b.entries for b in bins] == [2, 1, 3]
    assert bins[0].mean_probability == pytest.approx(0.15)
    assert bins[0].observed_rate == pytest.approx(0.5)
    assert (bins[2].low, bins[2].high, bins[2].problems) == (0.5, 1.0, 2)


def test_empty_bins_are_kept_with_zero_rates() -> None:
    bins = reliability([0.9], [True], EDGES)
    assert [b.entries for b in bins] == [0, 0, 1]
    assert bins[0].observed_rate == 0.0


def test_expected_calibration_error_weights_each_bin_by_its_entries() -> None:
    bins = reliability([0.1, 0.2, 0.9, 0.8], [False, False, True, False], EDGES)
    # bin 1: mean 0.15, rate 0; bin 3: mean 0.85, rate 0.5
    assert expected_calibration_error(bins) == pytest.approx((2 * 0.15 + 2 * 0.35) / 4)


def test_a_probability_outside_zero_to_one_is_refused() -> None:
    with pytest.raises(ValueError, match="outside"):
        reliability([1.5], [True], EDGES)
