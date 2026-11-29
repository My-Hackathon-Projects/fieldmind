"""Score a distil labs predictions file (teacher evaluation or trained model) with our metrics.

Run: python -m pipeline.evaluation.distil_predictions <predictions.jsonl> [--positive problem]
"""

import argparse
import json
from pathlib import Path

from pipeline.evaluation.metrics import scores
from pipeline.evaluation.sources import read_predictions


def score_file(path: Path, positive: str | None) -> dict[str, float]:
    stored = read_predictions(path)
    return scores(stored.gold, stored.predictions, positive=positive)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--positive", help="positive class for F1, e.g. problem")
    args = parser.parse_args()
    print(json.dumps(score_file(args.predictions, args.positive), indent=2))


if __name__ == "__main__":
    main()
