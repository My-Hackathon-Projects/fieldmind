"""Score a distil labs predictions file (teacher evaluation or trained model) with our metrics.

Run: python -m pipeline.evaluation.distil_predictions <predictions.jsonl> [--positive problem]
"""

import argparse
import json
from pathlib import Path

from pipeline.data.distil_export import message_text
from pipeline.evaluation.metrics import scores


def read_predictions(path: Path) -> tuple[list[str], list[str]]:
    """Gold labels and predicted labels, in file order."""
    gold, predicted = [], []
    for line in path.read_text().splitlines():
        row = json.loads(line)
        gold.append(message_text(row["completion"]))
        predicted.append(message_text(row["prediction"]))
    return gold, predicted


def score_file(path: Path, positive: str | None) -> dict[str, float]:
    gold, predicted = read_predictions(path)
    return scores(gold, predicted, positive=positive)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--positive", help="positive class for F1, e.g. problem")
    args = parser.parse_args()
    print(json.dumps(score_file(args.predictions, args.positive), indent=2))


if __name__ == "__main__":
    main()
