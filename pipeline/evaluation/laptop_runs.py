"""Scores and speed of our own laptop runs (pipeline.evaluation.local_runs)."""

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pipeline.evaluation.local_eval import latency_ms
from pipeline.evaluation.local_runs import QUANTISATIONS
from pipeline.evaluation.scored_rows import ScoredSet, agreement
from pipeline.evaluation.significance import mcnemar
from pipeline.evaluation.sources import read_predictions, relative

MIB = 1 << 20
QUANTISED = ("f16", "q8_0", *(kind.lower() for kind in QUANTISATIONS))


def local_file(local: Path, name: str) -> Path:
    return local / f"{name}.jsonl"


def quantisation(scored: ScoredSet, prefix: str, metric: str, local: Path,
                 runs: dict[str, Any], reference: str) -> dict[str, Any]:
    """Each quantisation of one model on the scored rows, against its own F16 file."""
    f16 = f"rerun_{prefix}f16"
    result: dict[str, Any] = {"metric": metric}
    details = {}
    for variant in QUANTISED:
        key = f"rerun_{prefix}{variant}"
        result[variant] = scored.metrics(key)[metric]
        name = f"{scored.task}-{prefix}{variant}"
        details[variant] = {
            "accuracy": scored.metrics(key)["accuracy"],
            "agreement_with_f16": agreement(scored.predictions[key], scored.predictions[f16]),
            f"agreement_with_{reference}": agreement(scored.predictions[key],
                                                     scored.predictions[reference]),
            "mcnemar_against_f16": asdict(mcnemar(scored.correct(key), scored.correct(f16))),
            "file_mib": runs[name]["model_bytes"] / MIB,
            "file": relative(Path(runs[name]["model"]), local),
            "sha256": runs[name]["model_sha256"],
            "latency_ms": latency_ms(read_predictions(local_file(local, name)).latencies_ms or []),
        }
    result["details"] = details
    return result


def probability_agreement(ours: Path, theirs: Path, threshold: float) -> dict[str, Any]:
    a = [json.loads(line) for line in ours.read_text().splitlines()]
    b = [json.loads(line) for line in theirs.read_text().splitlines()]
    if len(a) != len(b):
        raise ValueError(f"{ours} has {len(a)} rows, {theirs} has {len(b)}")
    return {"rows": len(a),
            "labels_equal": sum(x["label"] == y["label"] for x, y in zip(a, b, strict=True)),
            "largest_probability_difference": max(abs(x["p_problem"] - y["p_problem"])
                                                  for x, y in zip(a, b, strict=True)),
            "other_side_of_threshold": sum((x["p_problem"] >= threshold)
                                           != (y["p_problem"] >= threshold)
                                           for x, y in zip(a, b, strict=True))}


def laptop_speed(local: Path, runs: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Median and p95 milliseconds and file size of each of our laptop runs."""
    speed = {}
    for name, record in runs.items():
        latency = latency_ms(read_predictions(local_file(local, name)).latencies_ms or [])
        speed[name] = {"median_ms": latency["median"], "p95_ms": latency["p95"],
                       "file_mib": record["model_bytes"] / MIB}
    return speed
