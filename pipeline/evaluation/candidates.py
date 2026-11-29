"""Problem-model candidates: scores on the validation slots, the recipe the selection rule picks,
and P(problem) on the demo lines.

Run (own llama-server on a free port):
  python -m pipeline.evaluation.problem_alerts predict --rows validation --model <gguf> \
      --port <port> --out <recipe>-<run>-validation.jsonl
  python -m pipeline.evaluation.candidates demo --model <gguf> --port <port> --out demo.json
  python -m pipeline.evaluation.candidates select --control real \
      --run real=a.jsonl --run real=b.jsonl --run real-500=c.jsonl ...
The validation slots are training wells that the selection candidates never trained on; the rule
is the one written in distil/runs/problem/log.md before the candidates were trained.
"""

import argparse
import asyncio
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pipeline.config import ACTIVITIES_FILE
from pipeline.data.context import model_input
from pipeline.data.labels import OK, PROBLEM
from pipeline.evaluation.classification import problem_metrics
from pipeline.evaluation.local_eval import Endpoint, task_prompt
from pipeline.evaluation.problem_alerts import (
    SHIPPED_THRESHOLD,
    alert_scores,
    probabilities,
    scored_frame,
    validation_entries,
)
from pipeline.inference.llama_server import new_api_key, open_log, running_server
from server.safety import load_terms

# The lines typed or spoken in the demo, each on its own as the phone sends a first entry.
DEMO_LINES = {
    "overpull": "Pulled out of hole, overpull 25 tonnes at 2,840 metres, worked pipe free, "
                "circulated bottoms up.",
    "top drive": "Top drive failure. Troubleshot and repaired top drive.",
    "drilled": "Drilled 8 1/2 in hole from 2,850 m to 2,910 m.",
    "static loss": "Flow checked well, 400 l/hr static loss. Simultaneously, checked and greased "
                   "PRS.",
}
# Written for this check from the problem categories of the task description, not from any
# report text: four problems and three ok look-alikes.
CHECK_LINES = {
    "kick": "Took 2 m3 gain while drilling at 3,120 m. Shut in well on annular, SIDPP 12 bar.",
    "flow check positive": "Flow check positive, well flowing with pumps off. Closed BOP.",
    "stuck pipe": "Pipe stuck at 2,455 m while POOH. Jarred up 20 times, no movement.",
    "losses": "Lost total returns at 2,980 m. Pumped 20 m3 LCM pill, losses 15 m3/hr.",
    "kick drill": "Held kick drill with drill crew, 45 sec response.",
    "static flow check": "Flow checked well for 15 min, well static.",
    "passed BOP test": "Pressure tested BOP to 20/345 bar 5/10 min, test ok.",
}
FALSE_ALARM_MARGIN = 0.1
# Two runs of one recipe are the fewest that show how far training alone moves a score.
MIN_RUNS = 2
# Where make evaluate reads the selection result (select --out), in the laptop-runs folder.
SELECTION_FILE = "problem-aimed-selection.json"
SELECTION_RULE = (
    "Fixed in distil/runs/problem/log.md before any candidate was trained: each recipe is "
    "trained twice (run 1 the default random_seed, run 2 random_seed 124) without the four "
    "validation well slots and scored there, model alone at P(problem) >= 0.5. An aimed recipe "
    "qualifies when its mean entry MCC beats the control's by more than the noise (the largest "
    "MCC gap between the two runs of one recipe) and its mean false alarms per report-day are "
    f"at most the control's plus {FALSE_ALARM_MARGIN}; the highest qualifying mean MCC wins, and "
    "the control wins when none qualifies.")


@dataclass(frozen=True)
class RunScores:
    """One candidate on the validation slots, model alone at SHIPPED_THRESHOLD."""

    recipe: str
    run: int
    mcc: float
    f1: float
    precision: float
    recall: float
    caught: int
    events: int
    event_recall: float
    false_alarm_events: int
    false_alarms_per_day: float


@dataclass(frozen=True)
class RecipeScores:
    recipe: str
    runs: int
    mean_mcc: float
    mcc_gap: float
    mean_event_recall: float
    mean_false_alarms_per_day: float


@dataclass(frozen=True)
class Selection:
    recipes: list[RecipeScores]
    noise: float
    qualified: list[str]
    winner: str


def run_scores(recipe: str, run: int, frame: pd.DataFrame) -> RunScores:
    """Scores of an ordered frame (problem_alerts.scored_frame) of the validation slots."""
    gold, reports = list(frame["gold"]), list(frame["doc"])
    flagged = (frame["p_problem"] >= SHIPPED_THRESHOLD).to_numpy()
    entry = problem_metrics(np.where(frame["gold"], PROBLEM, OK),
                            np.where(flagged, PROBLEM, OK))
    alerts = alert_scores(gold, list(flagged), reports)
    return RunScores(recipe=recipe, run=run, mcc=entry["mcc"], f1=entry["f1"],
                     precision=entry["precision"], recall=entry["recall"], caught=alerts.caught,
                     events=alerts.events, event_recall=alerts.event_recall,
                     false_alarm_events=alerts.false_alarm_events,
                     false_alarms_per_day=alerts.false_alarms_per_day)


def recipe_scores(runs: Sequence[RunScores]) -> list[RecipeScores]:
    grouped: dict[str, list[RunScores]] = defaultdict(list)
    for run in runs:
        grouped[run.recipe].append(run)
    return [RecipeScores(recipe=name, runs=len(group),
                         mean_mcc=float(np.mean([r.mcc for r in group])),
                         mcc_gap=max(r.mcc for r in group) - min(r.mcc for r in group),
                         mean_event_recall=float(np.mean([r.event_recall for r in group])),
                         mean_false_alarms_per_day=float(
                             np.mean([r.false_alarms_per_day for r in group])))
            for name, group in grouped.items()]


def select(runs: Sequence[RunScores], control: str,
           margin: float = FALSE_ALARM_MARGIN) -> Selection:
    """The pre-registered rule: beat the control's mean MCC by more than the largest seed gap of
    any recipe, with mean false alarms per report-day at most the control's plus margin; the
    highest mean MCC among those wins, and the control wins when none qualifies."""
    recipes = recipe_scores(runs)
    by_name = {r.recipe: r for r in recipes}
    if control not in by_name:
        raise ValueError(f"no runs of the control recipe {control!r}")
    if any(r.runs < MIN_RUNS for r in recipes):
        raise ValueError(f"every recipe needs {MIN_RUNS} runs to measure the training noise")
    base, noise = by_name[control], max(r.mcc_gap for r in recipes)
    qualified = [r for r in recipes if r.recipe != control
                 and r.mean_mcc - base.mean_mcc > noise
                 and r.mean_false_alarms_per_day <= base.mean_false_alarms_per_day + margin]
    winner = max(qualified, key=lambda r: r.mean_mcc).recipe if qualified else control
    return Selection(recipes=recipes, noise=noise, qualified=[r.recipe for r in qualified],
                     winner=winner)


def selection_section(path: Path) -> dict[str, Any]:
    """The stored selection result (select --out) with the rule it applied."""
    stored = json.loads(path.read_text())
    return {"rule": SELECTION_RULE, "runs": stored["runs"], **stored["selection"]}


def validation_frame(predictions: Path, entries: pd.DataFrame) -> pd.DataFrame:
    return scored_frame(validation_entries(entries), predictions, load_terms())


def demo_inputs() -> dict[str, str]:
    return {name: model_input(text, []) for name, text in {**DEMO_LINES, **CHECK_LINES}.items()}


def demo(model: Path, port: int, out: Path) -> dict[str, float]:
    """P(problem) of the model alone on each demo and check line."""
    inputs = demo_inputs()
    key = new_api_key()
    with running_server(model, port, key, out.with_suffix(".log")) as url:
        scored = asyncio.run(probabilities(list(inputs.values()), Endpoint(url, key),
                                           task_prompt(PROBLEM).system))
    result = {name: p for name, (p, _label) in zip(inputs, scored, strict=True)}
    with open_log(out) as handle:
        handle.write(json.dumps(result, indent=1) + "\n")
    return result


def selection_table(selection: Selection, runs: Sequence[RunScores]) -> str:
    lines = ["| Recipe | Run | MCC | F1 | Precision | Recall | Events caught | "
             "False-alarm events | per report-day |", "| --- |" + " --- |" * 8]
    lines += [f"| {r.recipe} | {r.run} | {r.mcc:.3f} | {r.f1:.3f} | {r.precision:.3f} | "
              f"{r.recall:.3f} | {r.caught}/{r.events} ({r.event_recall:.3f}) | "
              f"{r.false_alarm_events} | {r.false_alarms_per_day:.3f} |" for r in runs]
    lines += ["", "| Recipe | Mean MCC | Seed gap | Mean event recall | Mean per report-day |",
              "| --- | --- | --- | --- | --- |"]
    lines += [f"| {r.recipe} | {r.mean_mcc:.3f} | {r.mcc_gap:.3f} | {r.mean_event_recall:.3f} "
              f"| {r.mean_false_alarms_per_day:.3f} |" for r in selection.recipes]
    lines += ["", f"Noise (largest seed gap in MCC): {selection.noise:.3f}. Qualified: "
              f"{', '.join(selection.qualified) or 'none'}. Winner: {selection.winner}."]
    return "\n".join(lines)


def parse_runs(pairs: Sequence[str]) -> list[tuple[str, Path]]:
    found = []
    for pair in pairs:
        recipe, _, path = pair.partition("=")
        if not path:
            raise ValueError(f"--run needs recipe=path, got {pair!r}")
        found.append((recipe, Path(path)))
    return found


def score_runs(pairs: Sequence[tuple[str, Path]], entries: pd.DataFrame) -> list[RunScores]:
    counts: dict[str, int] = defaultdict(int)
    runs = []
    for recipe, path in pairs:
        counts[recipe] += 1
        runs.append(run_scores(recipe, counts[recipe], validation_frame(path, entries)))
    return runs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("demo", help="P(problem) on the demo and check lines")
    show.add_argument("--model", type=Path, required=True)
    show.add_argument("--port", type=int, required=True)
    show.add_argument("--out", type=Path, required=True)
    choose = commands.add_parser("select", help="selection table and the winning recipe")
    choose.add_argument("--control", required=True)
    choose.add_argument("--run", action="append", required=True, help="recipe=validation.jsonl")
    choose.add_argument("--out", type=Path, help="write the scores and the selection as JSON")
    args = parser.parse_args()
    if args.command == "demo":
        print(json.dumps(demo(args.model, args.port, args.out), indent=1))
        return
    runs = score_runs(parse_runs(args.run), pd.read_parquet(ACTIVITIES_FILE))
    selection = select(runs, args.control)
    print(selection_table(selection, runs))
    if args.out:
        args.out.write_text(json.dumps({"runs": [asdict(r) for r in runs],
                                        "selection": asdict(selection)}, indent=1) + "\n")


if __name__ == "__main__":
    main()
