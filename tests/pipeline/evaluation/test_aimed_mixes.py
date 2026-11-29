from pathlib import Path

import pandas as pd
import pytest

from pipeline.data.context import model_input
from pipeline.data.distil_export import Row, read_rows
from pipeline.evaluation.aimed_mixes import (
    FORMAT,
    GUARDED,
    NOT_A_LABEL,
    UPPER_CASE,
    AimedMix,
    Places,
    aimed_rows,
    build,
    is_upper_case,
    ladder,
)
from pipeline.evaluation.mix_sweep import write_rows

EARLIER = ["Drilled 8 1/2 in hole from 2850 m to 2910 m.", "Circulated bottoms up, 2200 lpm."]
GOOD = Row(model_input("Took 30 MT overpull at 2840 m, worked pipe free.", EARLIER), "problem")
TEST_WELL_LINE = "Flow checked well on trip tank for 15 min."
VALIDATION_LINE = "Pressure tested casing to 250 bar for 10 min."


def generated(entry: str, answer: str = "ok", earlier: list[str] = EARLIER) -> Row:
    return Row(model_input(entry, earlier), answer)


@pytest.mark.parametrize("line", ["RIH WITH 8 1/2 IN BHA TO 2850 M.",
                                  "POOH W/ BHA, OVERPULL 25 MT"])
def test_lines_in_upper_case_are_found(line: str) -> None:
    assert is_upper_case(line)


@pytest.mark.parametrize("line", ["P/U and M/U EZSV RT.", "M/U BHA. RIH.",
                                  "RIH with 8 1/2 in BHA on 5 in DP to 2850 m MD."])
def test_abbreviations_and_sentence_case_are_not_upper_case(line: str) -> None:
    assert not is_upper_case(line)


@pytest.mark.parametrize(("row", "reason"), [
    (Row(GOOD.user, "Problem"), NOT_A_LABEL),
    (Row(GOOD.user, "problem."), NOT_A_LABEL),
    (Row(GOOD.user, " problem"), NOT_A_LABEL),
    (generated("Held kick drill.", earlier=EARLIER[:1]), FORMAT),
    (Row(GOOD.user.replace("Entry to classify:", "Entry to classiffy:"), "problem"), FORMAT),
    (Row(GOOD.user + "\nExtra line.", "problem"), FORMAT),
    (generated("HELD KICK DRILL WITH THE DRILL CREW."), UPPER_CASE),
    (generated("Held kick drill.", earlier=[EARLIER[0], "CIRCULATED BOTTOMS UP, 2200 LPM."]),
     UPPER_CASE),
    (generated("flow checked well on trip tank for 15 min"), GUARDED),
    (generated("Held kick drill.", earlier=[VALIDATION_LINE.lower(), EARLIER[1]]),
     GUARDED),
])
def test_generated_rows_are_dropped_for_each_reason(row: Row, reason: str) -> None:
    kept, dropped = aimed_rows([row, GOOD], [], [TEST_WELL_LINE, VALIDATION_LINE])
    assert kept == [GOOD]
    assert dropped == {reason: 1}


def test_real_rows_in_a_generated_dataset_are_not_counted_as_drops() -> None:
    real = Row(model_input("Drilled ahead to 2950 m.", EARLIER), "ok")
    kept, dropped = aimed_rows([real, GOOD], [real], [])
    assert kept == [GOOD]
    assert not dropped


def test_every_smaller_top_up_is_the_start_of_the_larger_one() -> None:
    rows = [generated(f"Drilled ahead to {2000 + i} m.") for i in range(50)]
    ordered = ladder(rows)
    assert sorted(ordered, key=rows.index) == rows
    assert ordered == ladder(rows)
    assert ordered != rows


def entries() -> pd.DataFrame:
    """Two training reports (one in a validation slot) and one test-well report."""
    def report(doc: str, well: str, split: str, comments: list[str]) -> list[dict[str, str]]:
        return [{"doc": doc, "well": well, "wellbore": well, "split": split, "comment": c,
                 "t_start": f"2010-01-01T0{i}:00:00Z", "problem": "ok",
                 "input": model_input(c, comments[max(0, i - 2):i])}
                for i, c in enumerate(comments)]

    rows = (report("a", "NO 15/9-F-1", "train", ["Drilled to 1000 m.", "Tripped out."])
            + report("v", "NO 15/9-F-5 A", "train", [VALIDATION_LINE, "Laid out BHA."])
            + report("t", "NO 15/9-F-11", "test", [TEST_WELL_LINE]))
    return pd.DataFrame(rows)


def places(root: Path) -> Places:
    return Places(root / "activities.parquet", root / "distil", root / "mixes")


def test_build_writes_selection_mixes_without_validation_rows_and_final_mixes_with_all(
        tmp_path: Path) -> None:
    frame = entries()
    frame.to_parquet(tmp_path / "activities.parquet")
    train = frame[frame["split"] == "train"]
    real = [Row(text, label) for text, label in zip(train["input"], train["problem"],
                                                    strict=True)]
    locked = [Row(frame["input"].iloc[-1], "ok")]
    write_rows(real, tmp_path / "distil" / "problem" / "train_real.jsonl")
    write_rows(locked, tmp_path / "distil" / "problem" / "test.jsonl")
    aimed = [GOOD, generated("Held kick drill."), generated(TEST_WELL_LINE)]
    write_rows(real + aimed, tmp_path / "generated.jsonl")
    mixes = (AimedMix("sel", selection=True, aimed=2), AimedMix("all", selection=False, aimed=1))

    build(tmp_path / "generated.jsonl", places(tmp_path), mixes, test_rows=1)

    out = tmp_path / "mixes" / "problem"
    kept = read_rows(out / "aimed-rows.jsonl")
    assert sorted(kept, key=aimed.index) == aimed[:2]
    validation = set(frame[frame["wellbore"] == "NO 15/9-F-5 A"]["input"])
    selection = read_rows(out / "sel" / "train.jsonl")
    assert len(selection) == 2 + 2
    assert not {r.user for r in selection} & validation
    assert {r.user for r in read_rows(out / "sel" / "test.jsonl")} <= validation
    final = read_rows(out / "all" / "train.jsonl")
    assert {r.user for r in final} == {r.user for r in real} | {kept[0].user}
    assert read_rows(out / "all" / "test.jsonl") == locked


def test_build_refuses_a_top_up_larger_than_the_kept_rows(tmp_path: Path) -> None:
    frame = entries()
    frame.to_parquet(tmp_path / "activities.parquet")
    write_rows([], tmp_path / "distil" / "problem" / "train_real.jsonl")
    write_rows([], tmp_path / "distil" / "problem" / "test.jsonl")
    write_rows([GOOD], tmp_path / "generated.jsonl")
    with pytest.raises(ValueError, match="needs 2 generated rows, 1 were kept"):
        build(tmp_path / "generated.jsonl", places(tmp_path),
              (AimedMix("sel", selection=True, aimed=2),), test_rows=1)
