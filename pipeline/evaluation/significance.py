"""Uncertainty and paired tests for scores on a fixed set of rows.

Percentile bootstrap with 1,000 resamples and seed 20261128, drawn one resample at a time, so the
intervals equal those of the verification report (docs/verification.md, Part 1.4).
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

RESAMPLES = 1000
SEED = 20261128
CI_PERCENTILES = (2.5, 97.5)
HALF = 0.5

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


def paired_difference(a: Statistic, b: Statistic, size: int) -> tuple[float, Interval]:
    """a minus b on all rows, and its interval with both scored on the same resampled rows."""
    every_row = np.arange(size)
    return a(every_row) - b(every_row), interval(lambda rows: a(rows) - b(rows), size)


def mcnemar(a_correct: Sequence[bool], b_correct: Sequence[bool]) -> McNemar:
    """Exact McNemar test: a two-sided binomial test of the discordant rows against 0.5."""
    if len(a_correct) != len(b_correct):
        raise ValueError(f"different lengths: {len(a_correct)} and {len(b_correct)}")
    a_only = sum(a and not b for a, b in zip(a_correct, b_correct, strict=True))
    b_only = sum(b and not a for a, b in zip(a_correct, b_correct, strict=True))
    discordant = a_only + b_only
    smaller = min(a_only, b_only)
    tail = sum(math.comb(discordant, k) for k in range(smaller + 1)) * HALF ** discordant
    return McNemar(a_only=a_only, b_only=b_only, p_value=min(1.0, 2 * tail))
