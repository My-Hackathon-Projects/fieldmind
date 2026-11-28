"""What each training choice bought: student size, training data and quantisation, on the same
scored rows. A variant names, per task, the method key that holds its predictions."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pipeline.evaluation.laptop_runs import QUANTISED
from pipeline.evaluation.scored_rows import ScoredSet

ACTIVITY_METRICS = ("accuracy", "macro_f1")
PROBLEM_METRICS = ("f1", "precision", "recall", "mcc")


@dataclass(frozen=True)
class Variant:
    group: str
    name: str
    methods: Mapping[str, str]  # task: method key
    students: Mapping[str, str]  # task: student model
    local_run: Mapping[str, str] = field(default_factory=dict)  # task: our laptop run name


Q06, Q08, Q17, Q2 = "Qwen3-0.6B", "Qwen3.5-0.8B", "Qwen3-1.7B", "Qwen3.5-2B"
BOTH_Q06 = {"activity": Q06, "problem": Q06}
BOTH_Q08 = {"activity": Q08, "problem": Q08}

VARIANTS = (
    Variant("size", "every real row", {"activity": "realall_q06", "problem": "platform"},
            BOTH_Q06, {"activity": "activity-q8_0", "problem": "problem-q8_0"}),
    Variant("size", "every real row", {"activity": "realall_q08", "problem": "realall_q08"},
            BOTH_Q08, {"problem": "problem-it1q08-q8_0"}),
    Variant("size", "every real row", {"activity": "all_q17", "problem": "all_q17"},
            {"activity": Q17, "problem": Q17}),
    Variant("size", "every real row", {"activity": "all_q2", "problem": "all_q2"},
            {"activity": Q2, "problem": Q2}),
    Variant("data", "synthetic only (seeds plus 1,500 generated)",
            {"activity": "syn_q08", "problem": "syn_q08"}, BOTH_Q08),
    Variant("data", "real rows capped per label", {"activity": "real_q08", "problem": "real_q08"},
            BOTH_Q08),
    Variant("data", "real rows capped per label", {"activity": "real_q06", "problem": "real_q06"},
            BOTH_Q06),
    Variant("data", "capped real rows plus 1,500 synthetic",
            {"activity": "realsyn_q08", "problem": "realsyn_q08"}, BOTH_Q08),
    Variant("data", "every real row", {"activity": "realall_q06", "problem": "platform"},
            BOTH_Q06),
    Variant("data", "every real row", {"activity": "realall_q08", "problem": "realall_q08"},
            BOTH_Q08),
    Variant("data", "every real row plus 500 synthetic (shipped activity data)",
            {"activity": "platform", "problem": "mix_real_all_syn_500"},
            {"activity": Q06, "problem": Q08}),
    *(Variant("quantisation", f"shipped model, {kind.upper()} on the laptop",
              {"activity": f"rerun_{kind}", "problem": f"rerun_{kind}"}, BOTH_Q06,
              {"activity": f"activity-{kind}", "problem": f"problem-{kind}"})
      for kind in QUANTISED),
)


def _task(scored: ScoredSet, variant: Variant, task: str,
          local: Mapping[str, Mapping[str, float]]) -> dict[str, Any] | None:
    key = variant.methods.get(task)
    if key is None or key not in scored.predictions:
        return None
    metrics = scored.metrics(key)
    names = ACTIVITY_METRICS if task == "activity" else PROBLEM_METRICS
    run = local.get(variant.local_run.get(task, ""))
    return {"student": variant.students[task], "method": key,
            **{name: metrics[name] for name in names},
            "laptop": dict(run) if run is not None else None}


def ablation_rows(scored: Mapping[str, ScoredSet],
                  local: Mapping[str, Mapping[str, float]]) -> list[dict[str, Any]]:
    """local maps a run name such as 'problem-q8_0' to its median_ms, p95_ms and file_mib."""
    return [{"group": v.group, "variant": v.name,
             **{task: _task(scored[task], v, task, local) for task in scored}}
            for v in VARIANTS]
