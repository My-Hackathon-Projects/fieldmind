import json
from pathlib import Path

import pytest

from pipeline.data.distil_export import Row, read_rows
from pipeline.evaluation.mix_sweep import (
    Mix,
    build_mix,
    generated_rows,
    report_table,
    take,
    write_rows,
)

REAL = [Row(f"real {i}", "ok") for i in range(10)]
SYNTHETIC = [Row(f"syn {i}", "problem") for i in range(6)]


def test_generated_rows_are_the_ones_not_in_the_real_set() -> None:
    dataset = REAL[:4] + SYNTHETIC[:2]
    assert generated_rows(dataset, REAL) == SYNTHETIC[:2]


def test_read_rows_skips_a_leading_system_message(tmp_path: Path) -> None:
    path = tmp_path / "train.jsonl"
    path.write_text(json.dumps({"messages": [
        {"role": "system", "content": "task"}, {"role": "user", "content": "RIH"},
        {"role": "assistant", "content": "ok"}]}) + "\n")
    assert read_rows(path) == [Row("RIH", "ok")]


def test_mix_sizes_and_none_means_all() -> None:
    mix = build_mix(Mix("m", None, 3), REAL, SYNTHETIC)
    assert sum(r in REAL for r in mix) == len(REAL)
    assert sum(r in SYNTHETIC for r in mix) == 3


def test_mixes_are_deterministic() -> None:
    mix = Mix("m", 5, 2)
    assert build_mix(mix, REAL, SYNTHETIC) == build_mix(mix, REAL, SYNTHETIC)


def test_asking_for_more_rows_than_exist_fails() -> None:
    with pytest.raises(ValueError, match="only 6 exist"):
        take(SYNTHETIC, 7, seed=1)


def test_written_rows_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "mix" / "train.jsonl"
    write_rows(REAL[:2], path)
    assert read_rows(path) == REAL[:2]


def test_report_table_has_one_row_per_mix() -> None:
    table = report_table({"real-1500": {"accuracy": 0.8, "f1": 0.4, "precision": 0.5,
                                        "recall": 0.333}}, positive="problem")
    assert table.splitlines()[2] == "| real-1500 | 0.800 | 0.400 | 0.500 | 0.333 |"
