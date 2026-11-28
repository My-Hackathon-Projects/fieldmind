"""Does a student repeat its teacher's mistakes, or follow the crews' labels?

On the rows where the teacher is wrong, a model either gives the teacher's wrong label, the crew's
label, or a third label. Scoring a model that never saw the teacher (TF-IDF trained on the crews'
labels) the same way gives the rate at which two models agree on a hard row by chance.
"""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class ErrorCopying:
    teacher_wrong_rows: int
    repeats_teacher: int
    matches_crew: int
    other_label: int
    repeats_teacher_share: float
    matches_crew_share: float
    other_share: float


def _check_lengths(gold: Sequence[str], *runs: Sequence[str]) -> None:
    for run in runs:
        if len(run) != len(gold):
            raise ValueError(f"predictions have {len(run)} rows, the gold labels {len(gold)}")


def consistent_errors(gold: Sequence[str], teacher_runs: Sequence[Sequence[str]]) -> list[int]:
    """Rows where every teacher run gives the same wrong label: the teacher's own mistake, not a
    sampling accident, and so the kind of mistake its generated rows would carry."""
    _check_lengths(gold, *teacher_runs)
    return [i for i, label in enumerate(gold)
            if len({run[i] for run in teacher_runs}) == 1 and teacher_runs[0][i] != label]


def error_copying(gold: Sequence[str], teacher: Sequence[str], model: Sequence[str],
                  rows: Sequence[int]) -> ErrorCopying:
    _check_lengths(gold, teacher, model)
    right = [i for i in rows if teacher[i] == gold[i]]
    if right:
        raise ValueError(f"the teacher is right on rows {right[:5]}; pass only its errors")
    repeats = sum(model[i] == teacher[i] for i in rows)
    crew = sum(model[i] == gold[i] for i in rows)
    other = len(rows) - repeats - crew
    total = len(rows)
    return ErrorCopying(
        teacher_wrong_rows=total, repeats_teacher=repeats, matches_crew=crew, other_label=other,
        repeats_teacher_share=repeats / total if total else 0.0,
        matches_crew_share=crew / total if total else 0.0,
        other_share=other / total if total else 0.0)
