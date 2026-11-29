"""Uncertainty and paired tests for scores on a fixed set of rows.

Percentile bootstrap with 1,000 resamples and seed 20261128, drawn one resample at a time, so the
intervals equal those of the verification run of 28 November 2026. A share of judged cases gets
the Wilson score interval instead, which stays inside 0 to 1 and needs no resampling.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from statistics import NormalDist

import numpy as np

RESAMPLES = 1000
SEED = 20261128
CI_PERCENTILES = (2.5, 97.5)
CONFIDENCE = 0.95
Z = NormalDist().inv_cdf(1 - (1 - CONFIDENCE) / 2)

Interval = tuple[float, float]
Statistic = Callable[[np.ndarray], float]


@dataclass(frozen=True)
class McNemar:
    """Rows only method a gets right, rows only method b gets right, exact two-sided p."""

    a_only: int
    b_only: int
    p_value: float


def resample_indices(size: int, resamples: int = RESAMPLES, seed: int = SEED) -> np.ndarray:
    """One row of positions 0..size-1 per resample, drawn with replacement."""
    rng = np.random.default_rng(seed)
    return np.stack([rng.integers(0, size, size) for _ in range(resamples)])


def _percentiles(values: Sequence[float]) -> Interval:
    low, high = np.percentile(values, CI_PERCENTILES)
    return float(low), float(high)


def bootstrap_intervals(statistics: Callable[[np.ndarray], Mapping[str, float]],
                        size: int) -> dict[str, Interval]:
    """A 95% interval for each named statistic, all computed on the same resamples."""
    draws: dict[str, list[float]] = {}
    for rows in resample_indices(size):
        for name, value in statistics(rows).items():
            draws.setdefault(name, []).append(value)
    return {name: _percentiles(values) for name, values in draws.items()}


def interval(statistic: Statistic, size: int) -> Interval:
    return bootstrap_intervals(lambda rows: {"value": statistic(rows)}, size)["value"]


def wilson(successes: int, trials: int) -> Interval:
    """The 95% Wilson score interval of successes out of trials."""
    if not 0 <= successes <= trials or trials < 1:
        raise ValueError(f"need 0 <= successes <= trials and trials >= 1, got {successes}/{trials}")
    share = successes / trials
    spread = Z * math.sqrt(share * (1 - share) / trials + Z ** 2 / (4 * trials ** 2))
    centre = share + Z ** 2 / (2 * trials)
    scale = 1 + Z ** 2 / trials
    # With no successes (or no failures) the bound is exactly 0 (or 1); the float formula can
    # leave a residue of about 1e-17 that differs between platforms.
    low = 0.0 if successes == 0 else max(0.0, (centre - spread) / scale)
    high = 1.0 if successes == trials else min(1.0, (centre + spread) / scale)
    return low, high


def mcnemar(a_correct: Sequence[bool], b_correct: Sequence[bool]) -> McNemar:
    """Exact McNemar test: a two-sided binomial test of the discordant rows against 0.5."""
    if len(a_correct) != len(b_correct):
        raise ValueError(f"different lengths: {len(a_correct)} and {len(b_correct)}")
    a_only = sum(a and not b for a, b in zip(a_correct, b_correct, strict=True))
    b_only = sum(b and not a for a, b in zip(a_correct, b_correct, strict=True))
    discordant = a_only + b_only
    smaller = min(a_only, b_only)
    # An exact fraction: the binomial sum outgrows a float beyond about a thousand rows.
    tail = Fraction(sum(math.comb(discordant, k) for k in range(smaller + 1)), 2 ** discordant)
    return McNemar(a_only=a_only, b_only=b_only, p_value=min(1.0, float(2 * tail)))
