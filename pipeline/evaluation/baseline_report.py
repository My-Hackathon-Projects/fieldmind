"""Score the baselines on the held-out wells.

Run: python -m pipeline.evaluation.baseline_report   (or: make baselines; needs make data first)
Writes data/baselines.json.
"""

import json
from typing import Any

import pandas as pd

from pipeline.config import PrepareConfig
from pipeline.data.labels import PROBLEM
from pipeline.evaluation.baselines import keyword_problem, majority, tfidf_predict
from pipeline.evaluation.metrics import scores


def task_predictions(train: pd.DataFrame, test: pd.DataFrame, target: str) -> dict[str, list[str]]:
    train_texts, test_texts = list(train["input"]), list(test["input"])
    predictions = {
        "majority": majority(list(train[target]), len(test)),
        "tfidf": tfidf_predict(train_texts, list(train[target]), test_texts),
    }
    if target == "problem":
        predictions["keyword"] = keyword_problem(list(test["comment"]))
    return predictions


def run(train: pd.DataFrame, test: pd.DataFrame) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for task, target, positive in (("activity", "label", None), ("problem", "problem", PROBLEM)):
        truth = list(test[target])
        results[task] = {name: scores(truth, pred, positive=positive)
                         for name, pred in sorted(task_predictions(train, test, target).items())}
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
