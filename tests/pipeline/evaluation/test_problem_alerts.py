import asyncio
import json
import math
from dataclasses import replace
from pathlib import Path

import httpx
import pandas as pd
import pytest

from pipeline.config import PrepareConfig
from pipeline.digest import sha256_file
from pipeline.evaluation.local_eval import Endpoint
from pipeline.evaluation.problem_alerts import (
    VALIDATION_SLOTS,
    ModelRecord,
    alert_scores,
    choose_threshold,
    entry_intervals,
    event_intervals,
    events,
    model_record_path,
    ordered,
    probabilities,
    read_model_record,
    scored_400,
    scored_frame,
    validation_entries,
    write_model_record,
)
from server.safety import load_terms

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


def test_validation_entries_are_the_validation_slots_of_the_training_wells() -> None:
    slot = VALIDATION_SLOTS[0]
    entries = pd.DataFrame({"split": ["train", "train", "test", "train"],
                            "wellbore": [slot, f"{slot} A", slot, "NO 15/9-F-1"]})
    assert list(validation_entries(entries).index) == [0, 1]


def test_the_scored_400_are_the_rows_the_distil_test_file_was_sampled_from() -> None:
    config = PrepareConfig()
    test = pd.DataFrame({"input": [f"entry {i}" for i in range(config.distil_test_rows * 2)]})
    positions = scored_400(test)
    expected = test.sample(config.distil_test_rows, random_state=config.seed)
    assert positions == list(expected.index)


def test_scored_frame_adds_probabilities_gold_and_safety_terms_in_report_order(
        tmp_path: Path) -> None:
    rows = pd.DataFrame({"doc": ["b", "a"], "t_start": ["2001-01-01T01:00", "2001-01-01T01:00"],
                         "comment": ["Drilled ahead", "Stuck pipe, worked free"],
                         "problem": ["ok", "problem"]})
    predictions = tmp_path / "p.jsonl"
    predictions.write_text("".join(json.dumps({"position": i, "p_problem": p, "label": label})
                                   + "\n" for i, (p, label) in enumerate([(0.1, "ok"),
                                                                          (0.8, "problem")])))
    frame = scored_frame(rows, predictions, load_terms())
    assert list(frame["position"]) == [1, 0]
    assert list(frame["p_problem"]) == [0.8, 0.1]
    assert list(frame["gold"]) == [True, False]
    assert list(frame["safety"]) == [True, False]


def test_a_predictions_file_of_another_length_is_refused(tmp_path: Path) -> None:
    predictions = tmp_path / "p.jsonl"
    predictions.write_text(json.dumps({"position": 0, "p_problem": 0.1, "label": "ok"}) + "\n")
    with pytest.raises(ValueError, match="has 1 rows, expected 2"):
        scored_frame(pd.DataFrame({"comment": ["a", "b"]}), predictions, load_terms())


def test_probabilities_read_the_first_token_alternatives_of_every_entry() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        problem = 0.9 if b"stuck" in request.content else 0.2
        top = [{"token": "problem", "logprob": math.log(problem)},
               {"token": "ok", "logprob": math.log(1 - problem)}]
        label = "problem" if problem > 0.5 else "ok"
        return httpx.Response(200, json={"choices": [{
            "message": {"content": label}, "logprobs": {"content": [{"top_logprobs": top}]}}]})

    endpoint = Endpoint("http://test", "k", httpx.MockTransport(handler))
    found = asyncio.run(probabilities(["stuck pipe", "RIH"], endpoint, "sys"))
    assert [label for _, label in found] == ["problem", "ok"]
    assert [p for p, _ in found] == pytest.approx([0.9, 0.2])


def test_the_model_record_names_the_model_and_the_predictions_it_vouches_for(
        tmp_path: Path) -> None:
    model, predictions = tmp_path / "fm-problem.gguf", tmp_path / "test-probabilities.jsonl"
    model.write_bytes(b"GGUF problem model")
    predictions.write_text(json.dumps({"position": 0, "p_problem": 0.1, "label": "ok"}) + "\n")
    write_model_record(predictions, model)

    assert model_record_path(predictions) == tmp_path / "test-probabilities.model.json"
    assert read_model_record(predictions) == ModelRecord(
        model.name, sha256_file(model), sha256_file(predictions))
