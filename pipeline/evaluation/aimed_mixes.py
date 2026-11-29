"""Training mixes for the aimed problem top-up: the crews' rows plus generated rows aimed at
kicks, stuck pipe, losses, overpull, failed operations and their ok look-alikes.

Run:
  python -m pipeline.evaluation.aimed_mixes build --generated <downloaded train.jsonl>
      writes data/mixes/problem/<mix>/{train,test}.jsonl for every mix in MIXES and the kept
      generated rows, in ladder order, to data/mixes/problem/aimed-rows.jsonl

Selection mixes leave out the four validation well slots (problem_alerts.VALIDATION_SLOTS), so
each candidate is scored on training-well entries it never trained on, and their test.jsonl is a
sample of those slots, so the platform scores them there and never on a test well. The final mixes
hold every real training row and the locked test sample, as the shipped model's Dataset did. A
generated row is kept only when its answer is a label, its input has the trained format with two
earlier entries, no line is in upper case, and no line repeats a test-well or validation-slot
entry (compared with mix_sweep.rewrite_key).
"""

import argparse
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from pipeline.config import ACTIVITIES_FILE, DISTIL_DIR, MIXES_DIR
from pipeline.data.distil_export import Row, read_rows
from pipeline.data.labels import PROBLEM, PROBLEM_LABELS
from pipeline.data.split import held_out_entries
from pipeline.evaluation.mix_sweep import (
    SEED,
    Mix,
    build_mix,
    refuse_leaks,
    rewrite_key,
    take,
    write_rows,
)
from pipeline.evaluation.problem_alerts import validation_entries

TRAINED_FORMAT = re.compile(r"Earlier entries in this report:\n1\. (?P<first>[^\n]+)\n"
                            r"2\. (?P<second>[^\n]+)\n\nEntry to classify:\n(?P<entry>[^\n]+)")
# A line is upper case when at least this share of its letters are capitals; shorter lines have
# too few letters to tell an all-caps entry from one made of abbreviations ("M/U BHA. RIH.").
# On the training wells no line below the share is all caps and none above it is in sentence case.
UPPER_SHARE = 0.8
MIN_LETTERS = 12
SELECTION_TEST_ROWS = 400
AIMED_ROWS_FILE = "aimed-rows.jsonl"
TASK = PROBLEM

NOT_A_LABEL, FORMAT, UPPER_CASE, REAL_ROW, GUARDED = (
    "answer is not exactly a label", "input is not in the trained format",
    "a line is in upper case", "repeats a real training row",
    "a line repeats a test-well or validation-slot entry")


@dataclass(frozen=True)
class AimedMix:
    """Real rows (without the validation slots for selection), the first `aimed` kept generated
    rows, and the test file: a validation-slot sample for selection, the locked test otherwise."""

    name: str
    selection: bool
    aimed: int


MIXES = (
    AimedMix("aimed-sel-real", selection=True, aimed=0),
    AimedMix("aimed-sel-real-500", selection=True, aimed=500),
    AimedMix("aimed-sel-real-1000", selection=True, aimed=1000),
    AimedMix("aimed-all-real-500", selection=False, aimed=500),
    AimedMix("aimed-all-real-1000", selection=False, aimed=1000),
)


def is_upper_case(line: str) -> bool:
    letters = [c for c in line if c.isalpha()]
    if len(letters) < MIN_LETTERS:
        return False
    return sum(c.isupper() for c in letters) / len(letters) >= UPPER_SHARE


def input_lines(user: str) -> list[str] | None:
    """The two earlier entries and the entry, or None when the input is not in the format."""
    found = TRAINED_FORMAT.fullmatch(user)
    return None if found is None else [found["first"], found["second"], found["entry"]]


def drop_reason(row: Row, real_users: set[str], guarded: set[str]) -> str | None:
    if row.user in real_users:
        return REAL_ROW
    if row.answer not in PROBLEM_LABELS:
        return NOT_A_LABEL
    lines = input_lines(row.user)
    if lines is None:
        return FORMAT
    if any(is_upper_case(line) for line in lines):
        return UPPER_CASE
    if any(rewrite_key(line) in guarded for line in lines):
        return GUARDED
    return None


def aimed_rows(dataset_rows: Sequence[Row], real: Sequence[Row],
               guarded_texts: Iterable[str]) -> tuple[list[Row], Counter[str]]:
    """The generated rows that pass every check, in dataset order, and the drops by reason."""
    real_users = {r.user for r in real}
    guarded = {rewrite_key(text) for text in guarded_texts}
    kept: list[Row] = []
    dropped: Counter[str] = Counter()
    for row in dataset_rows:
        reason = drop_reason(row, real_users, guarded)
        if reason is None:
            kept.append(row)
        elif reason != REAL_ROW:
            dropped[reason] += 1
    return kept, dropped


def ladder(rows: list[Row], seed: int = SEED) -> list[Row]:
    """One seeded order, so every smaller top-up is the start of every larger one."""
    return take(rows, len(rows), seed)


def selection_test(entries: pd.DataFrame, rows: int = SELECTION_TEST_ROWS,
                   seed: int = SEED) -> list[Row]:
    sample = validation_entries(entries).sample(rows, random_state=seed)
    return [Row(text, label) for text, label in zip(sample["input"], sample[TASK], strict=True)]


def mix_rows(mix: AimedMix, real: list[Row], validation_inputs: set[str],
             aimed: Sequence[Row]) -> list[Row]:
    if mix.aimed > len(aimed):
        raise ValueError(f"{mix.name} needs {mix.aimed} generated rows, {len(aimed)} were kept")
    base = [r for r in real if r.user not in validation_inputs] if mix.selection else real
    return build_mix(Mix(mix.name, None, None), base, list(aimed[:mix.aimed]))


@dataclass(frozen=True)
class Places:
    """Where build reads the prepared entries and the distil files, and writes the mixes."""

    entries_file: Path = ACTIVITIES_FILE
    distil_dir: Path = DISTIL_DIR
    mix_dir: Path = MIXES_DIR


def build(generated: Path, places: Places = Places(), mixes: Sequence[AimedMix] = MIXES,
          test_rows: int = SELECTION_TEST_ROWS) -> None:
    entries = pd.read_parquet(places.entries_file)
    real = read_rows(places.distil_dir / TASK / "train_real.jsonl")
    locked = read_rows(places.distil_dir / TASK / "test.jsonl")
    refuse_leaks(real, locked)
    validation = validation_entries(entries)
    guarded = [*held_out_entries(entries)["comment"], *validation["comment"]]
    kept, dropped = aimed_rows(read_rows(generated), real, guarded)
    aimed = ladder(kept)
    answers = Counter(r.answer for r in aimed)
    print(f"generated rows kept {len(aimed)} ({answers[PROBLEM]} problem), dropped "
          + (", ".join(f"{n} {reason}" for reason, n in dropped.most_common()) or "none"))
    out = places.mix_dir / TASK
    write_rows(aimed, out / AIMED_ROWS_FILE)
    validation_inputs = set(validation["input"])
    selection_rows = selection_test(entries, test_rows)
    for mix in mixes:
        rows = mix_rows(mix, real, validation_inputs, aimed)
        write_rows(rows, out / mix.name / "train.jsonl")
        write_rows(selection_rows if mix.selection else locked, out / mix.name / "test.jsonl")
        problems = sum(r.answer == PROBLEM for r in rows)
        print(f"{mix.name}: {len(rows)} train rows ({problems} problem)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    build_parser = sub.add_parser("build")
    build_parser.add_argument("--generated", type=Path, required=True,
                              help="train.jsonl of the downloaded aimed generation")
    args = parser.parse_args()
    build(args.generated)


if __name__ == "__main__":
    main()
