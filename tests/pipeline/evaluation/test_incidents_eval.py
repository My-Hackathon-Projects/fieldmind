from dataclasses import replace
from typing import Any

import pytest

from pipeline.evaluation.incidents import (
    choose,
    judged_sample,
    kind,
    mean_over_kinds,
    quotes_its_entries,
    same_event,
    same_kind,
    scored,
    tuning_queries,
)
from server.incident_summary import cite, summary
from server.incidents import Incident, IncidentIndex
from server.store import Entry


def entry(report: str, row: int, text: str, problem_type: str = "") -> Entry:
    return Entry(id=f"{report}#{row}", wellbore=f"NO {report}", date="2001-01-02", hours=1.0,
                 text=text, activity="drilling_trip", problem=bool(problem_type) or "!" in text,
                 problem_type=problem_type)


ENTRIES = [
    entry("A", 1, "Pipe stuck at 2000 m", "stuck equipment"),
    entry("A", 2, "Worked pipe free"),
    entry("B", 1, "Losses 20 m3/h", "circulation loss"),
    entry("B", 2, "Pumped LCM pill"),
    entry("C", 1, "Mud lost to the formation", "mud loss"),
    entry("C", 2, "Unflagged trouble!"),
    entry("D", 1, "Top drive failed", "equipment failure"),
    entry("E", 1, "Pipe stuck again at 2100 m", "stuck equipment"),
]


def test_the_judged_sample_is_seeded_sorted_and_crew_flagged_only() -> None:
    first, second = judged_sample(ENTRIES, 3, seed=1), judged_sample(ENTRIES, 3, seed=1)

    assert first == second
    assert [e.id for e in first] == sorted(e.id for e in first)
    assert all(e.problem for e in first)
    with pytest.raises(ValueError, match="only 6"):
        judged_sample(ENTRIES, 7)


def test_the_sample_never_holds_an_entry_the_crew_did_not_flag() -> None:
    ok = replace(ENTRIES[0], problem=False)

    assert judged_sample([ok, *ENTRIES[1:]], 5, seed=1) == [e for e in ENTRIES[1:] if e.problem]


def test_tuning_leaves_out_the_judged_reports_and_entries_without_a_crew_type() -> None:
    assert [e.id for e in tuning_queries(ENTRIES, [ENTRIES[0]])] == ["B#1", "C#1", "D#1", "E#1"]


def test_circulation_and_mud_loss_are_one_kind_of_trouble() -> None:
    assert kind("mud loss") == kind("circulation loss")
    assert kind("stuck equipment") != kind("circulation loss")


def test_a_query_counts_when_its_top_incident_has_its_kind_of_trouble() -> None:
    index = IncidentIndex(ENTRIES, problem_type_bonus=0.0)

    scores = same_kind(index, [ENTRIES[0], ENTRIES[4], ENTRIES[6]])

    assert {score.kind: (score.queries, score.same_kind) for score in scores} == {
        "stuck equipment": (1, 1), "circulation loss": (1, 0), "equipment failure": (1, 0)}
    assert mean_over_kinds(scores) == pytest.approx(1 / 3)


@pytest.mark.parametrize(("wellbore", "day", "near"), [
    ("NO A", "2001-01-05", True), ("NO A", "2000-12-30", True), ("NO A", "2001-01-06", False),
    ("NO B", "2001-01-02", False)])
def test_the_same_wellbore_within_three_days_is_the_same_event(wellbore: str, day: str, *,
                                                                near: bool) -> None:
    incident = Incident("X", (replace(ENTRIES[0], wellbore=wellbore, date=day),), ())

    assert same_event(ENTRIES[0])(incident) is near


def test_scoring_leaves_out_the_same_ongoing_event() -> None:
    nearby = replace(ENTRIES[7], wellbore="NO A", date="2001-01-03")
    index = IncidentIndex([*ENTRIES[:7], nearby], problem_type_bonus=0.0)

    scores = same_kind(index, [ENTRIES[0]])

    assert [(s.queries, s.same_kind) for s in scores] == [(1, 0)]


def test_the_best_mean_at_three_decimals_wins_and_a_tie_goes_to_the_smaller_bonus() -> None:
    assert choose([(0.5, 0.5004), (0.1, 0.5001)]) == 0.1
    assert choose([(0.1, 0.5), (1.0, 0.6)]) == 1.0


def test_a_built_summary_quotes_its_entries_and_an_altered_one_does_not() -> None:
    cited = cite([Incident("A", (ENTRIES[0],), (ENTRIES[1],))])
    said = summary(cited)

    assert quotes_its_entries(said, cited[0])
    assert not quotes_its_entries(said.replace("Worked pipe free", "Freed with a jar"), cited[0])
    assert not quotes_its_entries(f"{said} Then they replaced the jar [9].", cited[0])
    assert quotes_its_entries(summary([]), None)


def verdicts(ids: list[str]) -> dict[str, Any]:
    return {"seed": 1, "entries": [
        {"id": entry_id, "relevant": n % 2 == 0, "supported": True}
        for n, entry_id in enumerate(ids)]}


def test_scored_gives_the_two_shares_and_checks_the_file_holds_the_sample() -> None:
    ids = ["A#1", "B#1", "C#1", "D#1"]

    assert scored(verdicts(ids), ids) == {"judged": 4, "relevant_top_incident": 0.5,
                                         "supported_summary": 1.0}
    with pytest.raises(ValueError, match="seeded sample"):
        scored(verdicts(ids[:3]), ids)
    unjudged = verdicts(ids)
    unjudged["entries"][0] = {**unjudged["entries"][0], "relevant": "maybe"}
    with pytest.raises(ValueError, match="true or false"):
        scored(unjudged, ids)
