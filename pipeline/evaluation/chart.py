"""One chart for docs/DATASET_AND_MODELS.md: activity macro-F1 and problem MCC with 95% intervals.

The top two bars of each panel are FieldMind and the base model on the 2,638 test-well entries
that informed no choice; below them every contestant on the same 400 scored rows, which the
training choices followed. FieldMind is highlighted, with its laptop latency.

matplotlib is a build dependency, pinned in requirements-build.txt (make install-build):
  python -m pipeline.evaluation.chart [results/metrics.json] [figure.png]
Reads only results/metrics.json.
"""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipeline.config import METRICS_FILE, ROOT

FIGURE = ROOT / "docs" / "figures" / "contestants.png"
METRICS = {"activity": ("macro_f1", "Activity macro-F1 (16 labels)"),
           "problem": ("mcc", "Problem MCC (0 is no better than chance)")}
HIGHLIGHT = "laptop"
CLEAN_HOLDOUT = "clean_holdout"
CLEAN_NAMES = {"laptop": "FieldMind", "base": "Qwen3-0.6B before training"}
FIELDMIND, OTHER = "#257de0", "#9a9a9a"
CLEAN_HATCH = "///"
FIGURE_SIZE = (10.0, 11.0)
DPI = 110
LABEL_OFFSET = 0.01
AXIS_MARGIN = 0.05
NOTE_SIZE = 8.0


@dataclass(frozen=True)
class Bar:
    name: str
    value: float
    low: float
    high: float
    highlight: bool
    clean: bool = False


def bars(result: dict[str, Any], task: str) -> list[Bar]:
    """Contestants with a score on the task, in the contestants table's order."""
    metric = METRICS[task][0]
    found = []
    for row in result["contestants"]:
        scores = row[task]
        if scores is None:
            continue
        low, high = result["methods"][task][row["key"]]["ci"][metric]
        name = row["name"]
        if row["key"] == HIGHLIGHT:
            median = row["laptop"][task]["median_ms"]
            name = f"{name}, {median:.0f} ms per entry"
        found.append(Bar(name, scores[metric], low, high, row["key"] == HIGHLIGHT))
    return found


def clean_bars(result: dict[str, Any], task: str) -> list[Bar]:
    """FieldMind and the base model on the test-well entries that informed no choice."""
    metric = METRICS[task][0]
    holdout = result[CLEAN_HOLDOUT]
    methods = holdout[task]["methods"]
    found = []
    for key, name in CLEAN_NAMES.items():
        low, high = methods[key]["ci"][metric]
        found.append(Bar(f"{name}, {holdout['rows']:,} entries that informed no choice",
                         methods[key][metric], low, high, key == HIGHLIGHT, clean=True))
    return found


def draw(result: dict[str, Any], out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 1, figsize=FIGURE_SIZE)
    for ax, task in zip(axes, METRICS, strict=True):
        shown = [*clean_bars(result, task), *bars(result, task)]
        rows = [float(len(shown) - 1 - i) for i in range(len(shown))]
        ax.barh(rows, [b.value for b in shown],
                color=[FIELDMIND if b.highlight else OTHER for b in shown], height=0.6,
                hatch=[CLEAN_HATCH if b.clean else "" for b in shown], edgecolor="white",
                xerr=[[b.value - b.low for b in shown], [b.high - b.value for b in shown]])
        ax.set_yticks(rows, [b.name for b in shown])
        for y, b in zip(rows, shown, strict=True):
            ax.text(max(b.high, 0.0) + LABEL_OFFSET, y, f"{b.value:.2f}", va="center",
                    fontsize=NOTE_SIZE)
        ax.axhline(rows[len(CLEAN_NAMES) - 1] - 0.5, color=OTHER, linewidth=0.8)
        ax.axvline(0.0, color="black", linewidth=0.8)
        ax.set_xlim(min(0.0, *(b.low for b in shown)) - AXIS_MARGIN, 1.0)
        ax.set_title(METRICS[task][1], loc="left")
    fig.text(0.01, 0.01, "Hatched, above the line: the "
             f"{result[CLEAN_HOLDOUT]['rows']:,} test-well entries that informed no choice. "
             "Below it: the same 400 test-well entries for every method, which the training "
             "choices followed.\nBlack lines are 95% bootstrap intervals. Source: "
             "results/metrics.json (make evaluate).", fontsize=NOTE_SIZE)
    fig.tight_layout(rect=[0.0, 0.05, 1.0, 1.0])
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=DPI)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("result", type=Path, nargs="?", default=METRICS_FILE)
    parser.add_argument("figure", type=Path, nargs="?", default=FIGURE)
    args = parser.parse_args()
    draw(json.loads(args.result.read_text()), args.figure)
    print(f"wrote {args.figure}")


if __name__ == "__main__":
    main()
