import json
from pathlib import Path

import pytest

from pipeline.evaluation.laptop_runs import (
    MIB,
    QUANTISED,
    LaptopRuns,
    laptop_speed,
    local_file,
    probability_agreement,
    quantisation,
    read_laptop_runs,
)
from pipeline.evaluation.local_runs import RUNS_FILE
from pipeline.evaluation.scored_rows import ScoredSet

GOLD = ["ok", "problem", "ok", "problem"]
LATENCIES = [10.0, 20.0, 30.0, 40.0]


def write_run(folder: Path, name: str, predictions: list[str]) -> None:
    local_file(folder, name).write_text("".join(
        json.dumps({"gold": g, "prediction": p, "ms": ms}) + "\n"
        for g, p, ms in zip(GOLD, predictions, LATENCIES, strict=True)))


def record(name: str) -> dict[str, object]:
    return {"name": name, "model": f"models/{name}.gguf", "model_bytes": 2 * MIB,
            "model_sha256": "0" * 64, "load_average_before": [1.0, 1.0, 1.0],
            "load_average_after": [2.0, 1.5, 1.0]}


def test_laptop_runs_are_read_by_name_with_their_latencies(tmp_path: Path) -> None:
    (tmp_path / RUNS_FILE).write_text(json.dumps([record("problem-q8_0")]))
    write_run(tmp_path, "problem-q8_0", GOLD)
    laptop = read_laptop_runs(tmp_path)
    assert set(laptop.records) == {"problem-q8_0"}
    assert laptop.latencies("problem-q8_0") == LATENCIES
    assert laptop_speed(laptop) == {"problem-q8_0": {"median_ms": 25.0, "p95_ms": 30.0,
                                                     "file_mib": 2.0}}


def test_quantisation_compares_every_file_with_its_own_f16(tmp_path: Path) -> None:
    worse = ["ok", "ok", "ok", "problem"]
    predictions = {f"rerun_{v}": (worse if v == "q4_k_m" else GOLD) for v in QUANTISED}
    predictions["platform"] = GOLD
    names = [f"problem-{v}" for v in QUANTISED]
    for name in names:
        write_run(tmp_path, name, GOLD)
    laptop = LaptopRuns(tmp_path, {name: record(name) for name in names})
    scored = ScoredSet("problem", ["problem", "ok"], GOLD, predictions)

    result = quantisation(scored, laptop, "", "mcc", "platform")

    assert result["metric"] == "mcc"
    assert result["f16"] == 1.0
    assert result["q4_k_m"] < result["f16"]
    q4 = result["details"]["q4_k_m"]
    assert q4["agreement_with_f16"] == 0.75
    assert q4["agreement_with_platform"] == 0.75
    assert q4["mcnemar_against_f16"] == {"a_only": 0, "b_only": 1, "p_value": 1.0}
    assert q4["file_mib"] == 2.0
    assert q4["latency_ms"] == {"median": 25.0, "p95": 30.0}


def write_probabilities(path: Path, rows: list[tuple[str, float]]) -> Path:
    path.write_text("".join(json.dumps({"label": label, "p_problem": p}) + "\n"
                            for label, p in rows))
    return path


def test_probability_agreement_counts_labels_differences_and_threshold_crossings(
        tmp_path: Path) -> None:
    ours = write_probabilities(tmp_path / "ours.jsonl", [("ok", 0.10), ("problem", 0.60)])
    theirs = write_probabilities(tmp_path / "theirs.jsonl", [("ok", 0.30), ("problem", 0.55)])
    result = probability_agreement(ours, theirs, threshold=0.25)
    assert result["rows"] == 2
    assert result["labels_equal"] == 2
    assert result["largest_probability_difference"] == pytest.approx(0.2)
    assert result["other_side_of_threshold"] == 1


def test_probability_files_of_different_length_are_refused(tmp_path: Path) -> None:
    ours = write_probabilities(tmp_path / "ours.jsonl", [("ok", 0.1)])
    theirs = write_probabilities(tmp_path / "theirs.jsonl", [])
    with pytest.raises(ValueError, match="has 1 rows"):
        probability_agreement(ours, theirs, threshold=0.25)
