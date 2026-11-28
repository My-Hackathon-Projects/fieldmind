from dataclasses import replace

import pandas as pd
import pytest

from pipeline.evaluation.problem_alerts import (
    alert_scores,
    choose_threshold,
    entry_intervals,
    event_intervals,
    events,
    ordered,
)

REPORTS = ["d1", "d1", "d1", "d1", "d2", "d2", "d3"]
GOLD = [True, True, False, False, True, False, False]
FLAGGED = [False, True, False, True, True, True, False]


def test_events_are_runs_of_flags_that_never_cross_a_report() -> None:
    assert events([True, True, False, True], ["a", "a", "a", "a"]) == [(0, 1), (3, 3)]
    assert events([True, True], ["a", "b"]) == [(0, 0), (1, 1)]
    assert events([False, False], ["a", "a"]) == []


def test_alert_scores_count_entries_caught_events_and_false_alarms_per_report_day() -> None:
    scores = alert_scores(GOLD, FLAGGED, REPORTS)
    assert (scores.tp, scores.fp, scores.fn) == (2, 2, 1)
    assert scores.entry_precision == pytest.approx(0.5)
    assert scores.entry_recall == pytest.approx(2 / 3)
    assert scores.entry_f1 == pytest.approx(4 / 7)
    assert (scores.events, scores.caught, scores.event_recall) == (2, 2, 1.0)
    assert scores.false_alarm_events == 1
    assert scores.report_days == 3
    assert scores.false_alarms_per_day == pytest.approx(1 / 3)


def test_a_flagged_run_that_touches_a_crew_event_is_not_a_false_alarm() -> None:
    scores = alert_scores([False, True], [True, True], ["d", "d"])
    assert scores.false_alarm_events == 0


def test_no_flags_give_zero_scores_without_dividing_by_zero() -> None:
    scores = alert_scores([False, False], [False, False], ["d", "d"])
    assert (scores.entry_precision, scores.entry_recall, scores.event_recall) == (0, 0, 0)


def test_the_threshold_with_most_recall_inside_the_false_alarm_budget_wins() -> None:
    base = alert_scores(GOLD, FLAGGED, REPORTS)
    table = [(0.5, replace(base, event_recall=0.5, false_alarms_per_day=0.1)),
             (0.3, replace(base, event_recall=0.8, false_alarms_per_day=0.4)),
             (0.2, replace(base, event_recall=0.8, false_alarms_per_day=0.45)),
             (0.1, replace(base, event_recall=0.9, false_alarms_per_day=0.9))]
    assert choose_threshold(table, max_false_alarms_per_day=0.5) == 0.3
    with pytest.raises(ValueError, match="no threshold"):
        choose_threshold(table, max_false_alarms_per_day=0.05)


def test_intervals_hold_the_point_estimate() -> None:
    entry = entry_intervals(GOLD, FLAGGED)
    low, high = entry["entry_precision"]
    assert 0 <= low <= 0.5 <= high <= 1
    event = event_intervals(GOLD, FLAGGED, REPORTS)
    low, high = event["false_alarms_per_day"]
    assert 0 <= low <= 1 / 3 <= high


def test_entries_are_put_in_report_and_time_order_keeping_their_position() -> None:
    frame = pd.DataFrame({"doc": ["b", "a", "a"],
                          "t_start": ["2001-01-01T01:00", "2001-01-01T02:00",
                                      "2001-01-01T01:00"]})
    assert list(ordered(frame)["position"]) == [2, 1, 0]
