"""Problem alerts scored the way a rig user meets them: per entry, and per event, where an event is
a run of consecutive crew-flagged entries in one report. Detectors: the problem model's
probability against a threshold, the safety terms, and both.

Run (own llama-server on a free port; the validation slots are training wells, so validation is
in-sample for the shipped model):
  python -m pipeline.evaluation.problem_alerts predict --rows validation --port 8231 --out val.jsonl
      [--model <problem GGUF>]   (default: the shipped model)
  python -m pipeline.evaluation.problem_alerts table val.jsonl
The test wells are scored by make evaluate (pipeline.evaluation.events), from the predictions
that pipeline.evaluation.local_runs writes with predict.
"""

import argparse
import asyncio
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.config import ACTIVITIES_FILE, MODELS_DIR, PrepareConfig
from pipeline.data.labels import PROBLEM, PROBLEM_LABELS
from pipeline.data.split import held_out_entries, training_entries, well_slot
from pipeline.digest import sha256_file
from pipeline.evaluation.classification import ratio
from pipeline.evaluation.local_eval import CONCURRENCY, Endpoint, client, task_prompt
from pipeline.evaluation.significance import interval
from pipeline.inference.chat import CHAT_PATH, label_probability, reply_text, scored_request_body
from pipeline.inference.llama_server import new_api_key, running_server
from pipeline.paths import replace_atomically
from server.safety import SafetyTerms, load_terms, matched_terms

VALIDATION_SLOTS = ("NO 15/9-F-14", "NO 15/9-F-5", "NO 15/9-F-7", "NO 15/9-F-9")
THRESHOLDS = (0.5, 0.4, 0.3, 0.25, 0.2, 0.15, 0.1, 0.075, 0.05, 0.03, 0.02, 0.01)
SHIPPED_THRESHOLD = 0.5
# One false alarm every two report-days, fixed before the validation table was computed.
MAX_FALSE_ALARMS_PER_DAY = 0.5
MODEL = MODELS_DIR / "fm-problem-q8_0.gguf"
MODEL_RECORD_SUFFIX = ".model.json"

Event = tuple[int, int]


@dataclass(frozen=True)
class AlertScores:
    tp: int
    fp: int
    fn: int
    entry_precision: float
    entry_recall: float
    entry_f1: float
    events: int
    caught: int
    event_recall: float
    false_alarm_events: int
    report_days: int
    false_alarms_per_day: float


@dataclass(frozen=True)
class ModelRecord:
    """The model file a predictions file came from, and the sha256 of the predictions it vouches
    for: written after them, so a run that stops halfway leaves no record for its predictions."""

    model: str
    model_sha256: str
    predictions_sha256: str


def model_record_path(predictions: Path) -> Path:
    return predictions.with_suffix(MODEL_RECORD_SUFFIX)


def write_model_record(predictions: Path, model: Path) -> None:
    record = ModelRecord(model.name, sha256_file(model), sha256_file(predictions))
    text = json.dumps(asdict(record), indent=1) + "\n"
    replace_atomically(model_record_path(predictions), lambda partial: partial.write_text(text))


def read_model_record(predictions: Path) -> ModelRecord:
    path = model_record_path(predictions)
    try:
        return ModelRecord(**json.loads(path.read_text()))
    except (TypeError, ValueError) as error:
        raise ValueError(f"{path} is not a model record: {error}") from error


def events(flags: Sequence[bool], reports: Sequence[str]) -> list[Event]:
    """(first, last) positions of each run of flagged entries within one report; the entries
    must be in report and time order."""
    found: list[Event] = []
    for i, flag in enumerate(flags):
        if not flag:
            continue
        if found and found[-1][1] == i - 1 and reports[i - 1] == reports[i]:
            found[-1] = (found[-1][0], i)
        else:
            found.append((i, i))
    return found


def alert_scores(gold: Sequence[bool], flagged: Sequence[bool],
                 reports: Sequence[str]) -> AlertScores:
    g, f = np.asarray(gold, dtype=bool), np.asarray(flagged, dtype=bool)
    tp, fp, fn = int((g & f).sum()), int((~g & f).sum()), int((g & ~f).sum())
    gold_events = events(list(g), reports)
    caught = sum(bool(f[a:b + 1].any()) for a, b in gold_events)
    false_alarms = sum(not g[a:b + 1].any() for a, b in events(list(f), reports))
    days = len(set(reports))
    return AlertScores(
        tp=tp, fp=fp, fn=fn, entry_precision=ratio(tp, tp + fp), entry_recall=ratio(tp, tp + fn),
        entry_f1=ratio(2 * tp, 2 * tp + fp + fn), events=len(gold_events), caught=caught,
        event_recall=ratio(caught, len(gold_events)), false_alarm_events=false_alarms,
        report_days=days, false_alarms_per_day=false_alarms / days if days else 0.0)


def choose_threshold(table: Sequence[tuple[float, AlertScores]],
                     max_false_alarms_per_day: float = MAX_FALSE_ALARMS_PER_DAY) -> float:
    """Highest event recall within the false-alarm budget; a tie goes to the higher threshold."""
    allowed = [(scores.event_recall, threshold) for threshold, scores in table
               if scores.false_alarms_per_day <= max_false_alarms_per_day]
    if not allowed:
        raise ValueError(f"no threshold keeps false alarms at {max_false_alarms_per_day} per day")
    return max(allowed)[1]


def entry_intervals(gold: Sequence[bool],
                    flagged: Sequence[bool]) -> dict[str, tuple[float, float]]:
    g, f = np.asarray(gold, dtype=bool), np.asarray(flagged, dtype=bool)

    def metric(name: str) -> Callable[[np.ndarray], float]:
        def value(i: np.ndarray) -> float:
            tp, fp, fn = (g[i] & f[i]).sum(), (~g[i] & f[i]).sum(), (g[i] & ~f[i]).sum()
            parts = {"entry_precision": (tp, tp + fp), "entry_recall": (tp, tp + fn),
                     "entry_f1": (2 * tp, 2 * tp + fp + fn)}
            return ratio(*(int(x) for x in parts[name]))
        return value

    return {name: interval(metric(name), len(g))
            for name in ("entry_precision", "entry_recall", "entry_f1")}


def event_intervals(gold: Sequence[bool], flagged: Sequence[bool],
                    reports: Sequence[str]) -> dict[str, tuple[float, float]]:
    """Event recall resamples the crew's events; false alarms per day resample report-days."""
    g, f = np.asarray(gold, dtype=bool), np.asarray(flagged, dtype=bool)
    caught = np.array([f[a:b + 1].any() for a, b in events(list(g), reports)], dtype=float)
    days = sorted(set(reports))
    false_by_day = dict.fromkeys(days, 0)
    for a, b in events(list(f), reports):
        if not g[a:b + 1].any():
            false_by_day[reports[a]] += 1
    per_day = np.array([false_by_day[day] for day in days], dtype=float)
    return {"event_recall": interval(lambda i: float(caught[i].mean()), len(caught)),
            "false_alarms_per_day": interval(lambda i: float(per_day[i].mean()), len(per_day))}


def ordered(entries: pd.DataFrame) -> pd.DataFrame:
    """Entries in report and time order, keeping their original position as 'position'."""
    keyed = entries.reset_index(drop=True).rename_axis("position").reset_index()
    keyed["_t"] = pd.to_datetime(keyed["t_start"], errors="coerce", utc=True)
    return keyed.sort_values(["doc", "_t"], kind="stable").drop(columns="_t").reset_index(
        drop=True)


def validation_entries(entries: pd.DataFrame) -> pd.DataFrame:
    train = training_entries(entries)
    return train[train["wellbore"].map(well_slot).isin(VALIDATION_SLOTS)]


def scored_400(test: pd.DataFrame) -> list[int]:
    """Positions of the 400 test rows distil scored (distil/problem/test.jsonl)."""
    config = PrepareConfig()
    return list(test.reset_index(drop=True).sample(config.distil_test_rows,
                                                   random_state=config.seed).index)


async def probabilities(inputs: Sequence[str], endpoint: Endpoint, system: str,
                        concurrency: int = CONCURRENCY) -> list[tuple[float, str]]:
    """P(problem) and the answered label of each input, in input order, with at most concurrency
    requests in flight."""
    limit = asyncio.Semaphore(concurrency)
    async with client(endpoint) as http:
        async def one(text: str) -> tuple[float, str]:
            async with limit:
                body = scored_request_body(system, text, PROBLEM_LABELS)
                response = await http.post(f"{endpoint.url}{CHAT_PATH}", json=body)
                response.raise_for_status()
                payload = response.json()
                return label_probability(payload, PROBLEM, PROBLEM_LABELS), reply_text(payload)

        return list(await asyncio.gather(*(one(text) for text in inputs)))


def predict(rows: str, port: int, out: Path, model: Path = MODEL) -> None:
    entries = pd.read_parquet(ACTIVITIES_FILE)
    chosen = validation_entries(entries) if rows == "validation" else held_out_entries(entries)
    key = new_api_key()
    with running_server(model, port, key, out.with_suffix(".log")) as url:
        scored = asyncio.run(probabilities(list(chosen["input"]), Endpoint(url, key),
                                           task_prompt(PROBLEM).system))
    out.write_text("".join(json.dumps({"position": i, "p_problem": p, "label": label}) + "\n"
                           for i, (p, label) in enumerate(scored)))
    write_model_record(out, MODEL)


def scored_frame(rows: pd.DataFrame, predictions: Path, terms: SafetyTerms) -> pd.DataFrame:
    lines = [json.loads(line) for line in predictions.read_text().splitlines()]
    if len(lines) != len(rows):
        raise ValueError(f"{predictions} has {len(lines)} rows, expected {len(rows)}")
    frame = rows.reset_index(drop=True).assign(
        p_problem=[line["p_problem"] for line in lines], label=[line["label"] for line in lines])
    frame["gold"] = frame["problem"] == PROBLEM
    frame["safety"] = [bool(matched_terms(text, terms)) for text in frame["comment"]]
    return ordered(frame)


def _row(name: str, scores: AlertScores) -> str:
    return (f"| {name} | {scores.entry_precision:.3f} | {scores.entry_recall:.3f} | "
            f"{scores.entry_f1:.3f} | {scores.event_recall:.3f} ({scores.caught}/{scores.events})"
            f" | {scores.false_alarm_events} | {scores.false_alarms_per_day:.3f} |")


HEADER = ("| Detector | Entry precision | Entry recall | Entry F1 | Event recall | "
          "False-alarm events | per report-day |\n| --- | --- | --- | --- | --- | --- | --- |")


def table(predictions: Path) -> None:
    rows = validation_entries(pd.read_parquet(ACTIVITIES_FILE))
    frame = scored_frame(rows, predictions, load_terms())
    gold, reports = list(frame["gold"]), list(frame["doc"])
    model = [(t, alert_scores(gold, list(frame["p_problem"] >= t), reports)) for t in THRESHOLDS]
    chosen = choose_threshold(model)
    print(f"Validation slots {', '.join(VALIDATION_SLOTS)}: {len(frame)} entries, "
          f"{len(set(reports))} report-days, in-sample for the shipped model.\n\n{HEADER}")
    for t, scores in model:
        print(_row(f"model, threshold {t}", scores))
    print(_row("safety terms alone", alert_scores(gold, list(frame["safety"]), reports)))
    for t in THRESHOLDS:
        combined = list((frame["p_problem"] >= t) | frame["safety"])
        print(_row(f"model {t} or safety terms", alert_scores(gold, combined, reports)))
    print(f"\nChosen threshold: {chosen} (rule: highest event recall of the model alone with at "
          f"most {MAX_FALSE_ALARMS_PER_DAY} false-alarm events per report-day)")


def detector_scores(name: str, gold: Sequence[bool], flagged: Sequence[bool],
                    reports: Sequence[str]) -> dict[str, object]:
    """Entry and event scores with their bootstrap intervals."""
    scores = alert_scores(gold, flagged, reports)
    return {"detector": name, **asdict(scores),
            "intervals": {**entry_intervals(gold, flagged),
                          **event_intervals(gold, flagged, reports)}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("predict", help="P(problem) per entry from our own llama-server")
    run.add_argument("--rows", choices=("validation", "test"), required=True)
    run.add_argument("--port", type=int, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--model", type=Path, default=MODEL, help="problem GGUF (default: shipped)")
    show = commands.add_parser("table", help="threshold table on the validation slots")
    show.add_argument("predictions", type=Path)
    args = parser.parse_args()
    if args.command == "predict":
        predict(args.rows, args.port, args.out, args.model)
    else:
        table(args.predictions)


if __name__ == "__main__":
    main()
