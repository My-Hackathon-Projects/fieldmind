"""Every contestant on the same scored rows: scores, laptop speed and size, cost per 1,000 entries
and whether it runs offline."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pipeline.evaluation.scored_rows import SUMMARY_METRICS, ScoredSet

ENTRIES_PER_COST_UNIT = 1000


@dataclass(frozen=True)
class Spend:
    """What a group of distil labs evaluation runs cost, as recorded; per model it was not."""

    dollars: float
    runs: int
    source: str


# Spend recorded from the platform at 16:40 on 28 November 2026 (docs/DATASET_AND_MODELS.md, Cost).
SPEND = {
    "teacher": Spend(6.56, 4, "teacher round 2: 4 GLM-5.3 runs of 400 rows (both tasks, two runs "
                     "each), $6.56; round 1 cost the same"),
    "frontier": Spend(19.48, 6, "v2 comparisons: GPT-6.1 Terra, Kimi K3.1 Pro and Claude Sonnet "
                      "5.5 on both tasks, 6 runs of 400 rows, $19.48; split per model not "
                      "recorded"),
}
NO_MARGINAL_COST = "zero marginal cost: runs on hardware the crew already has"


@dataclass(frozen=True)
class Contestant:
    key: str
    name: str
    offline: bool
    local_run: str | None = None  # variant of our laptop run that gives speed and file size
    spend: str | None = None  # key of SPEND; None for local methods


CONTESTANTS = (
    Contestant("keyword", "Keyword rules (problem only)", offline=True),
    Contestant("majority", "Majority class", offline=True),
    Contestant("tfidf", "TF-IDF + logistic regression", offline=True),
    Contestant("base", "Qwen3-0.6B, before training", offline=True, local_run="base"),
    Contestant("rerun_gemma1b", "Gemma 3 1B, no training (Q8_0)", offline=True,
               local_run="gemma1b"),
    Contestant("rerun_gemma4b", "Gemma 3 4B, no training (Q4_K_M)", offline=True,
               local_run="gemma4b"),
    Contestant("glm_v2_r1", "GLM-5.3, the teacher, run 1", offline=False, spend="teacher"),
    Contestant("glm_v2_r2", "GLM-5.3, the teacher, run 2", offline=False, spend="teacher"),
    Contestant("gpt", "GPT-6.1 Terra", offline=False, spend="frontier"),
    Contestant("kimi", "Kimi K3.1 Pro", offline=False, spend="frontier"),
    Contestant("claude", "Claude Sonnet 5.5", offline=False, spend="frontier"),
    Contestant("platform", "FieldMind student on the distil labs platform", offline=False),
    Contestant("laptop", "FieldMind, Qwen3-0.6B Q8_0 on the laptop", offline=True,
               local_run="q8_0"),
)


def cost_per_thousand(contestant: Contestant, rows: int) -> float | None:
    if contestant.spend is None:
        return None
    spend = SPEND[contestant.spend]
    return spend.dollars / (spend.runs * rows) * ENTRIES_PER_COST_UNIT


def _scores(scored: ScoredSet, key: str) -> dict[str, float] | None:
    if key not in scored.predictions:
        return None
    metrics = scored.metrics(key)
    return {name: metrics[name] for name in SUMMARY_METRICS[scored.task]}


def contestant_rows(scored: Mapping[str, ScoredSet], full: Mapping[str, ScoredSet],
                    local: Mapping[str, Mapping[str, float]]) -> list[dict[str, Any]]:
    """local maps a run name such as 'activity-q8_0' to its median_ms, p95_ms and file_mib."""
    rows = len(scored["activity"].gold)
    result = []
    for c in CONTESTANTS:
        runs = {task: local.get(f"{task}-{c.local_run}") for task in scored} if c.local_run else {}
        cost = cost_per_thousand(c, rows)
        result.append({
            "key": c.key, "name": c.name, "offline": c.offline,
            "activity": _scores(scored["activity"], c.key),
            "problem": _scores(scored["problem"], c.key),
            "test_wells": {"activity": _scores(full["activity"], c.key),
                           "problem": _scores(full["problem"], c.key)},
            "laptop": {task: dict(run) for task, run in runs.items() if run is not None} or None,
            "cost_per_1000_entries": cost,
            "cost_source": SPEND[c.spend].source if c.spend else (
                NO_MARGINAL_COST if c.offline else "not used for inference; not measured"),
        })
    return result
