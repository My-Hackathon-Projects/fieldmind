"""Problem alerts scored the way a rig user meets them: per entry, and per event, where an event is
a run of consecutive crew-flagged entries in one report. Detectors: the problem model's
probability against a threshold, the safety terms, and both.

Run (own llama-server on a free port; the validation slots are training wells, so validation is
in-sample for the shipped model):
  python -m pipeline.evaluation.problem_alerts predict --rows validation --port 8231 --out val.jsonl
  python -m pipeline.evaluation.problem_alerts table val.jsonl
  python -m pipeline.evaluation.problem_alerts predict --rows test --port 8231 --out test.jsonl
  python -m pipeline.evaluation.problem_alerts test test.jsonl --out test-scores.json
"""

import argparse
import asyncio
import json
import secrets
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from pipeline.config import DATA_DIR, ROOT, PrepareConfig
from pipeline.data.labels import OK, PROBLEM
from pipeline.data.split import TEST, TRAIN, well_slot
from pipeline.inference.chat import CHAT_PATH, label_probability, reply_text, scored_request_body
from pipeline.inference.llama_server import running_server
from server.safety import SafetyTerms, load_terms, load_threshold, matched_terms

VALIDATION_SLOTS = ("NO 15/9-F-14", "NO 15/9-F-5", "NO 15/9-F-7", "NO 15/9-F-9")
THRESHOLDS = (0.5, 0.4, 0.3, 0.25, 0.2, 0.15, 0.1, 0.075, 0.05, 0.03, 0.02, 0.01)
SHIPPED_THRESHOLD = 0.5
# One false alarm every two report-days, fixed before the validation table was computed.
MAX_FALSE_ALARMS_PER_DAY = 0.5
LABELS = (PROBLEM, OK)
MODEL = ROOT / "models" / "fm-problem-q8_0.gguf"
REQUEST_TIMEOUT_S = 60.0
CONCURRENCY = 4
RESAMPLES = 1000
SEED = 20261128
CI_PERCENTILES = (2.5, 97.5)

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


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def alert_scores(gold: Sequence[bool], flagged: Sequence[bool],
                 reports: Sequence[str]) -> AlertScores:
    g, f = np.asarray(gold, dtype=bool), np.asarray(flagged, dtype=bool)
    tp, fp, fn = int((g & f).sum()), int((~g & f).sum()), int((g & ~f).sum())
    gold_events = events(list(g), reports)
    caught = sum(bool(f[a:b + 1].any()) for a, b in gold_events)
    false_alarms = sum(not g[a:b + 1].any() for a, b in events(list(f), reports))
    days = len(set(reports))
    return AlertScores(
        tp=tp, fp=fp, fn=fn, entry_precision=_ratio(tp, tp + fp), entry_recall=_ratio(tp, tp + fn),
        entry_f1=_ratio(2 * tp, 2 * tp + fp + fn), events=len(gold_events), caught=caught,
        event_recall=_ratio(caught, len(gold_events)), false_alarm_events=false_alarms,
        report_days=days, false_alarms_per_day=false_alarms / days if days else 0.0)


def choose_threshold(table: Sequence[tuple[float, AlertScores]],
                     max_false_alarms_per_day: float = MAX_FALSE_ALARMS_PER_DAY) -> float:
    """Highest event recall within the false-alarm budget; a tie goes to the higher threshold."""
    allowed = [(scores.event_recall, threshold) for threshold, scores in table
               if scores.false_alarms_per_day <= max_false_alarms_per_day]
    if not allowed:
        raise ValueError(f"no threshold keeps false alarms at {max_false_alarms_per_day} per day")
    return max(allowed)[1]


def interval(statistic: Callable[[np.ndarray], float], size: int) -> tuple[float, float]:
    """Percentile bootstrap over positions 0..size-1, fixed seed."""
    rng = np.random.default_rng(SEED)
    values = [statistic(rng.integers(0, size, size)) for _ in range(RESAMPLES)]
    low, high = np.percentile(values, CI_PERCENTILES)
    return float(low), float(high)


def entry_intervals(gold: Sequence[bool],
                    flagged: Sequence[bool]) -> dict[str, tuple[float, float]]:
    g, f = np.asarray(gold, dtype=bool), np.asarray(flagged, dtype=bool)

    def metric(name: str) -> Callable[[np.ndarray], float]:
        def value(i: np.ndarray) -> float:
            tp, fp, fn = (g[i] & f[i]).sum(), (~g[i] & f[i]).sum(), (g[i] & ~f[i]).sum()
            parts = {"entry_precision": (tp, tp + fp), "entry_recall": (tp, tp + fn),
                     "entry_f1": (2 * tp, 2 * tp + fp + fn)}
            return _ratio(*(int(x) for x in parts[name]))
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
    train = entries[entries["split"] == TRAIN]
    return train[train["wellbore"].map(well_slot).isin(VALIDATION_SLOTS)]


def held_out_entries(entries: pd.DataFrame) -> pd.DataFrame:
    return entries[entries["split"] == TEST]


def scored_400(test: pd.DataFrame) -> list[int]:
    """Positions of the 400 test rows distil scored (distil/problem/test.jsonl)."""
    config = PrepareConfig()
    return list(test.reset_index(drop=True).sample(config.distil_test_rows,
                                                   random_state=config.seed).index)


async def probabilities(inputs: Sequence[str], url: str, system: str,
                        api_key: str) -> list[tuple[float, str]]:
    limit = asyncio.Semaphore(CONCURRENCY)
    headers = {"Authorization": f"Bearer {api_key}"}
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S, headers=headers) as client:
        async def one(text: str) -> tuple[float, str]:
            async with limit:
                body = scored_request_body(system, text, LABELS)
                response = await client.post(f"{url}{CHAT_PATH}", json=body)
                response.raise_for_status()
                payload = response.json()
                return label_probability(payload, PROBLEM, LABELS), reply_text(payload)
        return list(await asyncio.gather(*(one(text) for text in inputs)))


def predict(rows: str, port: int, out: Path) -> None:
    entries = pd.read_parquet(DATA_DIR / "activities.parquet")
    chosen = validation_entries(entries) if rows == "validation" else held_out_entries(entries)
    system = json.loads((ROOT / "distil" / PROBLEM / "job_description.json").read_text())[
        "task_description"]
    key = secrets.token_urlsafe(24)
    with running_server(MODEL, port, key, out.with_suffix(".log")) as url:
        scored = asyncio.run(probabilities(list(chosen["input"]), url, system, key))
    out.write_text("".join(json.dumps({"position": i, "p_problem": p, "label": label}) + "\n"
                           for i, (p, label) in enumerate(scored)))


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
    rows = validation_entries(pd.read_parquet(DATA_DIR / "activities.parquet"))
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


def _with_intervals(name: str, gold: Sequence[bool], flagged: Sequence[bool],
                    reports: Sequence[str]) -> dict[str, object]:
    scores = alert_scores(gold, flagged, reports)
    return {"detector": name, **asdict(scores),
            "intervals": {**entry_intervals(gold, flagged),
                          **event_intervals(gold, flagged, reports)}}


def score_held_out(predictions: Path, out: Path) -> None:
    entries = pd.read_parquet(DATA_DIR / "activities.parquet")
    rows = held_out_entries(entries)
    frame = scored_frame(rows, predictions, load_terms())
    threshold = load_threshold()
    detectors = {
        f"model alone, threshold {SHIPPED_THRESHOLD} (shipped)": frame["p_problem"]
        >= SHIPPED_THRESHOLD,
        f"model alone, threshold {threshold}": frame["p_problem"] >= threshold,
        f"model {threshold} or safety terms": (frame["p_problem"] >= threshold) | frame["safety"],
    }
    sample = frame["position"].isin(scored_400(rows))
    gold, reports = list(frame["gold"]), list(frame["doc"])
    result = {
        "label_agrees_with_probability": int(
            ((frame["label"] == PROBLEM) == (frame["p_problem"] >= SHIPPED_THRESHOLD)).sum()),
        "all_3038": [_with_intervals(name, gold, list(flags), reports)
                     for name, flags in detectors.items()],
        "rows_400": [{"detector": name, **asdict(alert_scores(
            list(frame["gold"][sample]), list(flags[sample]), list(frame["doc"][sample]))),
            "intervals": entry_intervals(list(frame["gold"][sample]), list(flags[sample]))}
            for name, flags in detectors.items()],
    }
    out.write_text(json.dumps(result, indent=1))
    print(json.dumps(result, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("predict", help="P(problem) per entry from our own llama-server")
    run.add_argument("--rows", choices=("validation", "test"), required=True)
    run.add_argument("--port", type=int, required=True)
    run.add_argument("--out", type=Path, required=True)
    show = commands.add_parser("table", help="threshold table on the validation slots")
    show.add_argument("predictions", type=Path)
    final = commands.add_parser("test", help="score the shipped choice on the test wells, once")
    final.add_argument("predictions", type=Path)
    final.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "predict":
        predict(args.rows, args.port, args.out)
    elif args.command == "table":
        table(args.predictions)
    else:
        score_held_out(args.predictions, args.out)


if __name__ == "__main__":
    main()
