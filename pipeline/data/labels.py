"""Targets for the two classifiers: problem detection and activity code."""

import re

import pandas as pd

PROBLEM, OK, OTHER = "problem", "ok", "other"
PROBLEM_LABELS = (PROBLEM, OK)
SUCCESS = "success"
FAIL = "fail"


def problem_labels(state: pd.Series, state_detail: pd.Series) -> pd.Series:
    """The crew's own flags: the step failed, or its detail is anything but 'success'."""
    failed = state.fillna("").str.lower().eq(FAIL)
    not_success = ~state_detail.fillna(SUCCESS).str.lower().isin([SUCCESS, ""])
    return (failed | not_success).map({True: PROBLEM, False: OK})


def slug(code: str) -> str:
    """'drilling -- bop/wellhead equipment' -> 'drilling_bop_wellhead_equipment'."""
    return re.sub(r"[^a-z0-9]+", "_", code.lower()).strip("_") or "unknown"


def choose_activity_labels(train_codes: pd.Series, top_k: int) -> dict[str, str]:
    """The top_k codes by train frequency. Held-out labels never shape the targets."""
    return {code: slug(code) for code in train_codes.value_counts().head(top_k).index}


def low_test_support(test_labels: pd.Series, labels: list[str], min_rows: int) -> dict[str, int]:
    """Labels with fewer than min_rows test rows: their scores are noisy and must be reported so."""
    counts = test_labels.value_counts()
    return {label: int(counts.get(label, 0)) for label in labels
            if counts.get(label, 0) < min_rows}


def activity_labels(codes: pd.Series, mapping: dict[str, str]) -> pd.Series:
    return codes.map(mapping).fillna(OTHER)


def label_list(mapping: dict[str, str]) -> list[str]:
    return [*sorted(set(mapping.values())), OTHER]
