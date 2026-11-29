"""Markdown tables of the evaluation result (the dictionary written to results/metrics.json)."""

import json
from collections.abc import Sequence
from typing import Any

from pipeline.config import TASKS
from pipeline.evaluation.local_runs import UNTUNED

RERUN_PREFIX = "rerun_"


def _table(header: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def _ci(value: float, interval: Sequence[float]) -> str:
    return f"{value:.3f} [{interval[0]:.3f}, {interval[1]:.3f}]"


def _signed(value: float, interval: Sequence[float]) -> str:
    return f"{value:+.3f} [{interval[0]:+.3f}, {interval[1]:+.3f}]"


def methods_table(task: str, scores: dict[str, Any]) -> str:
    shown = {k: v for k, v in scores.items()
             if not k.startswith(RERUN_PREFIX) or k.removeprefix(RERUN_PREFIX) in UNTUNED}
    if task == "activity":
        return _table(["Method", "Accuracy [95% CI]", "Macro-F1 [95% CI]", "Invalid"],
                      [[s["name"], _ci(s["accuracy"], s["ci"]["accuracy"]),
                        _ci(s["macro_f1"], s["ci"]["macro_f1"]), s["invalid"]]
                       for s in shown.values()])
    return _table(["Method", "Precision", "Recall", "F1 [95% CI]", "MCC [95% CI]", "Accuracy",
                   "TP / FP / FN / TN", "Invalid"],
                  [[s["name"], f"{s['precision']:.3f}", f"{s['recall']:.3f}",
                    _ci(s["f1"], s["ci"]["f1"]), _ci(s["mcc"], s["ci"]["mcc"]),
                    f"{s['accuracy']:.3f}", f"{s['tp']} / {s['fp']} / {s['fn']} / {s['tn']}",
                    s["invalid"]] for s in shown.values()])


def lift_lines(lifts: dict[str, Any]) -> str:
    lines = []
    for task, lift in lifts.items():
        relative = "" if lift["relative"] is None else f", relative {lift['relative']:+.0%}"
        teacher = ("" if lift["teacher"] is None
                   else f", teacher (mean of 2 runs) {lift['teacher']:.3f}")
        lines.append(f"- {task} ({lift['metric']}): base {lift['base']:.3f}{teacher}, student on "
                     f"the laptop {_ci(lift['student'], lift['student_ci'])}; lift "
                     f"{_signed(lift['difference'], lift['ci'])}{relative}, exact McNemar "
                     f"p = {lift['mcnemar_p']:.3g}")
    return "\n".join(lines)


def comparisons_table(task: str, metric: str, result: dict[str, Any]) -> str:
    rows = []
    for name, c in result["comparisons"][task].items():
        diff = c["differences"][metric]
        m = c["mcnemar"]
        rows.append([name.replace("_", " "), _signed(diff["difference"], diff["ci"]),
                     f"{m['a_only']} / {m['b_only']}", f"{m['p_value']:.3g}"])
    return _table(["Comparison", f"{metric} difference [95% CI]",
                   "Laptop only right / other only right", "Exact McNemar p"], rows)


def quantisation_table(entry: dict[str, Any], reference: str) -> str:
    metric = entry["metric"]
    extra = [] if metric == "accuracy" else ["Accuracy"]
    rows = [[variant, f"{entry[variant]:.3f}",
             *([] if metric == "accuracy" else [f"{d['accuracy']:.3f}"]),
             f"{d['agreement_with_f16']:.2%}", f"{d[f'agreement_with_{reference}']:.2%}",
             f"{d['mcnemar_against_f16']['p_value']:.3g}", f"{d['file_mib']:.0f}",
             f"{d['latency_ms']['median']:.1f} / {d['latency_ms']['p95']:.1f}"]
            for variant, d in entry["details"].items()]
    return _table(["File", metric, *extra, "Agreement with F16",
                   f"Agreement with {reference}", "McNemar p against F16", "MiB",
                   "Median / p95 ms"], rows)


def teacher_table(result: dict[str, Any]) -> str:
    rows = []
    for task, t in result["teacher_errors"].items():
        rows.append([task, "shipped student (laptop)", t["teacher_wrong_rows"],
                     f"{t['student_repeats_teacher']:.2f}", f"{t['student_matches_crew']:.2f}",
                     f"{t['student_other']:.2f}", ""])
        for name, ref in t["references"].items():
            test = ref["repeat_mcnemar_student_vs_reference"]
            rows.append([task, f"{name} (never saw the teacher)", ref["teacher_wrong_rows"],
                         f"{ref['repeats_teacher_share']:.2f}",
                         f"{ref['matches_crew_share']:.2f}", f"{ref['other_share']:.2f}",
                         f"{test['a_only']} / {test['b_only']}, p = {test['p_value']:.3g}"])
    return _table(["Task", "Model", "Teacher errors", "Repeats the teacher", "Gives the crew label",
                   "Another label", "Only the student repeats / only this model, McNemar"], rows)


def events_table(events: dict[str, Any]) -> str:
    rows = []
    for name, d in events["detectors"].items():
        ci = d["intervals"]
        caught = _ci(d["event_recall"], ci["event_recall"])
        rows.append([name, _ci(d["entry_precision"], ci["entry_precision"]),
                     _ci(d["entry_recall"], ci["entry_recall"]), _ci(d["entry_f1"], ci["entry_f1"]),
                     f"{d['caught']} of {d['events']} ({caught})",
                     d["caught_on_first_entry"], d["false_alarm_events"],
                     _ci(d["false_alarms_per_day"], ci["false_alarms_per_day"])])
    return _table(["Detector", "Entry precision", "Entry recall", "Entry F1", "Events caught",
                   "On first entry", "False-alarm events", "per report-day"], rows)


def crew_convention_table(convention: dict[str, Any]) -> str:
    groups = (("safety term", "safety_terms"), ("safety category", "safety_categories"),
              ("plain word", "plain_words"))
    return _table(["Mention", "Counted as", "Training-well entries", "Labelled ok by the crews",
                   "Share ok"],
                  [[row["mention"], kind, row["entries"], row["crew_ok"], f"{row['ok_share']:.3f}"]
                   for kind, key in groups for row in convention[key]])


def selection_table(selection: dict[str, Any]) -> str:
    runs = _table(["Recipe", "Run", "MCC", "F1", "Precision", "Recall", "Events caught",
                   "False alarms per report-day"],
                  [[r["recipe"], r["run"], f"{r['mcc']:.3f}", f"{r['f1']:.3f}",
                    f"{r['precision']:.3f}", f"{r['recall']:.3f}",
                    f"{r['caught']} of {r['events']}",
                    f"{r['false_alarms_per_day']:.3f}"] for r in selection["runs"]])
    recipes = _table(["Recipe", "Mean MCC", "Seed gap", "Mean false alarms per report-day"],
                     [[r["recipe"], f"{r['mean_mcc']:.3f}", f"{r['mcc_gap']:.3f}",
                       f"{r['mean_false_alarms_per_day']:.3f}"] for r in selection["recipes"]])
    return (f"{runs}\n\n{recipes}\n\nNoise {selection['noise']:.3f}; qualified: "
            f"{', '.join(selection['qualified']) or 'none'}; winner: {selection['winner']}.")


def reliability_table(calibration: dict[str, Any]) -> str:
    rows = [[split, f"[{b['low']}, {b['high']})", b["entries"], b["problems"],
             f"{b['mean_probability']:.3f}", f"{b['observed_rate']:.3f}"]
            for split in ("validation", "test") for b in calibration[split]["bins"]]
    return _table(["Wells", "P(problem)", "Entries", "Crew problems", "Mean P(problem)",
                   "Observed problem rate"], rows)


def _num(value: float | None, digits: int = 3) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _speed(laptop: dict[str, Any] | None, task: str) -> str:
    run = (laptop or {}).get(task)
    return "n/a" if run is None else (f"{run['median_ms']:.0f} / {run['p95_ms']:.0f} ms, "
                                      f"{run['file_mib']:.0f} MiB")


def contestants_table(rows: list[dict[str, Any]]) -> str:
    def get(scores: dict[str, float] | None, key: str) -> float | None:
        return None if scores is None else scores[key]

    return _table(["Contestant", "Activity accuracy", "Activity macro-F1", "Problem F1",
                   "Precision", "Recall", "Activity laptop median / p95, file",
                   "Problem laptop median / p95, file", "Cost per 1,000 entries", "Offline"],
                  [[r["name"], _num(get(r["activity"], "accuracy")),
                    _num(get(r["activity"], "macro_f1")), _num(get(r["problem"], "f1")),
                    _num(get(r["problem"], "precision")), _num(get(r["problem"], "recall")),
                    _speed(r["laptop"], "activity"), _speed(r["laptop"], "problem"),
                    "$0 marginal" if r["offline"] else (
                        "n/a" if r["cost_per_1000_entries"] is None
                        else f"${r['cost_per_1000_entries']:.2f}"),
                    "yes" if r["offline"] else "no"] for r in rows])


def ablation_table(rows: list[dict[str, Any]]) -> str:
    def cell(part: dict[str, Any] | None, metric: str) -> str:
        return "n/a" if part is None else f"{part[metric]:.3f} ({part['student']})"

    return _table(["Group", "Variant", "Activity accuracy", "Activity macro-F1", "Problem F1",
                   "Problem MCC", "Activity laptop", "Problem laptop"],
                  [[r["group"], r["variant"], cell(r["activity"], "accuracy"),
                    cell(r["activity"], "macro_f1"), cell(r["problem"], "f1"),
                    cell(r["problem"], "mcc"),
                    _speed({"activity": (r["activity"] or {}).get("laptop")}, "activity"),
                    _speed({"problem": (r["problem"] or {}).get("laptop")}, "problem")]
                   for r in rows])


def render(result: dict[str, Any]) -> str:
    parts = [f"Scored rows: {result['rows']['scored']}; test-well entries: "
             f"{result['rows']['test_entries']}.", "## Lift over the base model",
             lift_lines(result["lift"]),
             f"## Lift on the {result['clean_holdout']['rows']} test-well entries outside the "
             "scored rows (no choice used them)",
             lift_lines({task: result["clean_holdout"][task]["lift"] for task in TASKS})]
    for task in TASKS:
        metric = result["lift"][task]["metric"]
        parts += [f"## {task}, every method", methods_table(task, result["methods"][task]),
                  f"## {task}, the laptop student against each method",
                  comparisons_table(task, metric, result)]
    parts += ["## Laptop against platform", "\n".join(
        f"- {task}: {share:.2%} of rows agree; McNemar p = "
        f"{result['parity_details'][task]['mcnemar_laptop_vs_platform']['p_value']:.3g}"
        for task, share in result["parity"].items())]
    parts += ["## Quantisation, shipped models"]
    parts += [f"### {task}\n" + quantisation_table(result["quantisation"][task], "platform")
              for task in TASKS]
    parts += ["### activity, iteration 2 (the K-quant files in models/)",
              quantisation_table(result["quantisation_iteration_2"], "realall_q06")]
    parts += ["## Latency on the laptop (Q8_0, one request at a time, warm)", "\n".join(
        f"- {task}: median {lat['median']:.1f} ms, p95 {lat['p95']:.1f} ms over {lat['rows']} "
        f"requests; load average {lat['load_average_before'][0]:.2f} before, "
        f"{lat['load_average_after'][0]:.2f} after"
        for task, lat in result["latency_ms"].items()) + f"\n- phone: {result['phone_latency']}"]
    parts += ["## Teacher errors", teacher_table(result)]
    parts += [f"## Problem events, {result['events']['entries']} test-well entries, "
              f"{result['events']['report_days']} report-days", events_table(result["events"])]
    parts += ["## Calibration of P(problem)", reliability_table(result["calibration"]),
              f"Threshold chosen again on the validation wells: "
              f"{result['calibration']['chosen_threshold']} (shipped "
              f"{result['calibration']['shipped_threshold']})"]
    parts += ["## How the crews label kicks, stuck pipe, losses and overpull (training wells)",
              crew_convention_table(result["crew_convention"]),
              "## Aimed top-up selection on the validation slots", selection_table(
                  result["selection"])]
    parts += ["## Contestants (same 400 rows)", contestants_table(result["contestants"]),
              "## Ablation", ablation_table(result["ablation"])]
    hidden = result["hidden_problems"]
    parts += ["## Hidden-problem check", f"{hidden['sample']} of {hidden['population']} crew-ok "
              f"entries flagged by the shipped detector (seed {hidden['seed']}): "
              f"{hidden['counts']}; judged by {hidden['judge']}"]
    parts += ["## Reproducibility", "```json",
              json.dumps(result["reproducibility"], indent=1), "```"]
    return "\n\n".join(parts)
