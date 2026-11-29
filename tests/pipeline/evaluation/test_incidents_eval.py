from dataclasses import replace
from typing import Any

import pytest

from pipeline.evaluation.incidents import (
    EQUIPMENT_WORD,
    NOTHING_NEXT,
    PLAIN,
    SAME_PROBLEM_TYPE,
    SCORED_GATE,
    GateRow,
    Measured,
    choose,
    choose_gate,
    chosen_row,
    held_out_judged,
    judged_sample,
    kind,
    mean_over_kinds,
    measured,
    quoted,
    quoted_summary,
    quotes_its_entries,
    relevance,
    same_event,
    same_kind,
    scored,
    scored_gate,
    shares_equipment,
    sweep_rows,
    tuning_queries,
)
from server.incident_summary import NOTHING_FOUND, cite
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
    said = quoted_summary(cited)

    assert quotes_its_entries(said, cited[0])
    assert not quotes_its_entries(said.replace("Worked pipe free", "Freed with a jar"), cited[0])
    assert not quotes_its_entries(f"{said} Then they replaced the jar [9].", cited[0])
    assert quotes_its_entries(quoted_summary([]), None)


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


def test_more_draws_extend_the_sample_and_keep_its_first_entries() -> None:
    first = judged_sample(ENTRIES, 2, seed=1)
    extended = judged_sample(ENTRIES, 2, seed=1, more=3)

    assert set(first) < set(extended)
    assert len(extended) == 5
    assert judged_sample(ENTRIES, 2, seed=1, more=0) == first
    with pytest.raises(ValueError, match="only 6"):
        judged_sample(ENTRIES, 2, more=5)


def test_the_measured_top_incident_carries_its_similarity_and_both_conditions() -> None:
    index = IncidentIndex(ENTRIES, problem_type_bonus=0.0)

    found = measured(index, entry("Q", 1, "Top drive failed again", "equipment failure"))
    other = measured(index, entry("Q", 2, "Pipe stuck at 2100 m", "stuck equipment"))
    nothing = measured(index, entry("Q", 3, "qqq zzz", "stuck equipment"))

    assert found.top_incident == "D"
    assert 0.0 < found.similarity < 1.0
    assert (found.same_problem_type, found.equipment_word) == (True, True)
    assert (other.same_problem_type, other.equipment_word) == (True, False)
    assert nothing == Measured("Q#3", None, 0.0, same_problem_type=False, equipment_word=False)
    assert not nothing.passes(0.0, PLAIN)


def case(n: int, similarity: float, *, same_type: bool = False,
         equipment: bool = False) -> Measured:
    return Measured(f"E#{n}", "R", similarity, same_problem_type=same_type,
                    equipment_word=equipment)


def test_a_case_passes_at_or_above_the_threshold_and_only_with_its_condition() -> None:
    assert case(1, 0.4).passes(0.4, PLAIN)
    assert not case(1, 0.39).passes(0.4, PLAIN)
    assert not case(1, 0.9).passes(0.4, SAME_PROBLEM_TYPE)
    assert case(1, 0.9, same_type=True).passes(0.4, SAME_PROBLEM_TYPE)
    assert case(1, 0.9, equipment=True).passes(0.4, EQUIPMENT_WORD)


def rows(similarities: list[float], relevant: list[bool], **flags: bool) -> list[GateRow]:
    cases = [case(n, s, **flags) for n, s in enumerate(similarities)]
    return sweep_rows(cases, {c.id: r for c, r in zip(cases, relevant, strict=True)})


def test_the_smallest_threshold_reaching_80_percent_precision_is_chosen() -> None:
    swept = rows([0.2, 0.3, 0.5, 0.6, 0.7, 0.8], [False, False, True, True, True, True])

    plain = chosen_row(swept, PLAIN)

    assert plain is not None
    assert (plain.threshold, plain.shown, plain.relevant, plain.sample) == (0.21, 5, 4, 6)
    assert choose_gate(swept) == plain


def test_no_gate_is_chosen_when_no_threshold_reaches_80_percent() -> None:
    swept = rows([0.2, 0.5, 0.6, 0.7], [True, False, True, False], same_type=True)

    assert chosen_row(swept, PLAIN) is None
    assert choose_gate(swept) is None


def test_a_second_condition_is_adopted_only_with_higher_precision_at_no_lower_coverage() -> None:
    plain = GateRow(0.3, PLAIN, 10, 8, 20)
    narrower = GateRow(0.2, EQUIPMENT_WORD, 9, 9, 20)
    wider = GateRow(0.2, SAME_PROBLEM_TYPE, 10, 9, 20)

    assert choose_gate([plain, narrower]) == plain
    assert choose_gate([plain, narrower, wider]) == wider


def test_relevance_needs_every_case_judged_on_the_top_incident_it_has_now() -> None:
    cases = [case(1, 0.5), case(2, 0.5)]
    judged = [{"id": "E#1", "top_incident": "R", "relevant": True},
              {"id": "E#2", "top_incident": "R", "relevant": False}]

    assert relevance(judged, cases) == {"E#1": True, "E#2": False}
    with pytest.raises(ValueError, match="seeded sample"):
        relevance(judged[:1], cases)
    with pytest.raises(ValueError, match="true or false"):
        relevance([judged[0], {**judged[1], "relevant": None}], cases)
    with pytest.raises(ValueError, match="another top incident"):
        relevance([judged[0], {**judged[1], "top_incident": "S"}], cases)


def test_the_held_out_sample_holds_only_entries_past_the_scored_gate() -> None:
    queries = [e for e in ENTRIES if e.problem]
    past = case(0, SCORED_GATE, equipment=True)
    cases = [replace(past, id=queries[0].id), replace(past, id=queries[1].id),
             replace(past, id=queries[2].id, equipment_word=False),
             replace(past, id=queries[3].id, similarity=SCORED_GATE / 2)]

    assert [scored_gate(c) for c in cases] == [True, True, False, False]
    assert held_out_judged(queries, cases) == queries[:2]


def told_entry(row: int, text: str, report: str = "T") -> Entry:
    return replace(entry(report, row, text), wellbore="NO 15/9-19 A", date="1997-07-26")


STUCK = Incident("T", (told_entry(2, "Pipe stuck at 3558.5 m. "), told_entry(3, "Jarred.")),
                 (told_entry(4, "Worked string free with 50 MT overpull"),))
UNRESOLVED = Incident("U", (told_entry(5, "Top drive failed.", "U"),), ())


def test_the_quoted_summary_tells_the_first_entry_and_the_first_entry_logged_after_it() -> None:
    assert quoted_summary(cite([STUCK, UNRESOLVED])) == (
        "On 26 July 1997 on NO 15/9-19 A: Pipe stuck at 3558.5 m [1]. "
        "Next, the report logged: Worked string free with 50 MT overpull [3].")
    assert quoted_summary(cite([UNRESOLVED])) == (
        f"On 26 July 1997 on NO 15/9-19 A: Top drive failed [1]. {NOTHING_NEXT}")
    assert quoted_summary([]) == NOTHING_FOUND
    assert quoted(cite([STUCK])[0].happened[0]) == "Pipe stuck at 3558.5 m [1]."


@pytest.mark.parametrize(("text", "shared"), [
    ("Top drive failed", True), ("TDS failed", True), ("Pipe stuck at 2000 m", False)])
def test_equipment_words_fold_the_crews_shorthand(text: str, *, shared: bool) -> None:
    top_drive = Incident("D", (ENTRIES[6],), ())

    assert shares_equipment(text, top_drive) is shared
