"""How the phone's settings change the classifiers' answers on the 400 scored test-well rows.

Each run is a prediction file written by pipeline.evaluation.local_eval --out (one JSON line per
row with gold and prediction) against a llama-server started with that run's settings and one
slot, as the phone uses:

  laptop  8-bit model, 2,048-token context, 16-bit KV cache: the phone's settings before 29 Nov
  phone   4-bit model (make phone-gguf), 1,536-token context, 8-bit KV cache

Writes accuracy, macro-F1 and label agreement with the first run, per task, to
results/phone-parity.json. The test wells take no part in any choice here: the settings were
chosen for memory on an iPhone, and this only reports what they cost.

  python -m pipeline.evaluation.phone_parity --task activity laptop=<file> phone=<file> \
      --task problem laptop=<file> phone=<file>
"""

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pipeline.config import RESULTS_DIR

PARITY_FILE = RESULTS_DIR / "phone-parity.json"
DECIMALS = 4


def read_run(path: Path) -> list[tuple[str, str]]:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [(row["gold"], row["prediction"]) for row in rows]


def accuracy(rows: Sequence[tuple[str, str]]) -> float:
    return sum(gold == predicted for gold, predicted in rows) / len(rows)


def macro_f1(rows: Sequence[tuple[str, str]]) -> float:
    labels = sorted({gold for gold, _ in rows} | {predicted for _, predicted in rows})
    scores = []
    for label in labels:
        hit = sum(gold == label == predicted for gold, predicted in rows)
        extra = sum(gold != label == predicted for gold, predicted in rows)
        missed = sum(gold == label != predicted for gold, predicted in rows)
        scores.append(2 * hit / (2 * hit + extra + missed) if hit else 0.0)
    return sum(scores) / len(scores)


def compare(runs: dict[str, list[tuple[str, str]]]) -> dict[str, Any]:
    """Each run's scores and how many of its labels match the first run's, row by row."""
    names = list(runs)
    first = runs[names[0]]
    if any(len(rows) != len(first) or [g for g, _ in rows] != [g for g, _ in first]
           for rows in runs.values()):
        raise ValueError("the runs do not score the same rows in the same order")
    return {"rows": len(first), "runs": {
        name: {"accuracy": round(accuracy(rows), DECIMALS),
               "macro_f1": round(macro_f1(rows), DECIMALS),
               f"same_label_as_{names[0]}": sum(a[1] == b[1] for a, b in zip(first, rows,
                                                                             strict=True))}
        for name, rows in runs.items()}}


def parse_runs(pairs: Sequence[str]) -> dict[str, Path]:
    runs = {}
    for pair in pairs:
        name, _, path = pair.partition("=")
        if not name or not path:
            raise ValueError(f"expected name=path, got {pair!r}")
        runs[name] = Path(path)
    return runs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", nargs="+", action="append", required=True,
                        metavar=("TASK", "NAME=FILE"))
    args = parser.parse_args()
    tasks: dict[str, Any] = {}
    for task, *pairs in args.task:
        runs = {name: read_run(path) for name, path in parse_runs(pairs).items()}
        tasks[task] = compare(runs)
    about = (__doc__ or "").split("\n\n")[0].strip()
    PARITY_FILE.write_text(json.dumps({"about": about, "tasks": tasks}, indent=1) + "\n")
    print(json.dumps(tasks, indent=1))


if __name__ == "__main__":
    main()
