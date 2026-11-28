"""Counts of the prepared data behind every score: entries, wells and labels per split."""

from collections.abc import Sequence
from typing import Any

import pandas as pd

from pipeline.data.labels import PROBLEM
from pipeline.data.split import TEST, TRAIN


def data_summary(entries: pd.DataFrame, test: pd.DataFrame,
                 positions: Sequence[int]) -> dict[str, Any]:
    scored = test.iloc[list(positions)]
    parts = {TRAIN: entries[entries["split"] == TRAIN], TEST: test, "scored": scored}
    return {
        "entries": {name: len(part) for name, part in parts.items()},
        "reports": {name: int(part["doc"].nunique()) for name, part in parts.items()},
        "wellbores": {name: sorted(part["wellbore"].unique()) for name, part in parts.items()
                      if name != "scored"},
        "problem_share": {name: float((part["problem"] == PROBLEM).mean())
                          for name, part in parts.items()},
        "activity_labels": {name: {str(k): int(v) for k, v in
                                   part["label"].value_counts().sort_index().items()}
                            for name, part in parts.items()},
    }
