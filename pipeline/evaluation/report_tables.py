"""Markdown tables of the evaluation result (the dictionary written to results/metrics.json)."""

import json
from collections.abc import Sequence
from typing import Any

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
    shown = {k: v for k, v in scores.items() if not k.startswith(RERUN_PREFIX)}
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


def lift_lines(result: dict[str, Any]) -> str:
    lines = []
    for task, lift in result["lift"].items():
        relative = "" if lift["relative"] is None else f", relative {lift['relative']:+.0%}"
        lines.append(f"- {task} ({lift['metric']}): base {lift['base']:.3f}, teacher (mean of 2 "
                     f"runs) {lift['teacher']:.3f}, student on the laptop "
                     f"{_ci(lift['student'], lift['student_ci'])}; lift "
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


def reliability_table(calibration: dict[str, Any]) -> str:
    rows = []
    for split in ("validation", "test"):
        for b in calibration[split]["bins"]:
            rows.append([split, f"[{b['low']}, {b['high']})", b["entries"], b["problems"],
                         f"{b['mean_probability']:.3f}", f"{b['observed_rate']:.3f}"])
    return _table(["Wells", "P(problem)", "Entries", "Crew problems", "Mean P(problem)",
                   "Observed problem rate"], rows)


def render(result: dict[str, Any]) -> str:
    parts = [f"Scored rows: {result['rows']['scored']}; test-well entries: "
             f"{result['rows']['test_entries']}.", "## Lift over the base model",
             lift_lines(result)]
    for task in ("activity", "problem"):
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
              for task in ("activity", "problem")]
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
    parts += ["## Reproducibility", "```json",
              json.dumps(result["reproducibility"], indent=1), "```"]
    return "\n\n".join(parts)
