import pytest

from pipeline.evaluation.ablation import VARIANTS, ablation_rows
from pipeline.evaluation.contestants import CONTESTANTS, contestant_rows, cost_per_thousand
from pipeline.evaluation.scored_rows import ScoredSet

ACTIVITY = ScoredSet("activity", ["a", "b"], ["a", "b", "a", "b"],
                     {"laptop": ["a", "b", "a", "a"], "gpt": ["b", "b", "a", "b"],
                      "realall_q06": ["a", "b", "a", "b"]})
PROBLEM = ScoredSet("problem", ["problem", "ok"], ["problem", "ok", "ok", "ok"],
                    {"laptop": ["problem", "ok", "ok", "ok"], "keyword": ["ok"] * 4,
                     "gpt": ["problem"] * 4, "platform": ["problem", "ok", "problem", "ok"]})
LOCAL = {"activity-q8_0": {"median_ms": 39.0, "p95_ms": 60.0, "file_mib": 610.0},
         "problem-q8_0": {"median_ms": 24.0, "p95_ms": 39.0, "file_mib": 610.0}}
SCORED = {"activity": ACTIVITY, "problem": PROBLEM}


def by_key(rows: list[dict[str, object]]) -> dict[object, dict[str, object]]:
    return {row["key"]: row for row in rows}


def test_contestants_get_scores_speed_cost_and_offline_flags() -> None:
    rows = by_key(contestant_rows(SCORED, SCORED, LOCAL))
    assert set(rows) == {c.key for c in CONTESTANTS}
    laptop = rows["laptop"]
    assert laptop["offline"] is True
    assert laptop["activity"] == {"accuracy": 0.75, "macro_f1": pytest.approx((0.8 + 2 / 3) / 2)}
    assert laptop["laptop"] == {"activity": LOCAL["activity-q8_0"],
                                "problem": LOCAL["problem-q8_0"]}
    assert laptop["cost_per_1000_entries"] is None
    assert rows["keyword"]["activity"] is None
    assert rows["keyword"]["problem"] is not None
    assert rows["gpt"]["offline"] is False
    assert rows["gpt"]["laptop"] is None
    assert rows["claude"]["problem"] is None


def test_cost_per_thousand_divides_the_recorded_spend_by_the_rows_scored() -> None:
    teacher = next(c for c in CONTESTANTS if c.spend == "teacher")
    assert cost_per_thousand(teacher, 400) == pytest.approx(6.56 / (4 * 400) * 1000)


def test_ablation_rows_cover_size_data_and_quantisation_with_what_exists() -> None:
    rows = ablation_rows(SCORED, LOCAL)
    assert len(rows) == len(VARIANTS)
    assert {row["group"] for row in rows} == {"size", "data", "quantisation"}
    first = rows[0]
    assert first["activity"]["student"] == "Qwen3-0.6B"
    assert first["activity"]["laptop"] == LOCAL["activity-q8_0"]
    assert first["problem"]["method"] == "platform"
    assert first["problem"]["f1"] == pytest.approx(2 / 3)
    assert rows[2]["activity"] is None
