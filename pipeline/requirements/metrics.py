"""Read results/metrics.json, which `make evaluate` writes from raw predictions.

Shape (optional keys may be missing):
  lift.<task>: metric, base, student, teacher, ci [lo, hi]
  clean_holdout: rows, rows_sha256, <task>.methods.<laptop|base>.n,
    <task>.lift: metric, base, student, ci [lo, hi]
  parity.<task>: share of rows where the laptop and the platform agree
  quantisation.<task>: f16, q8_0
  teacher_errors.<task>: teacher_wrong_rows, student_repeats_teacher, student_matches_crew
  latency_ms.<task>: median, p95
"""

import json
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from pipeline.config import TASKS

TaskNumbers = dict[str, dict[str, float]]
CONTESTANTS = ("teacher", "base", "student")
CLEAN_HOLDOUT = "clean_holdout"
# The clean holdout names the student by where it ran: the shipped Q8_0 on the laptop.
CLEAN_METHODS = ("laptop", "base")
METRIC_NAMES = {"mcc": "MCC"}
INTERVAL_ENDS = 2
SHARE_STEP = Decimal("0.1")
SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


class MetricsError(ValueError):
    """results/metrics.json is missing, unreadable or lacks a value a check needs."""


@dataclass(frozen=True)
class RowSet:
    """How many held-out rows every contestant was scored on, and a digest of which rows."""

    rows: int
    sha256: str


@dataclass(frozen=True)
class Lift:
    metric: str
    base: float
    student: float
    teacher: float

    @property
    def metric_name(self) -> str:
        return METRIC_NAMES.get(self.metric, self.metric)


@dataclass(frozen=True)
class CleanLift:
    """Base and student on the test-well entries that informed no choice."""

    metric: str
    base: float
    student: float
    ci: tuple[float, float]

    @property
    def metric_name(self) -> str:
        return METRIC_NAMES.get(self.metric, self.metric)


def load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise MetricsError(f"{path.name} not found")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as err:
        raise MetricsError(f"{path} is not valid JSON: {err}") from err
    if not isinstance(data, dict):
        raise MetricsError(f"{path} must hold a JSON object")
    return data


def section(data: dict[str, Any], key: str, task: str) -> dict[str, Any]:
    value = data.get(key, {}).get(task) if isinstance(data.get(key), dict) else None
    if not isinstance(value, dict):
        raise MetricsError(f"metrics.json has no {key}.{task}")
    return value


def number(values: dict[str, Any], key: str, where: str) -> float:
    value = values.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise MetricsError(f"metrics.json has no number {where}.{key}")
    return float(value)


def lift(data: dict[str, Any], task: str) -> Lift:
    values = section(data, "lift", task)
    where = f"lift.{task}"
    return Lift(metric=str(values.get("metric", "accuracy")),
                base=number(values, "base", where), student=number(values, "student", where),
                teacher=number(values, "teacher", where))


def per_task(data: dict[str, Any], key: str) -> dict[str, float]:
    """A section that holds one number per task, such as parity."""
    values = data.get(key)
    if not isinstance(values, dict):
        raise MetricsError(f"metrics.json has no {key}")
    return {task: number(values, task, key) for task in TASKS}


def task_numbers(data: dict[str, Any], key: str, fields: tuple[str, ...]) -> TaskNumbers:
    """A section that holds named numbers per task, such as quantisation."""
    return {task: {name: number(section(data, key, task), name, f"{key}.{task}")
                   for name in fields} for task in TASKS}


def _per_contestant(value: Any, where: str) -> set[Any]:
    """One shared value, or one per contestant; the set of the values found."""
    if isinstance(value, dict):
        missing = [c for c in CONTESTANTS if c not in value]
        if missing:
            raise MetricsError(f"metrics.json has no {where} for {', '.join(missing)}")
        return {value[c] for c in CONTESTANTS}
    if value is None:
        raise MetricsError(f"metrics.json has no {where}")
    return {value}


def scored_rows(data: dict[str, Any], task: str) -> RowSet:
    """The rows behind lift.<task>, refused unless every contestant used the same ones."""
    values = section(data, "lift", task)
    where = f"lift.{task}"
    counts = _per_contestant(values.get("rows"), f"{where}.rows")
    digests = _per_contestant(values.get("rows_sha256"), f"{where}.rows_sha256")
    if len(counts) != 1 or len(digests) != 1:
        raise MetricsError(f"{where}: the contestants were scored on different rows "
                           f"(counts {sorted(map(str, counts))}, {len(digests)} digests)")
    (count,), (digest,) = counts, digests
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise MetricsError(f"{where}.rows must be a positive whole number, got {count!r}")
    if not isinstance(digest, str) or not SHA256_HEX.match(digest):
        raise MetricsError(f"{where}.rows_sha256 must be a sha256 hex digest, got {digest!r}")
    return RowSet(count, digest)


def clean_rows(data: dict[str, Any]) -> RowSet:
    holdout = data.get(CLEAN_HOLDOUT)
    if not isinstance(holdout, dict):
        raise MetricsError(f"metrics.json has no {CLEAN_HOLDOUT}")
    count, digest = holdout.get("rows"), holdout.get("rows_sha256")
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise MetricsError(f"{CLEAN_HOLDOUT}.rows must be a positive whole number, got {count!r}")
    if not isinstance(digest, str) or not SHA256_HEX.match(digest):
        raise MetricsError(f"{CLEAN_HOLDOUT}.rows_sha256 must be a sha256 hex digest, "
                           f"got {digest!r}")
    return RowSet(count, digest)


def clean_lift(data: dict[str, Any], task: str) -> CleanLift:
    """clean_holdout.<task>.lift, refused unless base and student were scored on every row."""
    rows = clean_rows(data).rows
    where = f"{CLEAN_HOLDOUT}.{task}"
    holdout = section(data, CLEAN_HOLDOUT, task)
    methods = holdout.get("methods")
    for method in CLEAN_METHODS:
        scored = methods.get(method, {}).get("n") if isinstance(methods, dict) else None
        if scored != rows:
            raise MetricsError(f"{where}: {method} was scored on {scored} of {rows} rows")
    values = holdout.get("lift")
    if not isinstance(values, dict):
        raise MetricsError(f"metrics.json has no {where}.lift")
    interval = values.get("ci")
    if not (isinstance(interval, list) and len(interval) == INTERVAL_ENDS
            and all(isinstance(end, int | float) and not isinstance(end, bool)
                    for end in interval)):
        raise MetricsError(f"metrics.json has no interval {where}.lift.ci")
    return CleanLift(metric=str(values.get("metric", "accuracy")),
                     base=number(values, "base", f"{where}.lift"),
                     student=number(values, "student", f"{where}.lift"),
                     ci=(float(interval[0]), float(interval[1])))


def percent(part: int, whole: int) -> str:
    """part of whole as a percentage, rounded half up to one decimal: 395 of 400 is 98.8%."""
    if whole <= 0:
        raise MetricsError(f"a share needs a positive whole, got {whole}")
    return f"{(Decimal(part) * 100 / Decimal(whole)).quantize(SHARE_STEP, ROUND_HALF_UP)}%"


def count(values: dict[str, Any], key: str, where: str) -> int:
    value = values.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise MetricsError(f"metrics.json has no whole number {where}.{key}")
    return value
