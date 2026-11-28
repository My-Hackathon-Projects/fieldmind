"""Recompute every reported metric from the raw prediction files and write results/metrics.json.

Run: python -m pipeline.evaluation.report [--local-runs DIR] [--out results/metrics.json]
     (or: make evaluate)
Inputs, all git-ignored: make data, the distil labs downloads in distil/runs, the verification's
base-model runs in logs/verification/work/metrics, and our own laptop runs
(python -m pipeline.evaluation.local_runs --port <free port> --out DIR). A missing input stops the
run with the list of every missing file. Scored rows: the 400 test-well entries of
distil/<task>/test.jsonl; events: all test-well entries.
"""

import argparse
import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pandas as pd

from pipeline.config import ROOT, TASKS
from pipeline.data.distil_export import read_rows
from pipeline.data.labels import OK, PROBLEM
from pipeline.data.split import TRAIN
from pipeline.evaluation import report_tables
from pipeline.evaluation.baselines import keyword_problem, majority, tfidf_predict
from pipeline.evaluation.calibration import expected_calibration_error, reliability
from pipeline.evaluation.events import event_report
from pipeline.evaluation.local_eval import latency_ms
from pipeline.evaluation.local_runs import DEFAULT_OUT, QUANTISATIONS, RUNS_FILE
from pipeline.evaluation.problem_alerts import (
    THRESHOLDS,
    alert_scores,
    choose_threshold,
    held_out_entries,
    scored_400,
    scored_frame,
    validation_entries,
)
from pipeline.evaluation.scored_rows import (
    ScoredSet,
    agreement,
    comparison,
    fragile_labels,
    lift,
    mean_metrics,
    method_scores,
    per_class_table,
    synthetic_top_up,
    teacher_errors,
)
from pipeline.evaluation.significance import CI_PERCENTILES, RESAMPLES, SEED, mcnemar
from pipeline.evaluation.sources import (
    ACTIVITIES,
    LABELS_FILE,
    VERIFICATION,
    MissingInputs,
    methods,
    read_predictions,
    relative,
    require,
    sha256,
)
from server.safety import SAFETY_TERMS_FILE, THRESHOLD_FILE, load_terms, load_threshold

DEFAULT_RESULT = ROOT / "results" / "metrics.json"
TEACHER_RUNS = ("glm_v2_r1", "glm_v2_r2")
STUDENT, PLATFORM, BASE = "laptop", "platform", "base"
COMPARED = ("base", "glm_v2_r1", "glm_v2_r2", "gpt", "kimi", "claude", "tfidf", "keyword",
            "majority", "platform")
# Models that never saw the teacher's output. For activity, the same student trained on every
# real row and no generated row is the closest control; zero-shot large models share the
# teacher's prompt, so they show how often reading the definitions leads to the same mistake.
TEACHER_REFERENCES = {"activity": ("tfidf", "realall_q06_laptop", "gpt", "kimi"),
                      "problem": ("tfidf", "gpt", "kimi")}
QUANTISED = ("f16", "q8_0", *(kind.lower() for kind in QUANTISATIONS))
ITERATION_2_PREFIX = "it2-"
MIB = 1 << 20
DECIMALS = 4
P_VALUE_DIGITS = 3
TARGET = {"activity": "label", "problem": "problem"}
PROBABILITY_FILES = ("test-probabilities.jsonl", "validation-probabilities.jsonl")
VERIFICATION_PROBABILITIES = VERIFICATION / "m5-refresh"
PHONE_LATENCY = ("not measured: needs the phone; the last device timing (489 ms for the problem "
                 "check) predates the change to one request per label")


def local_file(local: Path, name: str) -> Path:
    return local / f"{name}.jsonl"


def inputs(local: Path) -> list[Path]:
    stored = [m.path for task in TASKS for m in methods(task)]
    runs = [local_file(local, f"{task}-{variant}") for task in TASKS
            for variant in ("base", *QUANTISED)]
    runs += [local_file(local, f"activity-{ITERATION_2_PREFIX}{v}") for v in QUANTISED]
    probabilities = [local / name for name in PROBABILITY_FILES]
    reference = [VERIFICATION_PROBABILITIES / name for name in PROBABILITY_FILES]
    data = [ACTIVITIES, LABELS_FILE, *(ROOT / "distil" / t / "test.jsonl" for t in TASKS)]
    return [*data, *stored, *runs, local / RUNS_FILE, *probabilities, *reference,
            SAFETY_TERMS_FILE, THRESHOLD_FILE]


def baselines(entries: pd.DataFrame, test: pd.DataFrame, task: str) -> dict[str, list[str]]:
    """Predictions for every test-well entry, in test order, from the training wells only."""
    train, target = entries[entries["split"] == TRAIN], TARGET[task]
    result = {"tfidf": tfidf_predict(list(train["input"]), list(train[target]),
                                     list(test["input"])),
              "majority": majority(list(train[target]), len(test))}
    if task == PROBLEM:
        result["keyword"] = keyword_problem(list(test["comment"]))
    return result


def scored_set(task: str, test: pd.DataFrame, positions: Sequence[int],
               computed: dict[str, list[str]], local: Path) -> tuple[ScoredSet, dict[str, str]]:
    rows = read_rows(ROOT / "distil" / task / "test.jsonl")
    if [r.user for r in rows] != list(test["input"].iloc[list(positions)]):
        raise ValueError(f"distil/{task}/test.jsonl is not the scored_400 sample of the test wells")
    gold = [r.answer for r in rows]
    predictions, names = {}, {}
    for method in methods(task):
        stored = read_predictions(method.path)
        if stored.gold != gold:
            raise ValueError(f"{method.path} has other gold labels than distil/{task}/test.jsonl")
        predictions[method.key], names[method.key] = stored.predictions, method.name
    for key, labels in computed.items():
        predictions[key] = [labels[i] for i in positions]
    names |= {"tfidf": "TF-IDF + logistic regression", "majority": "Majority class",
              "keyword": "Keyword rules (entry only)"}
    for variant in ("base", *QUANTISED):
        run = read_predictions(local_file(local, f"{task}-{variant}"))
        predictions[f"rerun_{variant}"] = run.predictions
        names[f"rerun_{variant}"] = f"our laptop run, {variant}"
    if task == "activity":
        for variant in QUANTISED:
            key = f"rerun_{ITERATION_2_PREFIX}{variant}"
            predictions[key] = read_predictions(
                local_file(local, f"activity-{ITERATION_2_PREFIX}{variant}")).predictions
            names[key] = f"our laptop run, iteration 2, {variant}"
    labels = (json.loads(LABELS_FILE.read_text())["labels"] if task == "activity"
              else [PROBLEM, OK])
    return ScoredSet(task, labels, gold, predictions), names


def quantisation(scored: ScoredSet, prefix: str, metric: str, local: Path,
                 runs: dict[str, Any], reference: str) -> dict[str, Any]:
    """Each quantisation of one model on the scored rows, against its own F16 file."""
    f16 = f"rerun_{prefix}f16"
    result: dict[str, Any] = {"metric": metric}
    details = {}
    for variant in QUANTISED:
        key = f"rerun_{prefix}{variant}"
        result[variant] = scored.metrics(key)[metric]
        name = f"{scored.task}-{prefix}{variant}"
        details[variant] = {
            "accuracy": scored.metrics(key)["accuracy"],
            "agreement_with_f16": agreement(scored.predictions[key], scored.predictions[f16]),
            f"agreement_with_{reference}": agreement(scored.predictions[key],
                                                     scored.predictions[reference]),
            "mcnemar_against_f16": asdict(mcnemar(scored.correct(key), scored.correct(f16))),
            "file_mib": runs[name]["model_bytes"] / MIB,
            "file": relative(Path(runs[name]["model"])),
            "sha256": runs[name]["model_sha256"],
            "latency_ms": latency_ms(read_predictions(local_file(local, name)).latencies_ms or []),
        }
    result["details"] = details
    return result


def probability_agreement(ours: Path, theirs: Path, threshold: float) -> dict[str, Any]:
    a = [json.loads(line) for line in ours.read_text().splitlines()]
    b = [json.loads(line) for line in theirs.read_text().splitlines()]
    if len(a) != len(b):
        raise ValueError(f"{ours} has {len(a)} rows, {theirs} has {len(b)}")
    return {"rows": len(a),
            "labels_equal": sum(x["label"] == y["label"] for x, y in zip(a, b, strict=True)),
            "largest_probability_difference": max(abs(x["p_problem"] - y["p_problem"])
                                                  for x, y in zip(a, b, strict=True)),
            "other_side_of_threshold": sum((x["p_problem"] >= threshold)
                                           != (y["p_problem"] >= threshold)
                                           for x, y in zip(a, b, strict=True))}


def calibration(entries: pd.DataFrame, test_frame: pd.DataFrame, local: Path,
                threshold: float) -> dict[str, Any]:
    """Reliability of P(problem) on the validation wells (training wells, in-sample for the
    model) and on the test wells, and the threshold choice repeated on the validation wells."""
    validation = scored_frame(validation_entries(entries),
                              local / "validation-probabilities.jsonl", load_terms())
    gold, reports = list(validation["gold"]), list(validation["doc"])
    table = [(t, alert_scores(gold, list(validation["p_problem"] >= t), reports))
             for t in THRESHOLDS]
    with_terms = alert_scores(gold, list((validation["p_problem"] >= threshold)
                                         | validation["safety"]), reports)

    def bins(frame: pd.DataFrame) -> dict[str, Any]:
        found = reliability(list(frame["p_problem"]), list(frame["gold"]))
        return {"bins": [asdict(b) for b in found],
                "expected_calibration_error": expected_calibration_error(found)}

    return {"validation_entries": len(validation), "validation_report_days": len(set(reports)),
            "validation": bins(validation), "test": bins(test_frame),
            "threshold_table": [{"threshold": t, **asdict(s)} for t, s in table],
            "validation_shipped_detector": asdict(with_terms),
            "chosen_threshold": choose_threshold(table), "shipped_threshold": threshold,
            "threshold_reproduced": choose_threshold(table) == threshold}


def rounded(value: Any, key: str = "") -> Any:
    """Floats to DECIMALS places; p-values to P_VALUE_DIGITS significant digits."""
    if isinstance(value, dict):
        return {k: rounded(v, k) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [rounded(v, key) for v in value]
    if isinstance(value, float):
        is_p = key.endswith("p_value") or key.endswith("_p")
        return float(f"{value:.{P_VALUE_DIGITS}g}") if is_p else round(value, DECIMALS)
    return value


def evaluate(local: Path) -> dict[str, Any]:
    require(inputs(local), "Make the laptop runs with: python -m pipeline.evaluation.local_runs "
            f"--port <free port> --out {local}; the other files come from make data and the "
            "distil labs downloads.")
    entries = pd.read_parquet(ACTIVITIES)
    test = held_out_entries(entries).reset_index(drop=True)
    positions = scored_400(test)
    runs = {r["name"]: r for r in json.loads((local / RUNS_FILE).read_text())}
    threshold = load_threshold()
    result: dict[str, Any] = {
        "generated_by": "python -m pipeline.evaluation.report",
        "rows": {"scored": len(positions), "test_entries": len(test)},
        "bootstrap": {"resamples": RESAMPLES, "seed": SEED, "percentiles": CI_PERCENTILES},
        "lift": {}, "parity": {}, "quantisation": {}, "teacher_errors": {}, "latency_ms": {},
        "phone_latency": PHONE_LATENCY, "methods": {}, "teacher_mean": {}, "comparisons": {},
        "parity_details": {}, "teacher_runs_agreement": {}, "reproducibility": {},
    }
    computed_all = {}
    for task in TASKS:
        computed = baselines(entries, test, task)
        computed_all[task] = computed
        scored, names = scored_set(task, test, positions, computed, local)
        result["lift"][task] = lift(scored, BASE, STUDENT, TEACHER_RUNS)
        metric = result["lift"][task]["metric"]
        result["parity"][task] = agreement(scored.predictions[STUDENT],
                                           scored.predictions[PLATFORM])
        result["parity_details"][task] = {
            "agreeing_rows": round(result["parity"][task] * len(scored.gold)),
            "mcnemar_laptop_vs_platform": asdict(mcnemar(scored.correct(STUDENT),
                                                         scored.correct(PLATFORM)))}
        result["methods"][task] = {key: {"name": names[key], **method_scores(scored, key)}
                                   for key in scored.predictions}
        result["teacher_mean"][task] = mean_metrics(scored, TEACHER_RUNS)
        result["comparisons"][task] = {f"laptop_vs_{other}": comparison(scored, STUDENT, other)
                                       for other in COMPARED if other in scored.predictions}
        result["teacher_runs_agreement"][task] = agreement(
            scored.predictions[TEACHER_RUNS[0]], scored.predictions[TEACHER_RUNS[1]])
        result["quantisation"][task] = quantisation(scored, "", metric, local, runs, PLATFORM)
        result["teacher_errors"][task] = teacher_errors(scored, TEACHER_RUNS, STUDENT,
                                                        TEACHER_REFERENCES[task])
        q8 = read_predictions(local_file(local, f"{task}-q8_0")).latencies_ms or []
        name = f"{task}-q8_0"
        result["latency_ms"][task] = {**latency_ms(q8), "rows": len(q8),
                                      "load_average_before": runs[name]["load_average_before"],
                                      "load_average_after": runs[name]["load_average_after"]}
        result["reproducibility"][task] = {
            "laptop_rerun_q8_0_agrees_with_stored_laptop": agreement(
                scored.predictions["rerun_q8_0"], scored.predictions[STUDENT]),
            "base_rerun_agrees_with_stored_base": agreement(scored.predictions["rerun_base"],
                                                            scored.predictions[BASE])}
        if task == "activity":
            result["quantisation_iteration_2"] = quantisation(
                scored, ITERATION_2_PREFIX, metric, local, runs, "realall_q06")
            result["reproducibility"][task]["iteration_2_rerun_q8_0_agrees_with_stored"] = (
                agreement(scored.predictions["rerun_it2-q8_0"],
                          scored.predictions["realall_q06_laptop"]))
            result["per_class"] = per_class_table(scored, {"laptop": STUDENT, "platform": PLATFORM,
                                                           "gpt": "gpt", "tfidf": "tfidf"})
            result["fragile_labels"] = fragile_labels(scored, [STUDENT, PLATFORM, "tfidf", "gpt",
                                                               "kimi", "glm_v2_r1", "glm_v2_r2"])
            result["synthetic_top_up"] = synthetic_top_up(
                scored, ["realall_q06", "mix_noise"], [PLATFORM, "mix_real_all_syn_500_seed2"])
    frame = scored_frame(test, local / "test-probabilities.jsonl", load_terms())
    problem_baselines = {"TF-IDF + logistic regression": computed_all[PROBLEM]["tfidf"],
                         "keyword rules": computed_all[PROBLEM]["keyword"]}
    result["events"] = event_report(frame, threshold, problem_baselines, positions)
    result["calibration"] = calibration(entries, frame, local, threshold)
    result["reproducibility"]["event_probabilities"] = {
        name: probability_agreement(local / name, VERIFICATION_PROBABILITIES / name, threshold)
        for name in PROBABILITY_FILES}
    result["inputs"] = {relative(path): sha256(path) for path in inputs(local)}
    return {key: rounded(value, key) for key, value in result.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--local-runs", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--out", type=Path, default=DEFAULT_RESULT)
    args = parser.parse_args()
    try:
        result = evaluate(args.local_runs)
    except MissingInputs as error:
        raise SystemExit(str(error)) from error
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    print(report_tables.render(result))
    print(f"\nwrote {relative(args.out)}")


if __name__ == "__main__":
    main()
