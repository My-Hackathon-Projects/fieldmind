"""Scores of every method on the same scored rows: point values with 95% intervals, paired
differences with exact McNemar tests, laptop parity, teacher error copying and label support."""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from pipeline.evaluation.classification import (
    activity_metrics,
    activity_scores,
    macro_f1,
    per_class,
    problem_metrics,
    problem_scores,
    within_labels,
)
from pipeline.evaluation.significance import bootstrap_intervals, mcnemar
from pipeline.evaluation.teacher_bias import consistent_errors, error_copying

ACTIVITY, PROBLEM_TASK = "activity", "problem"
# Accuracy for activity: what a user feels, with a narrow interval. MCC for problems: 0 for any
# constant or chance detector whatever the problem rate, unlike accuracy (always "ok" scores
# 0.86) or F1 (always "problem" scores 0.25 at a 14% problem rate).
HEADLINE = {ACTIVITY: "accuracy", PROBLEM_TASK: "mcc"}
INTERVAL_METRICS = {ACTIVITY: ("accuracy", "macro_f1"),
                    PROBLEM_TASK: ("precision", "recall", "f1", "mcc", "accuracy")}
# The scores shown per contestant and per ablation variant.
SUMMARY_METRICS = {ACTIVITY: ("accuracy", "macro_f1"),
                   PROBLEM_TASK: ("f1", "precision", "recall", "mcc")}
# Labels with fewer scored rows than this swing macro-F1 by a whole row's worth.
MIN_SUPPORT = 4


@dataclass(frozen=True)
class ScoredSet:
    """Gold labels of the scored rows and each method's predictions on them, in row order."""

    task: str
    labels: list[str]
    gold: list[str]
    predictions: dict[str, list[str]]

    def clean(self, method: str) -> np.ndarray:
        return np.asarray(within_labels(self.predictions[method], self.labels))

    def metrics(self, method: str, rows: np.ndarray | None = None) -> dict[str, float]:
        gold, pred = np.asarray(self.gold), self.clean(method)
        if rows is not None:
            gold, pred = gold[rows], pred[rows]
        score = activity_metrics if self.task == ACTIVITY else problem_metrics
        return score(gold, pred)

    def correct(self, method: str) -> list[bool]:
        return [bool(c) for c in self.clean(method) == np.asarray(self.gold)]

    def subset(self, rows: Sequence[int]) -> "ScoredSet":
        """The same methods on the given rows only, in that order."""
        return ScoredSet(self.task, self.labels, [self.gold[i] for i in rows],
                         {m: [p[i] for i in rows] for m, p in self.predictions.items()})


def method_scores(scored: ScoredSet, method: str) -> dict[str, Any]:
    """Point scores, the invalid count and 95% intervals of the task's metrics."""
    if scored.task == ACTIVITY:
        activity = asdict(activity_scores(scored.gold, scored.predictions[method], scored.labels))
        activity.pop("per_class")
        point: dict[str, Any] = activity
    else:
        point = asdict(problem_scores(scored.gold, scored.predictions[method]))
    keep = INTERVAL_METRICS[scored.task]
    point["ci"] = bootstrap_intervals(
        lambda rows: {k: v for k, v in scored.metrics(method, rows).items() if k in keep},
        len(scored.gold))
    return point


def comparison(scored: ScoredSet, a: str, b: str) -> dict[str, Any]:
    """a minus b on each metric with its paired interval, and McNemar on per-row correctness."""
    keep = INTERVAL_METRICS[scored.task]

    def differences(rows: np.ndarray | None = None) -> dict[str, float]:
        on_a, on_b = scored.metrics(a, rows), scored.metrics(b, rows)
        return {k: on_a[k] - on_b[k] for k in keep}

    intervals = bootstrap_intervals(differences, len(scored.gold))
    return {"differences": {k: {"difference": v, "ci": intervals[k]}
                            for k, v in differences().items()},
            "mcnemar": asdict(mcnemar(scored.correct(a), scored.correct(b)))}


def mean_metrics(scored: ScoredSet, methods: Sequence[str]) -> dict[str, float]:
    runs = [scored.metrics(m) for m in methods]
    return {k: float(np.mean([run[k] for run in runs])) for k in runs[0]}


def lift(scored: ScoredSet, base: str, student: str,
         teacher_runs: Sequence[str] = ()) -> dict[str, Any]:
    """The student against the base on the task's headline metric; the teacher's mean is added
    when teacher runs exist on these rows."""
    metric = HEADLINE[scored.task]
    test = comparison(scored, student, base)
    base_value, student_value = scored.metrics(base)[metric], scored.metrics(student)[metric]
    student_ci = bootstrap_intervals(lambda rows: {metric: scored.metrics(student, rows)[metric]},
                                     len(scored.gold))[metric]
    return {"metric": metric, "base": base_value, "student": student_value,
            "teacher": mean_metrics(scored, teacher_runs)[metric] if teacher_runs else None,
            "difference": test["differences"][metric]["difference"],
            "ci": test["differences"][metric]["ci"], "student_ci": student_ci,
            # A ratio of correlations means nothing, so only an accuracy lift gets one.
            "relative": ((student_value - base_value) / base_value
                         if metric == "accuracy" and base_value > 0 else None),
            "mcnemar_p": test["mcnemar"]["p_value"]}


def rows_digest(positions: Sequence[int]) -> str:
    """sha256 of the sorted row positions joined by commas: two results with the same digest
    were scored on the same rows."""
    return hashlib.sha256(",".join(str(p) for p in sorted(positions)).encode()).hexdigest()


def agreement(a: Sequence[str], b: Sequence[str]) -> float:
    """Share of rows where two prediction lists give the same label."""
    if len(a) != len(b):
        raise ValueError(f"row counts differ: {len(a)} and {len(b)}")
    return sum(x == y for x, y in zip(a, b, strict=True)) / len(a)


def teacher_errors(scored: ScoredSet, teacher_runs: Sequence[str], student: str,
                   references: Sequence[str]) -> dict[str, Any]:
    """On the teacher's consistent errors, how the student and models that never saw the
    teacher's output answer; also per teacher run."""
    teachers = [scored.predictions[run] for run in teacher_runs]
    rows = consistent_errors(scored.gold, teachers)

    def shares(model: str, teacher: Sequence[str], on: Sequence[int]) -> dict[str, Any]:
        return asdict(error_copying(scored.gold, teacher, scored.predictions[model], on))

    student_result = shares(student, teachers[0], rows)
    per_run = {}
    for run, teacher in zip(teacher_runs, teachers, strict=True):
        wrong = [i for i, (t, g) in enumerate(zip(teacher, scored.gold, strict=True)) if t != g]
        per_run[run] = shares(student, teacher, wrong)

    def repeats(model: str) -> list[bool]:
        return [scored.predictions[model][i] == teachers[0][i] for i in rows]

    return {"teacher_wrong_rows": student_result["teacher_wrong_rows"],
            "student_repeats_teacher": student_result["repeats_teacher_share"],
            "student_matches_crew": student_result["matches_crew_share"],
            "student_other": student_result["other_share"],
            "student": student_result,
            "references": {ref: {**shares(ref, teachers[0], rows),
                                 "repeat_mcnemar_student_vs_reference": asdict(
                                     mcnemar(repeats(student), repeats(ref)))}
                           for ref in references},
            "per_teacher_run": per_run}


def support(scored: ScoredSet) -> dict[str, int]:
    return {label: scored.gold.count(label) for label in scored.labels}


def supported_macro_f1(scored: ScoredSet, method: str) -> float:
    """Macro-F1 over the labels with at least MIN_SUPPORT scored rows."""
    counts = support(scored)
    keep = np.isin(np.asarray(scored.gold), [k for k, n in counts.items() if n >= MIN_SUPPORT])
    gold, pred = np.asarray(scored.gold)[keep], scored.clean(method)[keep]
    return macro_f1(gold, pred)


def fragile_labels(scored: ScoredSet, methods: Sequence[str]) -> dict[str, Any]:
    counts = support(scored)
    return {"min_support": MIN_SUPPORT,
            "labels_below_min_support": {k: n for k, n in counts.items() if n < MIN_SUPPORT},
            "macro_f1_supported_labels": {m: supported_macro_f1(scored, m) for m in methods}}


def synthetic_top_up(scored: ScoredSet, real_runs: Sequence[str],
                     top_up_runs: Sequence[str]) -> dict[str, Any]:
    """Every real row against every real row plus 500 synthetic rows, two training runs each."""
    rare = [k for k, n in support(scored).items() if 0 < n < MIN_SUPPORT]

    def summary(run: str) -> dict[str, Any]:
        classes = per_class(scored.gold, list(scored.clean(run)), scored.labels)
        return {**scored.metrics(run), "macro_f1_supported_labels": supported_macro_f1(scored, run),
                "f1_rare_labels": {k: classes[k].f1 for k in rare}}

    def means(runs: Sequence[str]) -> dict[str, float]:
        rows = [summary(r) for r in runs]
        return {k: float(np.mean([r[k] for r in rows])) for k in
                ("accuracy", "macro_f1", "macro_f1_supported_labels")}

    return {"rare_labels": rare,
            "real": {run: summary(run) for run in real_runs},
            "real_plus_500": {run: summary(run) for run in top_up_runs},
            "mean_real": means(real_runs), "mean_real_plus_500": means(top_up_runs)}


def per_class_table(scored: ScoredSet, methods: Mapping[str, str]) -> dict[str, Any]:
    return {name: {k: asdict(v) for k, v in
                   per_class(scored.gold, list(scored.clean(method)), scored.labels).items()}
            for name, method in methods.items()}


def holdout_scores(scored: ScoredSet, base: str, student: str,
                   references: Sequence[str]) -> dict[str, Any]:
    """Scores with intervals, the student's lift over the base, and the student against each
    reference, on rows that informed no choice."""
    return {"methods": {m: method_scores(scored, m) for m in (student, base, *references)},
            "lift": lift(scored, base, student),
            "comparisons": {f"{student}_vs_{ref}": comparison(scored, student, ref)
                            for ref in references}}
