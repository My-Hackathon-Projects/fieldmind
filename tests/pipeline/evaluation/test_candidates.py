import pandas as pd
import pytest

from pipeline.data.context import NO_EARLIER
from pipeline.evaluation.candidates import (
    CHECK_LINES,
    DEMO_LINES,
    RunScores,
    demo_inputs,
    parse_runs,
    run_scores,
    select,
)


def scores(recipe: str, run: int, mcc: float, false_alarms: float) -> RunScores:
    return RunScores(recipe=recipe, run=run, mcc=mcc, f1=0.0, precision=0.0, recall=0.0,
                     caught=0, events=0, event_recall=0.0, false_alarm_events=0,
                     false_alarms_per_day=false_alarms)


CONTROL = [scores("real", 1, 0.50, 0.10), scores("real", 2, 0.46, 0.12)]


def test_a_recipe_wins_only_beyond_the_largest_seed_gap() -> None:
    runs = [*CONTROL, scores("500", 1, 0.55, 0.15), scores("500", 2, 0.53, 0.15)]
    chosen = select(runs, "real")
    assert chosen.noise == pytest.approx(0.04)
    assert chosen.qualified == ["500"]
    assert chosen.winner == "500"


def test_a_gain_inside_the_noise_leaves_the_control() -> None:
    runs = [*CONTROL, scores("500", 1, 0.52, 0.11), scores("500", 2, 0.49, 0.11)]
    chosen = select(runs, "real")
    assert chosen.qualified == []
    assert chosen.winner == "real"


def test_a_recipe_that_adds_too_many_false_alarms_does_not_qualify() -> None:
    runs = [*CONTROL, scores("1000", 1, 0.70, 0.30), scores("1000", 2, 0.70, 0.30)]
    assert select(runs, "real").winner == "real"


def test_the_highest_mean_mcc_among_qualified_recipes_wins() -> None:
    runs = [*CONTROL, scores("500", 1, 0.60, 0.1), scores("500", 2, 0.60, 0.1),
            scores("1000", 1, 0.65, 0.2), scores("1000", 2, 0.65, 0.2)]
    chosen = select(runs, "real")
    assert chosen.qualified == ["500", "1000"]
    assert chosen.winner == "1000"


def test_every_recipe_needs_two_runs_and_a_control() -> None:
    with pytest.raises(ValueError, match="needs 2 runs"):
        select([*CONTROL, scores("500", 1, 0.9, 0.1)], "real")
    with pytest.raises(ValueError, match="control"):
        select(CONTROL, "missing")


def test_run_scores_count_entries_events_and_false_alarms_at_one_half() -> None:
    frame = pd.DataFrame({"gold": [True, True, False, False, False],
                          "p_problem": [0.9, 0.2, 0.6, 0.1, 0.0],
                          "doc": ["d1", "d1", "d1", "d2", "d2"]})
    found = run_scores("real", 1, frame)
    assert (found.precision, found.recall) == (0.5, 0.5)
    assert (found.caught, found.events) == (1, 1)
    assert found.false_alarm_events == 1
    assert found.false_alarms_per_day == pytest.approx(0.5)
    assert found.mcc == pytest.approx(1 / 6)


def test_demo_lines_are_sent_without_earlier_entries() -> None:
    inputs = demo_inputs()
    assert set(inputs) == set(DEMO_LINES) | set(CHECK_LINES)
    assert all(f"report:\n{NO_EARLIER}\n" in text for text in inputs.values())


def test_runs_need_a_recipe_and_a_path() -> None:
    assert [r for r, _ in parse_runs(["real=a.jsonl", "500=b.jsonl"])] == ["real", "500"]
    with pytest.raises(ValueError, match="recipe=path"):
        parse_runs(["a.jsonl"])
