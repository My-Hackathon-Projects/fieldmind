"""Scores of a classifier against the crews' labels on one set of rows.

An answer outside the label set (a model that writes prose) counts as wrong: it becomes the single
label INVALID, which is never a reference class, so it adds a false negative and no class of its
own. For problems it is also "not flagged", as an app would treat it. Macro-F1 averages over the
labels present in the gold set. The functions taking arrays are fast enough for the bootstrap.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from pipeline.data.labels import PROBLEM, PROBLEM_LABELS

INVALID = "__invalid__"


@dataclass(frozen=True)
class ClassScores:
    precision: float
    recall: float
    f1: float
    support: int


@dataclass(frozen=True)
class ActivityScores:
    n: int
    accuracy: float
    macro_f1: float
    invalid: int
    per_class: dict[str, ClassScores]


@dataclass(frozen=True)
class ProblemScores:
    n: int
    precision: float
    recall: float
    f1: float
    mcc: float
    accuracy: float
    tp: int
    fp: int
    fn: int
    tn: int
    invalid: int


def ratio(numerator: float, denominator: float) -> float:
    return float(numerator / denominator) if denominator else 0.0


def within_labels(predictions: Sequence[str], labels: Sequence[str]) -> list[str]:
    allowed = set(labels)
    return [p if p in allowed else INVALID for p in predictions]


def accuracy(gold: np.ndarray, pred: np.ndarray) -> float:
    return float(np.mean(gold == pred))


def macro_f1(gold: np.ndarray, pred: np.ndarray) -> float:
    f1s = []
    for label in np.unique(gold):
        tp = int(np.sum((gold == label) & (pred == label)))
        fp = int(np.sum((gold != label) & (pred == label)))
        fn = int(np.sum((gold == label) & (pred != label)))
        f1s.append(ratio(2 * tp, 2 * tp + fp + fn))
    return float(np.mean(f1s))


def activity_metrics(gold: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    return {"accuracy": accuracy(gold, pred), "macro_f1": macro_f1(gold, pred)}


def per_class(gold: Sequence[str], pred: Sequence[str],
              labels: Sequence[str]) -> dict[str, ClassScores]:
    g, p = np.asarray(gold), np.asarray(pred)
    result = {}
    for label in labels:
        tp = int(np.sum((g == label) & (p == label)))
        flagged, support = int(np.sum(p == label)), int(np.sum(g == label))
        result[label] = ClassScores(precision=ratio(tp, flagged), recall=ratio(tp, support),
                                    f1=ratio(2 * tp, flagged + support), support=support)
    return result


def activity_scores(gold: Sequence[str], predictions: Sequence[str],
                    labels: Sequence[str]) -> ActivityScores:
    pred = within_labels(predictions, labels)
    metrics = activity_metrics(np.asarray(gold), np.asarray(pred))
    return ActivityScores(n=len(gold), accuracy=metrics["accuracy"], macro_f1=metrics["macro_f1"],
                          invalid=pred.count(INVALID), per_class=per_class(gold, pred, labels))


def confusion(gold: np.ndarray, pred: np.ndarray,
              positive: str = PROBLEM) -> tuple[int, int, int, int]:
    """True positives, false positives, false negatives and true negatives of one class."""
    g, f = gold == positive, pred == positive
    return (int(np.sum(g & f)), int(np.sum(~g & f)), int(np.sum(g & ~f)),
            int(np.sum(~g & ~f)))


def _mcc(tp: int, fp: int, fn: int, tn: int) -> float:
    return ratio(tp * tn - fp * fn, math.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)))


def problem_metrics(gold: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    tp, fp, fn, tn = confusion(gold, pred)
    return {"precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
            "f1": ratio(2 * tp, 2 * tp + fp + fn), "mcc": _mcc(tp, fp, fn, tn),
            "accuracy": accuracy(gold, pred)}


def problem_scores(gold: Sequence[str], predictions: Sequence[str]) -> ProblemScores:
    pred = within_labels(predictions, PROBLEM_LABELS)
    g, p = np.asarray(gold), np.asarray(pred)
    tp, fp, fn, tn = confusion(g, p)
    metrics = problem_metrics(g, p)
    return ProblemScores(n=len(gold), precision=metrics["precision"], recall=metrics["recall"],
                         f1=metrics["f1"], mcc=metrics["mcc"], accuracy=metrics["accuracy"],
                         tp=tp, fp=fp, fn=fn, tn=tn, invalid=pred.count(INVALID))
