"""Build real/synthetic training mixes and report how each one scores.

Run:
  python -m pipeline.evaluation.mix_sweep build --task problem --generated <downloaded train.jsonl>
      writes data/mixes/<task>/<mix>/train.jsonl for every mix in MIXES (real-only ones
      when --generated is left out)
  python -m pipeline.evaluation.mix_sweep report --task problem
      --predictions <mix>=<predictions.jsonl> ...
      prints a Markdown table of the scores

Synthetic rows are the rows of a generated Dataset whose user text is not a real training row
and whose entry is not in the locked test set.
"""

import argparse
import json
import random
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from pipeline.config import ROOT, TASKS
from pipeline.data.clean import normalize_text
from pipeline.data.distil_export import Row, message_row, read_rows
from pipeline.data.labels import PROBLEM
from pipeline.evaluation.distil_predictions import score_file

SEED = 7
MIX_DIR = ROOT / "data" / "mixes"
DISTIL_DIR = ROOT / "distil"
ENTRY_HEADING = "entry to classify:"
# Unicode general categories Pc, Pd, Pe, Pf, Pi, Po and Ps.
PUNCTUATION_CATEGORY = "P"
PUNCTUATION_GAP = " "


@dataclass(frozen=True)
class Mix:
    """Rows taken from the real and the generated set; None takes all of them."""

    name: str
    real: int | None
    synthetic: int | None


MIXES = [
    Mix("real-1500", 1500, 0),
    Mix("real-5000", 5000, 0),
    Mix("syn-1500", 0, 1500),
    Mix("syn-all", 0, None),
    Mix("real-all-syn-500", None, 500),
    Mix("real-all-syn-1500", None, 1500),
    Mix("real-all-syn-all", None, None),
]


def overlap_key(user: str) -> str:
    """The entry to classify, compared the way split.remove_leaks compares comments, so the same
    entry counts as a test row whatever earlier entries come with it."""
    return normalize_text(user).lower().rsplit(ENTRY_HEADING, 1)[-1].strip()


def rewrite_key(user: str) -> str:
    """The overlap key also without punctuation or Unicode compatibility forms, so a generated
    row that rewrote a test entry's punctuation or digits is still caught. Punctuation becomes a
    space, so 3.5 and 35 stay apart. Real rows keep overlap_key: the split was made with it and
    the shipped models were trained on that split."""
    entry = overlap_key(unicodedata.normalize("NFKC", user))
    return normalize_text("".join(
        PUNCTUATION_GAP if unicodedata.category(char).startswith(PUNCTUATION_CATEGORY) else char
        for char in entry))


def refuse_leaks(real: list[Row], test: list[Row]) -> None:
    held_out = {overlap_key(r.user) for r in test}
    leaked = sum(overlap_key(r.user) in held_out for r in real)
    if leaked:
        raise ValueError(f"{leaked} real training rows match rows of the locked test set; "
                         "rebuild the split with make data")


def generated_rows(dataset_rows: list[Row], real: list[Row], test: list[Row]) -> list[Row]:
    real_users = {r.user for r in real}
    held_out = {rewrite_key(r.user) for r in test}
    new = [r for r in dataset_rows if r.user not in real_users]
    kept = [r for r in new if rewrite_key(r.user) not in held_out]
    if len(kept) < len(new):
        print(f"warning: dropped {len(new) - len(kept)} generated rows that match test rows",
              file=sys.stderr)
    return kept


def take(rows: list[Row], n: int | None, seed: int) -> list[Row]:
    if n is None:
        return list(rows)
    if n > len(rows):
        raise ValueError(f"asked for {n} rows but only {len(rows)} exist")
    return random.Random(seed).sample(rows, n)


def build_mix(mix: Mix, real: list[Row], synthetic: list[Row]) -> list[Row]:
    rows = take(real, mix.real, SEED) + take(synthetic, mix.synthetic, SEED)
    random.Random(SEED).shuffle(rows)
    return rows


def write_rows(rows: list[Row], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(message_row(r.user, r.answer), ensure_ascii=False) + "\n"
                            for r in rows))


def build(task: str, generated: Path | None, distil_dir: Path = DISTIL_DIR,
          mix_dir: Path = MIX_DIR) -> None:
    real = read_rows(distil_dir / task / "train_real.jsonl")
    test = read_rows(distil_dir / task / "test.jsonl")
    refuse_leaks(real, test)
    synthetic = generated_rows(read_rows(generated), real, test) if generated else []
    print(f"real {len(real)}, synthetic {len(synthetic)}")
    for mix in MIXES if generated else [m for m in MIXES if m.synthetic == 0]:
        rows = build_mix(mix, real, synthetic)
        write_rows(rows, mix_dir / task / mix.name / "train.jsonl")
        print(f"{mix.name}: {len(rows)} rows")


def report_table(results: dict[str, dict[str, float]], positive: str | None) -> str:
    keys = ["accuracy", "f1", "precision", "recall"] if positive else ["accuracy", "macro_f1"]
    lines = ["| Mix | " + " | ".join(keys) + " |", "| --- |" + " --- |" * len(keys)]
    for name, scores in results.items():
        lines.append(f"| {name} | " + " | ".join(f"{scores[k]:.3f}" for k in keys) + " |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build_parser = sub.add_parser("build")
    build_parser.add_argument("--task", choices=TASKS, required=True)
    build_parser.add_argument("--generated", type=Path,
                              help="downloaded generated Dataset; without it, real-only mixes only")
    report = sub.add_parser("report")
    report.add_argument("--task", choices=TASKS, required=True)
    report.add_argument("--predictions", nargs="+", required=True, help="mix=path pairs")
    args = parser.parse_args()

    if args.command == "build":
        build(args.task, args.generated)
    else:
        positive = PROBLEM if args.task == PROBLEM else None
        pairs = dict(item.split("=", 1) for item in args.predictions)
        print(report_table({n: score_file(Path(p), positive) for n, p in pairs.items()}, positive))


if __name__ == "__main__":
    main()
