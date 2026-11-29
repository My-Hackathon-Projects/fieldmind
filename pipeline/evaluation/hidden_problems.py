"""Hidden-problem check: a seeded sample of test-well entries the crew logged as ok but the shipped
detector flags, each read with its two earlier entries and judged by hand. Analysis only: the
test wells tune nothing here.

Run: python -m pipeline.evaluation.hidden_problems --probabilities <test-probabilities.jsonl>
prints the sample to read; the verdicts are kept in results/hidden-problems.json (entry position,
report and a one-line reason; no Volve text).
"""

import argparse
import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pipeline.config import ACTIVITIES_FILE, HIDDEN_PROBLEMS_FILE
from pipeline.data.split import held_out_entries
from pipeline.evaluation.problem_alerts import scored_frame
from server.safety import load_terms, load_threshold, matched_terms

SEED = 20261129
SAMPLE_SIZE = 50
VERDICTS = ("real problem", "not a problem", "unclear")


def flagged_ok(frame: pd.DataFrame, threshold: float) -> list[int]:
    """Positions of entries the crew left ok that the model at threshold or a safety term flags."""
    flagged = (frame["p_problem"] >= threshold) | frame["safety"]
    return sorted(int(p) for p in frame.loc[flagged & ~frame["gold"], "position"])


def sample(positions: list[int], size: int = SAMPLE_SIZE, seed: int = SEED) -> list[int]:
    if size > len(positions):
        raise ValueError(f"asked for {size} entries but only {len(positions)} are flagged")
    chosen = np.random.default_rng(seed).choice(positions, size=size, replace=False)
    return sorted(int(p) for p in chosen)


def summary(verdicts: Mapping[str, Any], expected: list[int],
            source: str = HIDDEN_PROBLEMS_FILE.name) -> dict[str, Any]:
    """Counts by verdict; the file must hold exactly the expected sample, each judged."""
    entries = verdicts["entries"]
    positions = sorted(e["position"] for e in entries)
    if positions != expected:
        raise ValueError(f"{source} does not hold the seeded sample: "
                         f"{positions[:5]}...")
    unknown = [e["position"] for e in entries if e["verdict"] not in VERDICTS]
    if unknown:
        raise ValueError(f"entries {unknown} have a verdict outside {VERDICTS}")
    counts = Counter(e["verdict"] for e in entries)
    return {"seed": verdicts["seed"], "population": verdicts["population"],
            "sample": len(entries), "judge": verdicts["judge"],
            "counts": {v: counts.get(v, 0) for v in VERDICTS}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--probabilities", type=Path, required=True)
    args = parser.parse_args()
    terms = load_terms()
    test = held_out_entries(pd.read_parquet(ACTIVITIES_FILE))
    frame = scored_frame(test, args.probabilities, terms)
    population = flagged_ok(frame, load_threshold())
    rows = frame.set_index("position").to_dict("index")
    print(json.dumps({"seed": SEED, "population": len(population)}))
    for position in sample(population):
        row = rows[position]
        print(json.dumps({"position": position, "doc": row["doc"], "t_start": row["t_start"],
                          "p_problem": round(row["p_problem"], 3),
                          "terms": matched_terms(row["comment"], terms), "input": row["input"]}))


if __name__ == "__main__":
    main()
