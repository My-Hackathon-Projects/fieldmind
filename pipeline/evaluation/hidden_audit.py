"""Blind second audit of the hidden-problem sample: the same seeded 50 of the test-well entries the
crew logged as ok but the shipped detector flags, judged again without the earlier verdicts.
Analysis only: the test wells tune nothing here.

Run, in this order, so the second judge reads no earlier verdict:
  python -m pipeline.evaluation.hidden_audit emit --probabilities <test-probabilities.jsonl> \
      --out <scratch>/sample.json
  (judge each entry of sample.json into <scratch>/verdicts.json: about, entries of position,
  verdict and reason)
  python -m pipeline.evaluation.hidden_audit score --probabilities <test-probabilities.jsonl> \
      --verdicts <scratch>/verdicts.json
The second step writes results/hidden-audit.json (positions, verdicts and reasons; no Volve text).
"""

import argparse
import json
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from pipeline.config import ACTIVITIES_FILE, HIDDEN_PROBLEMS_FILE, RESULTS_DIR
from pipeline.data.split import held_out_entries
from pipeline.evaluation.hidden_problems import SEED, VERDICTS, flagged_ok, sample, summary
from pipeline.evaluation.problem_alerts import scored_frame
from pipeline.evaluation.significance import wilson
from server.safety import load_terms, load_threshold

HIDDEN_AUDIT_FILE = RESULTS_DIR / "hidden-audit.json"
REAL, NOT_A_PROBLEM, UNCLEAR = VERDICTS
DEFINITIONS = {
    REAL: "the entry describes trouble that cost time or risked the well or equipment, such as "
          "stuck pipe, a kick, losses, an equipment failure, or overpull worked free",
    NOT_A_PROBLEM: "routine work, or a drill or a test",
    UNCLEAR: "the entry and its two earlier entries do not give enough information",
}
JUDGE = "a language model reading the entry text, not a drilling engineer; indicative only"
ABOUT = ("A blind second audit of the seeded hidden-problem sample of "
         f"{HIDDEN_PROBLEMS_FILE.name}: the same seed and population rule, so the same positions. "
         "Each entry was read with its two earlier entries of the same report, without the "
         "detector's probability, its matched terms or the earlier verdicts, and judged against "
         "the definitions below, written before judging. Agreement with the earlier verdicts was "
         "computed after these verdicts were frozen.")
DIGITS = 3


def seeded_sample(probabilities: Path) -> tuple[pd.DataFrame, list[int], int]:
    """The scored test-well frame, the seeded sample of flagged ok entries and its population."""
    test = held_out_entries(pd.read_parquet(ACTIVITIES_FILE))
    frame = scored_frame(test, probabilities, load_terms())
    population = flagged_ok(frame, load_threshold())
    return frame, sample(population), len(population)


def check_same_sample(chosen: list[int], earlier: Mapping[str, Any]) -> None:
    recorded = sorted(int(e["position"]) for e in earlier["entries"])
    if recorded != chosen or earlier["seed"] != SEED:
        raise ValueError(f"{HIDDEN_PROBLEMS_FILE.name} is not the sample of seed {SEED}: "
                         f"recorded {recorded[:5]}..., drawn {chosen[:5]}...")


def blind_entries(frame: pd.DataFrame, positions: list[int]) -> list[dict[str, Any]]:
    """Each sampled entry with its two earlier entries, and nothing a judge could lean on."""
    rows = frame.set_index("position")
    return [{"position": p, "report": rows.at[p, "doc"], "t_start": str(rows.at[p, "t_start"]),
             "input": rows.at[p, "input"]} for p in positions]


def share(successes: int, trials: int) -> dict[str, Any]:
    low, high = wilson(successes, trials)
    return {"count": successes, "of": trials, "share": round(successes / trials, DIGITS),
            "ci95_wilson": [round(low, DIGITS), round(high, DIGITS)]}


def cohen_kappa(first: list[str], second: list[str]) -> float:
    if len(first) != len(second) or not first:
        raise ValueError(f"need two equal, non-empty label lists, got {len(first)} and "
                         f"{len(second)}")
    total = len(first)
    observed = sum(a == b for a, b in zip(first, second, strict=True)) / total
    first_counts, second_counts = Counter(first), Counter(second)
    expected = sum(first_counts[label] * second_counts[label]
                   for label in first_counts) / total ** 2
    if expected == 1:
        raise ValueError("kappa is undefined when both judges give one and the same label")
    return (observed - expected) / (1 - expected)


def agreement(mine: Mapping[int, str], earlier: Mapping[int, str]) -> dict[str, Any]:
    if sorted(mine) != sorted(earlier):
        raise ValueError("the two verdict sets cover different positions")
    positions = sorted(mine)
    first, second = [mine[p] for p in positions], [earlier[p] for p in positions]
    identical = sum(a == b for a, b in zip(first, second, strict=True))
    pairs = Counter(zip(first, second, strict=True))
    return {"identical": share(identical, len(positions)),
            "cohen_kappa": round(cohen_kappa(first, second), DIGITS),
            "pairs_this_audit_then_earlier": [
                {"this_audit": a, "earlier": b, "count": pairs[a, b]}
                for a in VERDICTS for b in VERDICTS if pairs[a, b]],
            "disagreements": [p for p in positions if mine[p] != earlier[p]]}


def audit(verdicts: Mapping[str, Any], earlier: Mapping[str, Any], chosen: list[int],
          population: int) -> dict[str, Any]:
    """The audit file: verdicts checked against the sample, shares with intervals, agreement."""
    record = {"seed": SEED, "population": population, "judge": JUDGE,
              "entries": verdicts["entries"]}
    counts = summary(record, chosen, source="the audit verdicts")["counts"]
    unexplained = [e["position"] for e in verdicts["entries"]
                   if not str(e.get("reason", "")).strip()]
    if unexplained:
        raise ValueError(f"entries {unexplained} have no reason")
    summary(earlier, chosen)
    total = len(chosen)
    by_position = {int(e["position"]): str(e["verdict"]) for e in verdicts["entries"]}
    earlier_by_position = {int(e["position"]): str(e["verdict"]) for e in earlier["entries"]}
    return {"about": ABOUT, "definitions": DEFINITIONS, "judge": JUDGE, "seed": SEED,
            "population": population, "sample": total,
            "entries": [{"position": e["position"], "verdict": e["verdict"],
                         "reason": e["reason"]}
                        for e in sorted(verdicts["entries"], key=lambda e: e["position"])],
            "counts": counts,
            "real_problem": share(counts[REAL], total),
            "real_or_unclear_upper_bound": share(counts[REAL] + counts[UNCLEAR], total),
            "agreement_with_earlier": agreement(by_position, earlier_by_position)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("emit", "score"))
    parser.add_argument("--probabilities", type=Path, required=True)
    parser.add_argument("--out", type=Path, help="emit: the blind sample file to write")
    parser.add_argument("--verdicts", type=Path, help="score: the frozen audit verdicts")
    args = parser.parse_args()
    frame, chosen, population = seeded_sample(args.probabilities)
    earlier = json.loads(HIDDEN_PROBLEMS_FILE.read_text())
    check_same_sample(chosen, earlier)
    if args.mode == "emit":
        if args.out is None:
            parser.error("emit needs --out")
        blind = {"about": ABOUT, "definitions": DEFINITIONS, "seed": SEED,
                 "population": population, "entries": blind_entries(frame, chosen)}
        args.out.write_text(json.dumps(blind, indent=2, ensure_ascii=False) + "\n")
        return
    if args.verdicts is None:
        parser.error("score needs --verdicts")
    result = audit(json.loads(args.verdicts.read_text()), earlier, chosen, population)
    HIDDEN_AUDIT_FILE.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
