"""Scores of a predictions file as one flat dictionary, for the command-line reports.

The label set is the one in the gold labels: a prediction outside it (a model that answers with
prose) counts as wrong and never adds a class of its own to the macro average.
"""

from collections.abc import Sequence

import numpy as np

from pipeline.evaluation.classification import activity_metrics, confusion, ratio

DECIMALS = 4


def scores(y_true: Sequence[str], y_pred: Sequence[str],
           positive: str | None = None) -> dict[str, float]:
    """Accuracy and macro-F1 over the reference labels; with a positive class, its F1,
    precision and recall."""
    if not y_true or len(y_true) != len(y_pred):
        raise ValueError(f"cannot score {len(y_pred)} predictions against {len(y_true)} labels; "
                         "both must be the same, non-zero length")
    gold, pred = np.asarray(y_true), np.asarray(y_pred)
    result = {"n": float(len(y_true)), **activity_metrics(gold, pred)}
    if positive is not None:
        tp, fp, fn, _ = confusion(gold, pred, positive)
        result["f1"] = ratio(2 * tp, 2 * tp + fp + fn)
        result["precision"] = ratio(tp, tp + fp)
        result["recall"] = ratio(tp, tp + fn)
    return {k: round(v, DECIMALS) for k, v in result.items()}
