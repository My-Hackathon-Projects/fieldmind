"""Scores shared by the baselines and the model benchmark.

A prediction outside the label set (a model that answers with prose) counts as wrong; it never adds
a class of its own to the macro average.
"""

from collections.abc import Sequence

from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score

DECIMALS = 4


def scores(y_true: Sequence[str], y_pred: Sequence[str],
           positive: str | None = None) -> dict[str, float]:
    """Accuracy and macro-F1 over the reference labels; with a positive class, its F1,
    precision and recall."""
    reference = sorted(set(y_true))
    result = {
        "n": float(len(y_true)),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, labels=reference, average="macro",
                                   zero_division=0)),
    }
    if positive is not None:
        only = [positive]
        result["f1"] = float(f1_score(y_true, y_pred, labels=only, average="micro",
                                      zero_division=0))
        result["precision"] = float(precision_score(y_true, y_pred, labels=only,
                                                    average="micro", zero_division=0))
        result["recall"] = float(recall_score(y_true, y_pred, labels=only, average="micro",
                                              zero_division=0))
    return {k: round(v, DECIMALS) for k, v in result.items()}
