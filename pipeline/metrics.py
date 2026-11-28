"""Scores shared by the baselines and the model benchmark."""

from collections.abc import Sequence

from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score


def scores(y_true: Sequence[str], y_pred: Sequence[str],
           positive: str | None = None) -> dict[str, float]:
    """Accuracy and macro-F1; with a positive class, also its F1, precision and recall."""
    result = {
        "n": float(len(y_true)),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
    }
    if positive is not None:
        result["f1"] = float(f1_score(y_true, y_pred, pos_label=positive, zero_division=0))
        result["precision"] = float(precision_score(y_true, y_pred, pos_label=positive,
                                                    zero_division=0))
        result["recall"] = float(recall_score(y_true, y_pred, pos_label=positive, zero_division=0))
    return {k: round(v, 4) for k, v in result.items()}
