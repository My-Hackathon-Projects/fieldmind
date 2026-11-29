"""Reliability of the problem model's probability: within a bin of P(problem), how often the
crews flagged a problem."""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

import numpy as np

# Narrow bins where the alert threshold (0.25) and most entries sit.
RELIABILITY_EDGES = (0.0, 0.05, 0.1, 0.25, 0.5, 0.75, 1.0)


@dataclass(frozen=True)
class ReliabilityBin:
    low: float
    high: float
    entries: int
    problems: int
    mean_probability: float
    observed_rate: float


def reliability(probabilities: Sequence[float], gold: Sequence[bool],
                edges: Sequence[float] = RELIABILITY_EDGES) -> list[ReliabilityBin]:
    """Bins are [low, high), the last one also holds high itself."""
    p, g = np.asarray(probabilities, dtype=float), np.asarray(gold, dtype=bool)
    if p.size and (p.min() < edges[0] or p.max() > edges[-1]):
        raise ValueError(f"a probability is outside [{edges[0]}, {edges[-1]}]")
    which = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, len(edges) - 2)
    bins = []
    for k, (low, high) in enumerate(pairwise(edges)):
        inside = which == k
        n = int(inside.sum())
        bins.append(ReliabilityBin(
            low=low, high=high, entries=n, problems=int(g[inside].sum()),
            mean_probability=float(p[inside].mean()) if n else 0.0,
            observed_rate=float(g[inside].mean()) if n else 0.0))
    return bins


def expected_calibration_error(bins: Sequence[ReliabilityBin]) -> float:
    total = sum(b.entries for b in bins)
    gaps = sum(b.entries * abs(b.mean_probability - b.observed_rate) for b in bins)
    return gaps / total if total else 0.0
