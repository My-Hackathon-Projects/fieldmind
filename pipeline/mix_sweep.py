"""Build real/synthetic training mixes and report how each one scores.

Run:
  python -m pipeline.mix_sweep build --task problem --generated <downloaded train.jsonl>
      writes data/mixes/<task>/<mix>/train.jsonl for every mix in MIXES (real-only ones
      when --generated is left out)
  python -m pipeline.mix_sweep report --task problem --predictions <mix>=<predictions.jsonl> ...
      prints a Markdown table of the scores

Synthetic rows are the rows of a generated Dataset whose user text is not a real training row.
"""

import argparse
import json
import random
from dataclasses import dataclass
from pathlib import Path

from pipeline.config import ROOT
from pipeline.distil_predictions import message_text, score_file

SEED = 7
MIX_DIR = ROOT / "data" / "mixes"


@dataclass(frozen=True)
class Row:
    user: str
    answer: str


@dataclass(frozen=True)
class Mix:
    name: str
    real: int | None  # rows from the real set; None = all of them
    synthetic: int | None  # rows from the generated set; None = all of them


MIXES = [
    Mix("real-1500", 1500, 0),
    Mix("real-5000", 5000, 0),
    Mix("syn-1500", 0, 1500),
    Mix("syn-all", 0, None),
    Mix("real-all-syn-500", None, 500),
    Mix("real-all-syn-1500", None, 1500),
    Mix("real-all-syn-all", None, None),
]


def read_rows(path: Path) -> list[Row]:
    """User text and final answer of each row; a leading system message is ignored."""
    rows = []
    for line in path.read_text().splitlines():
        messages = json.loads(line)["messages"]
        user = next(m["content"] for m in messages if m["role"] == "user")
        rows.append(Row(user=user, answer=message_text(messages[-1])))
    return rows


def generated_rows(dataset_rows: list[Row], real: list[Row]) -> list[Row]:
    real_users = {r.user for r in real}
    return [r for r in dataset_rows if r.user not in real_users]


def take(rows: list[Row], n: int | None, seed: int) -> list[Row]:
    if n is None:
        return list(rows)
    if n > len(rows):
        raise ValueError(f"asked for {n} rows but only {len(rows)} exist")
    return random.Random(seed).sample(rows, n)


def build_mix(mix: Mix, real: list[Row], synthetic: list[Row], seed: int = SEED) -> list[Row]:
    rows = take(real, mix.real, seed) + take(synthetic, mix.synthetic, seed)
    random.Random(seed).shuffle(rows)
    return rows


def write_rows(rows: list[Row], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({"messages": [
        {"role": "user", "content": r.user}, {"role": "assistant", "content": r.answer}]},
        ensure_ascii=False) + "\n" for r in rows))


def report_table(results: dict[str, dict[str, float]], positive: str | None) -> str:
    keys = ["accuracy", "f1", "precision", "recall"] if positive else ["accuracy", "macro_f1"]
    lines = ["| Mix | " + " | ".join(keys) + " |", "| --- |" + " --- |" * len(keys)]
    for name, scores in results.items():
        lines.append(f"| {name} | " + " | ".join(f"{scores[k]:.3f}" for k in keys) + " |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("--task", choices=["activity", "problem"], required=True)
    build.add_argument("--generated", type=Path,
                       help="downloaded generated Dataset; without it, real-only mixes only")
    report = sub.add_parser("report")
    report.add_argument("--task", choices=["activity", "problem"], required=True)
    report.add_argument("--predictions", nargs="+", required=True, help="mix=path pairs")
    args = parser.parse_args()

    if args.command == "build":
        real = read_rows(ROOT / "distil" / args.task / "train_real.jsonl")
        synthetic = generated_rows(read_rows(args.generated), real) if args.generated else []
        print(f"real {len(real)}, synthetic {len(synthetic)}")
        for mix in MIXES if args.generated else [m for m in MIXES if m.synthetic == 0]:
            rows = build_mix(mix, real, synthetic)
            write_rows(rows, MIX_DIR / args.task / mix.name / "train.jsonl")
            print(f"{mix.name}: {len(rows)} rows")
    else:
        positive = "problem" if args.task == "problem" else None
        pairs = dict(item.split("=", 1) for item in args.predictions)
        print(report_table({n: score_file(Path(p), positive) for n, p in pairs.items()}, positive))


if __name__ == "__main__":
    main()
