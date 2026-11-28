"""Problem alerts on every test-well entry: the shipped detector, its two parts and the baselines,
per entry and per crew event (problem_alerts defines events, false alarms and intervals)."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd

from pipeline.data.labels import PROBLEM
from pipeline.evaluation.problem_alerts import (
    SHIPPED_THRESHOLD,
    alert_scores,
    detector_scores,
    entry_intervals,
    events,
)
from pipeline.evaluation.significance import mcnemar

# Event lengths in entries: (shortest, longest or None for no limit, name).
LENGTH_BUCKETS = ((1, 1, "1"), (2, 3, "2-3"), (4, None, "4+"))
MODEL_ALONE = f"model at {SHIPPED_THRESHOLD}"
SAFETY_ALONE = "safety terms alone"


@dataclass(frozen=True)
class EventDetail:
    caught_on_first_entry: int
    by_length: dict[str, tuple[int, int]]  # bucket: (crew events, caught)


def caught_events(gold: Sequence[bool], flagged: Sequence[bool],
                  reports: Sequence[str]) -> list[bool]:
    """For each crew event in order, whether any of its entries is flagged."""
    f = np.asarray(flagged, dtype=bool)
    return [bool(f[a:b + 1].any()) for a, b in events(list(gold), reports)]


def _bucket(length: int) -> str:
    return next(name for low, high, name in LENGTH_BUCKETS
                if length >= low and (high is None or length <= high))


def event_detail(gold: Sequence[bool], flagged: Sequence[bool],
                 reports: Sequence[str]) -> EventDetail:
    counts = {name: [0, 0] for _, _, name in LENGTH_BUCKETS}
    first = 0
    for (a, b), hit in zip(events(list(gold), reports), caught_events(gold, flagged, reports),
                           strict=True):
        bucket = counts[_bucket(b - a + 1)]
        bucket[0] += 1
        bucket[1] += hit
        first += bool(flagged[a])
    return EventDetail(caught_on_first_entry=first,
                       by_length={name: (n, hit) for name, (n, hit) in counts.items()})


def shipped_name(threshold: float) -> str:
    return f"shipped: model at {threshold} or a safety term"


def detectors(frame: pd.DataFrame, threshold: float,
              baselines: Mapping[str, Sequence[str]]) -> dict[str, list[bool]]:
    """Flags per entry in the frame's order; baselines are labels in 'position' order."""
    model = frame["p_problem"] >= threshold
    flags = {MODEL_ALONE: frame["p_problem"] >= SHIPPED_THRESHOLD,
             f"model at {threshold}": model,
             SAFETY_ALONE: frame["safety"],
             shipped_name(threshold): model | frame["safety"]}
    result = {name: [bool(x) for x in series] for name, series in flags.items()}
    for name, labels in baselines.items():
        result[name] = [labels[i] == PROBLEM for i in frame["position"]]
    return result


def event_report(frame: pd.DataFrame, threshold: float, baselines: Mapping[str, Sequence[str]],
                 scored_positions: Sequence[int]) -> dict[str, Any]:
    """Scores on an ordered frame (problem_alerts.scored_frame) of every test-well entry; the
    entries at scored_positions are also scored on their own, per entry only."""
    gold, reports = [bool(g) for g in frame["gold"]], list(frame["doc"])
    flags = detectors(frame, threshold, baselines)
    shipped, model = flags[shipped_name(threshold)], flags[MODEL_ALONE]
    in_sample = frame["position"].isin(scored_positions).to_numpy()
    sample_gold = [g for g, keep in zip(gold, in_sample, strict=True) if keep]

    def sample(flagged: list[bool]) -> list[bool]:
        return [f for f, keep in zip(flagged, in_sample, strict=True) if keep]

    terms_only = frame["safety"].to_numpy() & ~(frame["p_problem"] >= threshold).to_numpy()
    return {
        "entries": len(frame), "report_days": len(set(reports)),
        "threshold": threshold,
        "label_agrees_with_probability": int(
            ((frame["label"] == PROBLEM) == (frame["p_problem"] >= SHIPPED_THRESHOLD)).sum()),
        "detectors": {name: {**detector_scores(name, gold, flagged, reports),
                             **asdict(event_detail(gold, flagged, reports))}
                      for name, flagged in flags.items()},
        "event_mcnemar_shipped_vs_model_at_0.5": asdict(mcnemar(
            caught_events(gold, shipped, reports), caught_events(gold, model, reports))),
        "safety_adds": {"entries_flagged_by_terms_only": int(terms_only.sum()),
                        "crew_problems": int((terms_only & np.asarray(gold)).sum())},
        "rows_400": {name: {**asdict(alert_scores(sample_gold, sample(flagged),
                                                  list(frame["doc"][in_sample]))),
                            "intervals": entry_intervals(sample_gold, sample(flagged))}
                     for name, flagged in flags.items()},
    }
