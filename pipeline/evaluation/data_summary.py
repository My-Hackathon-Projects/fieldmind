"""Counts of the data behind every score: what the preparation kept and dropped, and entries,
wells and labels per split."""

from collections.abc import Sequence
from typing import Any

import pandas as pd

from pipeline.config import PrepareConfig
from pipeline.data.clean import clean_entries
from pipeline.data.labels import PROBLEM
from pipeline.data.load import explode_activities, read_reports
from pipeline.data.split import TEST, TRAIN, assign_split, holdout_slots, training_entries


def data_summary(entries: pd.DataFrame, test: pd.DataFrame,
                 positions: Sequence[int]) -> dict[str, Any]:
    scored = test.iloc[list(positions)]
    parts = {TRAIN: training_entries(entries), TEST: test, "scored": scored}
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


def removal_masks(entries: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """The rows pipeline.data.split.remove_leaks drops, as two masks: training rows whose
    comment repeats a test comment (ignoring case), and later repeats of a comment within a split.
    A test checks that remove_leaks keeps exactly the rows outside both."""
    key = entries["comment"].str.lower()
    is_test = entries["split"] == TEST
    leaked = ~is_test & key.isin(set(key[is_test]))
    duplicate = entries.assign(_key=key).duplicated(subset=["split", "_key"])
    return leaked, duplicate & ~leaked


def preparation_counts(cfg: PrepareConfig) -> dict[str, Any]:
    """Re-run the preparation steps of make data in memory, writing nothing, and count them."""
    reports = read_reports(cfg.raw_dir)
    raw = explode_activities(reports)
    cleaned = clean_entries(raw, cfg.min_comment_chars, cfg.max_entry_hours)
    held_out = holdout_slots(cleaned, cfg.test_fraction)
    cleaned["split"] = assign_split(cleaned, held_out)
    leaked, duplicate = removal_masks(cleaned)
    is_test = cleaned["split"] == TEST
    kept = cleaned[~leaked & ~duplicate]
    return {"reports": len(reports), "raw_entries": len(raw), "cleaned_entries": len(cleaned),
            "dropped_short": len(raw) - len(cleaned), "held_out_slots": held_out,
            "dropped_repeating_a_test_comment": int(leaked.sum()),
            "dropped_repeats_within_split": {TRAIN: int((duplicate & ~is_test).sum()),
                                             TEST: int((duplicate & is_test).sum())},
            "kept_entries": len(kept), "kept_reports": int(kept["doc"].nunique())}
