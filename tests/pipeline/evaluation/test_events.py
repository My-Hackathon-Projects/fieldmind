import pandas as pd

from pipeline.evaluation.events import caught_events, event_detail, event_report

REPORTS = ["d1", "d1", "d1", "d1", "d2", "d2", "d2", "d3"]
GOLD = [True, True, False, True, True, True, True, False]
FLAGGED = [False, True, False, False, True, False, False, True]


def test_each_crew_event_is_caught_when_any_of_its_entries_is_flagged() -> None:
    assert caught_events(GOLD, FLAGGED, REPORTS) == [True, False, True]


def test_event_detail_counts_first_entry_catches_and_catches_by_event_length() -> None:
    detail = event_detail(GOLD, FLAGGED, REPORTS)
    assert detail.caught_on_first_entry == 1
    assert detail.by_length == {"1": (1, 0), "2-3": (2, 2), "4+": (0, 0)}


def frame() -> pd.DataFrame:
    return pd.DataFrame({
        "position": range(len(GOLD)), "doc": REPORTS, "gold": GOLD,
        "p_problem": [0.1, 0.3, 0.0, 0.2, 0.9, 0.1, 0.0, 0.6],
        "label": ["ok", "ok", "ok", "ok", "problem", "ok", "ok", "problem"],
        "safety": [False, False, False, True, False, False, False, False]})


def test_event_report_scores_the_shipped_detector_its_parts_and_the_baselines() -> None:
    keyword = ["problem" if g else "ok" for g in GOLD]
    report = event_report(frame(), threshold=0.25, baselines={"keyword rules": keyword},
                          scored_positions=[0, 1, 4, 7])
    detectors = report["detectors"]
    assert set(detectors) == {"model at 0.5", "model at 0.25", "safety terms alone",
                              "shipped: model at 0.25 or a safety term", "keyword rules"}
    shipped = detectors["shipped: model at 0.25 or a safety term"]
    assert (shipped["caught"], shipped["events"]) == (3, 3)
    assert detectors["keyword rules"]["event_recall"] == 1.0
    assert report["event_mcnemar_shipped_vs_model_at_0.5"]["a_only"] == 2
    assert report["label_agrees_with_probability"] == len(GOLD)
    assert report["safety_adds"] == {"entries_flagged_by_terms_only": 1, "crew_problems": 1}
    assert report["rows_400"]["model at 0.5"]["tp"] == 1
