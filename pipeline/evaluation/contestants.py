"""Every contestant on the same scored rows: scores, laptop speed and size, cost per 1,000 entries
and whether it runs offline."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pipeline.evaluation.scored_rows import ScoredSet

ENTRIES_PER_COST_UNIT = 1000


@dataclass(frozen=True)
class Spend:
    """What a group of distil labs evaluation runs cost, as recorded; per model it was not."""

    dollars: float
    runs: int
    source: str


# docs/training-log.md, Spend (recorded from the platform at 16:40 on 28 November 2026).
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
    local_run: str | None  # variant of our laptop run that gives speed and file size
    spend: str | None  # key of SPEND; None for local methods


CONTESTANTS = (
    Contestant("keyword", "Keyword rules (problem only)", True, None, None),
    Contestant("majority", "Majority class", True, None, None),
    Contestant("tfidf", "TF-IDF + logistic regression", True, None, None),
    Contestant("base", "Qwen3-0.6B, before training", True, "base", None),
    Contestant("rerun_gemma1b", "Gemma 3 1B, no training (Q8_0)", True, "gemma1b", None),
    Contestant("rerun_gemma4b", "Gemma 3 4B, no training (Q4_K_M)", True, "gemma4b", None),
    Contestant("glm_v2_r1", "GLM-5.3, the teacher, run 1", False, None, "teacher"),
    Contestant("glm_v2_r2", "GLM-5.3, the teacher, run 2", False, None, "teacher"),
    Contestant("gpt", "GPT-6.1 Terra", False, None, "frontier"),
    Contestant("kimi", "Kimi K3.1 Pro", False, None, "frontier"),
    Contestant("claude", "Claude Sonnet 5.5", False, None, "frontier"),
    Contestant("platform", "FieldMind student on the distil labs platform", False, None, None),
    Contestant("laptop", "FieldMind, Qwen3-0.6B Q8_0 on the laptop", True, "q8_0", None),
)


def cost_per_thousand(contestant: Contestant, rows: int) -> float | None:
    if contestant.spend is None:
        return None
    spend = SPEND[contestant.spend]
    return spend.dollars / (spend.runs * rows) * ENTRIES_PER_COST_UNIT


def _scores(scored: ScoredSet, key: str, names: tuple[str, ...]) -> dict[str, float] | None:
    if key not in scored.predictions:
        return None
    metrics = scored.metrics(key)
    return {name: metrics[name] for name in names}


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
            "activity": _scores(scored["activity"], c.key, ("accuracy", "macro_f1")),
            "problem": _scores(scored["problem"], c.key, ("f1", "precision", "recall", "mcc")),
            "test_wells": {"activity": _scores(full["activity"], c.key, ("accuracy", "macro_f1")),
                           "problem": _scores(full["problem"], c.key,
                                              ("f1", "precision", "recall", "mcc"))},
            "laptop": {task: dict(run) for task, run in runs.items() if run is not None} or None,
            "cost_per_1000_entries": cost,
            "cost_source": SPEND[c.spend].source if c.spend else (
                NO_MARGINAL_COST if c.offline else "not used for inference; not measured"),
        })
    return result
