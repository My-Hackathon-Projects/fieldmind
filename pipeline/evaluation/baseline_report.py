"""Score the baselines on the held-out wells.

Run: python -m pipeline.evaluation.baseline_report   (or: make baselines; needs make data first)
Writes data/baselines.json.
"""

import json
from typing import Any

import pandas as pd

from pipeline.config import TARGET_COLUMN, TASKS, PrepareConfig
from pipeline.data.labels import PROBLEM
from pipeline.evaluation.baselines import baseline_predictions
from pipeline.evaluation.metrics import scores


def run(train: pd.DataFrame, test: pd.DataFrame) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for task in TASKS:
        truth = list(test[TARGET_COLUMN[task]])
        positive = PROBLEM if task == PROBLEM else None
        results[task] = {name: scores(truth, pred, positive=positive)
                         for name, pred in sorted(baseline_predictions(train, test, task).items())}
    return results


def main(cfg: PrepareConfig | None = None) -> None:
    cfg = cfg or PrepareConfig()
    train = pd.read_csv(cfg.data_dir / "train.csv")
    test = pd.read_csv(cfg.data_dir / "test.csv")
    results = run(train, test)
    (cfg.data_dir / "baselines.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
