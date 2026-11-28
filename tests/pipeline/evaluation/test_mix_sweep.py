import json
from pathlib import Path

import pytest

from pipeline.data.context import model_input
from pipeline.data.distil_export import Row, read_rows
from pipeline.evaluation.mix_sweep import (
    Mix,
    build,
    build_mix,
    generated_rows,
    refuse_leaks,
    report_table,
    take,
    write_rows,
)

REAL = [Row(f"real {i}", "ok") for i in range(10)]
SYNTHETIC = [Row(f"syn {i}", "problem") for i in range(6)]


TEST = [Row(model_input("POOH from 3255 m to 1756 m.", ["Pumped slug."]), "ok")]


def test_generated_rows_are_the_ones_not_in_the_real_set() -> None:
    dataset = REAL[:4] + SYNTHETIC[:2]
    assert generated_rows(dataset, REAL, TEST) == SYNTHETIC[:2]


@pytest.mark.parametrize("user", [
    TEST[0].user,
    model_input("pooh  from 3255 M to\t1756 m.", ["Pumped slug."]),
    model_input("POOH from 3255 m to 1756 m.", ["Circulated hole clean."]),
    "POOH from 3255 m to 1756 m.",
    model_input("POOH from 3255 m to 1756 m", ["Pumped slug."]),
    model_input("POOH, from 3255 m to 1756 m!", ["Pumped slug."]),
    model_input("POOH from \uff13\uff12\uff15\uff15 m to 1756 m.", ["Pumped slug."]),
    model_input("POOH\u00a0from 3255\u2009m to 1756 m.", ["Pumped slug."]),
])
def test_generated_rows_that_match_a_test_row_are_dropped(
        user: str, capsys: pytest.CaptureFixture[str]) -> None:
    dataset = [Row(user, "problem"), *SYNTHETIC[:2]]
    assert generated_rows(dataset, REAL, TEST) == SYNTHETIC[:2]
    assert "dropped 1 generated rows" in capsys.readouterr().err


@pytest.mark.parametrize("user", [
    model_input("POOH from 3.255 m to 1756 m.", ["Pumped slug."]),
    model_input("POOH from 3255 m to 1757 m.", ["Pumped slug."]),
])
def test_generated_rows_that_differ_from_a_test_row_in_more_than_punctuation_are_kept(
        user: str) -> None:
    dataset = [Row(user, "problem")]
    assert generated_rows(dataset, REAL, TEST) == dataset


def write_task(distil: Path, real: list[Row]) -> None:
    write_rows(real, distil / "problem" / "train_real.jsonl")
    write_rows(TEST, distil / "problem" / "test.jsonl")


def test_a_real_training_row_that_matches_a_test_row_stops_the_build(tmp_path: Path) -> None:
    leaked = Row(model_input("POOH FROM 3255 m to 1756 m. ", ["Pumped slug."]), "ok")
    write_task(tmp_path / "distil", [*REAL, leaked])
    with pytest.raises(ValueError, match="1 real training rows"):
        build("problem", None, tmp_path / "distil", tmp_path / "mixes")
    assert not (tmp_path / "mixes").exists()


def test_a_real_row_that_differs_from_a_test_row_only_in_punctuation_keeps_the_split() -> None:
    near = Row(model_input("POOH from 3255 m to 1756 m", ["Pumped slug."]), "ok")
    refuse_leaks([*REAL, near], TEST)


def test_the_build_writes_the_real_only_mixes_without_a_generated_set(tmp_path: Path) -> None:
    real = [Row(f"real {i}", "ok") for i in range(5000)]
    write_task(tmp_path / "distil", real)
    build("problem", None, tmp_path / "distil", tmp_path / "mixes")
    assert sorted(p.name for p in (tmp_path / "mixes" / "problem").iterdir()) == [
        "real-1500", "real-5000"]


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
