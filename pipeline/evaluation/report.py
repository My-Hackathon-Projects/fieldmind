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
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pandas as pd

from pipeline.config import ROOT, TASKS, PrepareConfig
from pipeline.data.distil_export import read_rows
from pipeline.data.labels import OK, PROBLEM
from pipeline.data.split import TRAIN
from pipeline.digest import sha256_file
from pipeline.evaluation import report_tables
from pipeline.evaluation.ablation import ablation_rows
from pipeline.evaluation.baselines import keyword_problem, majority, tfidf_predict
from pipeline.evaluation.calibration import expected_calibration_error, reliability
from pipeline.evaluation.contestants import contestant_rows
from pipeline.evaluation.data_summary import data_summary, preparation_counts
from pipeline.evaluation.events import event_report
from pipeline.evaluation.hidden_problems import flagged_ok
from pipeline.evaluation.hidden_problems import sample as hidden_sample
from pipeline.evaluation.hidden_problems import summary as hidden_summary
from pipeline.evaluation.laptop_runs import (
    laptop_speed,
    local_file,
    probability_agreement,
    quantisation,
)
from pipeline.evaluation.leakage import overlap, overlap_counts, training_text, uploads
from pipeline.evaluation.local_eval import latency_ms
from pipeline.evaluation.local_runs import (
    DEFAULT_OUT,
    ITERATION_2_PREFIX,
    RUNS_FILE,
    TEST_WELLS_RUN,
    local_models,
)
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
    rows_digest,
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
HIDDEN_PROBLEMS = ROOT / "results" / "hidden-problems.json"
DECIMALS = 4
P_VALUE_DIGITS = 3
TARGET = {"activity": "label", "problem": "problem"}
PROBABILITY_FILES = ("test-probabilities.jsonl", "validation-probabilities.jsonl")
VERIFICATION_PROBABILITIES = VERIFICATION / "m5-refresh"
PHONE_LATENCY = ("not measured: needs the phone; the last device timing (489 ms for the problem "
                 "check) predates the change to one request per label")


def raw_files() -> list[Path]:
    """The raw report files make raw-data downloads; the folder itself when there are none, so
    the missing-input message names it."""
    folder = PrepareConfig().raw_dir
    return sorted(folder.glob("*.parquet")) or [folder]


def inputs(local: Path) -> list[Path]:
    stored = [m.path for task in TASKS for m in methods(task)]
    runs = [local_file(local, spec.name) for spec in local_models(local)]
    probabilities = [local / name for name in PROBABILITY_FILES]
    reference = [VERIFICATION_PROBABILITIES / name for name in PROBABILITY_FILES]
    data = [ACTIVITIES, LABELS_FILE, *(ROOT / "distil" / t / "test.jsonl" for t in TASKS),
            *raw_files(), *uploads()]
    return [*data, *stored, *runs, local_file(local, TEST_WELLS_RUN), local / RUNS_FILE,
            *probabilities, *reference, SAFETY_TERMS_FILE, THRESHOLD_FILE, HIDDEN_PROBLEMS]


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
    for spec in local_models(local):
        if spec.task == task:
            run = read_predictions(local_file(local, spec.name))
            if run.gold != gold:
                raise ValueError(f"our run {spec.name} has other gold labels than the scored rows")
            predictions[f"rerun_{spec.variant}"] = run.predictions
            names[f"rerun_{spec.variant}"] = f"our laptop run, {spec.variant} ({spec.model.name})"
    labels = (json.loads(LABELS_FILE.read_text())["labels"] if task == "activity"
              else [PROBLEM, OK])
    return ScoredSet(task, labels, gold, predictions), names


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


def held_out_sets(test: pd.DataFrame, computed: dict[str, dict[str, list[str]]],
                  local: Path) -> dict[str, ScoredSet]:
    """Every test-well entry, for the methods that have a prediction for each of them."""
    activity = read_predictions(local_file(local, TEST_WELLS_RUN))
    if activity.gold != list(test["label"]):
        raise ValueError(f"{TEST_WELLS_RUN}.jsonl does not follow the test-well entries")
    problem = [json.loads(line)["label"] for line in
               (local / PROBABILITY_FILES[0]).read_text().splitlines()]
    labels = json.loads(LABELS_FILE.read_text())["labels"]
    return {"activity": ScoredSet("activity", labels, list(test["label"]),
                                  {**computed["activity"], STUDENT: activity.predictions}),
            "problem": ScoredSet("problem", [PROBLEM, OK], list(test["problem"]),
                                 {**computed["problem"], STUDENT: problem})}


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
        "rows": {"scored": len(positions), "test_entries": len(test),
                 "positions": "places among the test-well entries of data/activities.parquet "
                              "(split == test, file order); rows_sha256 is sha256 of the sorted "
                              "positions joined by commas"},
        "data": {**data_summary(entries, test, positions),
                 "preparation": preparation_counts(PrepareConfig())},
        "bootstrap": {"resamples": RESAMPLES, "seed": SEED, "percentiles": CI_PERCENTILES},
        "lift": {}, "parity": {}, "quantisation": {}, "teacher_errors": {}, "latency_ms": {},
        "phone_latency": PHONE_LATENCY, "methods": {}, "teacher_mean": {}, "comparisons": {},
        "parity_details": {}, "teacher_runs_agreement": {}, "reproducibility": {},
    }
    computed_all, sets = {}, {}
    scored_rows = {"rows": len(positions), "rows_sha256": rows_digest(positions)}
    every_row = {"rows": len(test), "rows_sha256": rows_digest(range(len(test)))}
    for task in TASKS:
        computed = baselines(entries, test, task)
        computed_all[task] = computed
        scored, names = scored_set(task, test, positions, computed, local)
        sets[task] = scored
        result["lift"][task] = {**lift(scored, BASE, STUDENT, TEACHER_RUNS), **scored_rows}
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
    speed = laptop_speed(local, runs)
    loads = [r[key][0] for r in runs.values()
             for key in ("load_average_before", "load_average_after")]
    result["laptop_load_average_1_min"] = {"lowest": min(loads), "highest": max(loads)}
    result["base_answers"] = {task: dict(Counter(sets[task].predictions[BASE]).most_common())
                              for task in TASKS}
    found = overlap(list(test["comment"]), training_text(uploads()))
    train_inputs = list(entries.loc[entries["split"] == TRAIN, "input"])
    result["leakage"] = {
        "uploads": [relative(path) for path in uploads()],
        **overlap_counts(found, list(test["comment"]), positions, train_inputs)}
    result["contestants"] = [
        {**row, **scored_rows, "test_wells": {**row["test_wells"], **every_row}}
        for row in contestant_rows(sets, held_out_sets(test, computed_all, local), speed)]
    result["ablation"] = ablation_rows(sets, speed)
    result["hidden_problems"] = hidden_summary(json.loads(HIDDEN_PROBLEMS.read_text()),
                                               hidden_sample(flagged_ok(frame, threshold)))
    result["inputs"] = {relative(path, local): sha256_file(path) for path in inputs(local)}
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
