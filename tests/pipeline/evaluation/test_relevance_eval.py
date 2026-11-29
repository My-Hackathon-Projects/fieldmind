import json
from pathlib import Path
from typing import Any

import pytest

from pipeline.data.distil_export import message_row
from pipeline.data.relevance import NOT_RELEVANT, RELEVANT
from pipeline.evaluation.relevance import (
    MIN_PRECISION,
    MIN_SHOWN,
    Gate,
    Pair,
    Ranked,
    agreement_record,
    candidates,
    choose_student,
    cohen_kappa,
    complete_queries,
    earlier_texts,
    gate_rows,
    held_out_judged,
    judged_pairs,
    read_probabilities,
    reranked,
    spot_pairs,
    student_gate,
    teacher_labels,
    train_candidates,
)
from server.incidents import IncidentIndex
from server.store import Entry

VALIDATION_WELL = "NO 15/9-F-5"
TRAIN_WELL = "NO 15/9-F-12"


def entry(entry_id: str, text: str, problem_type: str = "", *, wellbore: str = TRAIN_WELL,
          day: str = "2001-01-02") -> Entry:
    return Entry(id=entry_id, wellbore=wellbore, date=day, hours=1.0, text=text,
                 activity="drilling_trip", problem=bool(problem_type), problem_type=problem_type)


ENTRIES = [
    entry("A#1", "Drilled to 2000 m"),
    entry("A#2", "Circulated bottoms up"),
    entry("A#3", "Pipe stuck at 2000 m", "stuck equipment"),
    entry("B#1", "Pipe stuck at 1500 m", "stuck equipment", day="2005-01-01"),
    entry("B#2", "Jarred pipe free"),
    entry("C#1", "Pipe stuck at 1800 m", "stuck equipment", wellbore=VALIDATION_WELL,
          day="2006-01-01"),
]


def test_earlier_texts_are_the_entries_before_in_the_same_report_oldest_first() -> None:
    earlier = earlier_texts(ENTRIES)

    assert earlier["A#3"] == ["Drilled to 2000 m", "Circulated bottoms up"]
    assert earlier["A#1"] == []
    assert earlier["B#2"] == ["Pipe stuck at 1500 m"]


def test_candidates_are_ranked_pairs_and_a_train_entry_never_sees_a_validation_well() -> None:
    index = IncidentIndex(ENTRIES)
    query = ENTRIES[2]

    found = candidates(index, query, ["Drilled to 2000 m"])
    trained = train_candidates(index, query, [])

    assert [p.rank for p in found] == [1, 2]
    assert sorted(p.report for p in found) == ["B", "C"]
    assert all(p.query == "A#3" for p in found)
    assert found[0].incident.endswith("#1")
    assert "Drilled to 2000 m" in found[0].text
    assert [p.report for p in trained] == ["B"]


def test_a_judged_pair_must_still_be_the_top_incident() -> None:
    index = IncidentIndex(ENTRIES)
    earlier = earlier_texts(ENTRIES)
    top = candidates(index, ENTRIES[2], earlier["A#3"])[0].report
    verdicts: dict[str, Any] = {"entries": [{"id": "A#3", "top_incident": top, "relevant": True}],
                "gate": {"entries": [{"id": "B#1", "top_incident": None, "relevant": False}]}}

    judged = judged_pairs(index, ENTRIES, earlier, verdicts)

    assert [(p.query, relevant, well) for p, relevant, well in judged] == [
        ("A#3", True, TRAIN_WELL)]
    verdicts["entries"][0]["top_incident"] = "Z"
    with pytest.raises(ValueError, match="judged on Z"):
        judged_pairs(index, ENTRIES, earlier, verdicts)


def pairs(n: int) -> list[Pair]:
    return [Pair(f"Q#{i}", 1, f"I#{i}", "I", f"text {i}") for i in range(n)]


def test_teacher_labels_join_on_the_text_and_a_dropped_pair_has_none(tmp_path: Path) -> None:
    labelled = tmp_path / "test.jsonl"
    labelled.write_text("".join(json.dumps(message_row(f"text {i}", answer)) + "\n"
                                for i, answer in ((0, RELEVANT), (2, NOT_RELEVANT))))

    assert teacher_labels(pairs(3), labelled) == {("Q#0", "I#0"): True, ("Q#2", "I#2"): False}


def test_the_spot_sample_is_seeded_and_only_holds_labelled_pairs() -> None:
    all_pairs = pairs(80)
    labels = {(p.query, p.incident): True for p in all_pairs[:70]}

    first, second = spot_pairs(all_pairs, labels), spot_pairs(all_pairs, labels)

    assert first == second
    assert len(first) == 50
    assert all((p.query, p.incident) in labels for p in first)


def test_kappa_is_one_for_full_agreement_and_zero_at_chance() -> None:
    assert cohen_kappa([True, False, True, False], [True, False, True, False]) == 1.0
    assert cohen_kappa([True, True, False, False], [True, False, True, False]) == 0.0


def test_agreement_counts_both_sides_and_needs_every_verdict() -> None:
    spot = pairs(3)
    labels = {("Q#0", "I#0"): True, ("Q#1", "I#1"): True, ("Q#2", "I#2"): False}
    verdicts = [{"n": 1, "relevant": True, "reason": "same"},
                {"n": 2, "relevant": False, "reason": "other"},
                {"n": 3, "relevant": False, "reason": "other"}]

    record = agreement_record(spot, labels, verdicts)

    assert (record["agree"], record["judge_relevant"], record["teacher_relevant"],
            record["both_relevant"]) == (2, 1, 2, 1)
    assert record["teacher_relevant_judged_relevant"] == 0.5
    assert record["entries"][1] == {"n": 2, "query": "Q#1", "incident": "I#1",
                                    "relevant": False, "teacher": True, "reason": "other"}
    with pytest.raises(ValueError, match="one verdict"):
        agreement_record(spot, labels, verdicts[:2])


def ranked_pairs() -> list[Pair]:
    return [Pair("Q#1", 1, "I#1", "R1", "a"), Pair("Q#1", 2, "I#2", "R2", "b"),
            Pair("Q#2", 1, "I#3", "R3", "c"), Pair("Q#2", 2, "I#4", "R4", "d")]


def test_reranking_takes_the_most_relevant_incident_and_ties_keep_the_index_order() -> None:
    p = {("Q#1", "I#1"): 0.2, ("Q#1", "I#2"): 0.9, ("Q#2", "I#3"): 0.5, ("Q#2", "I#4"): 0.5}

    ranked = reranked(ranked_pairs(), p, ["Q#1", "Q#2", "Q#3"])

    assert [(r.query, r.top.incident if r.top else None, r.p_relevant) for r in ranked] == [
        ("Q#1", "I#2", 0.9), ("Q#2", "I#3", 0.5), ("Q#3", None, 0.0)]


def ranked_cases(ps: list[float]) -> tuple[list[Ranked], dict[tuple[str, str], bool]]:
    ranked = [Ranked(f"Q#{i}", Pair(f"Q#{i}", 1, f"I#{i}", "R", "t"), p) for i, p in enumerate(ps)]
    return ranked, {(f"Q#{i}", f"I#{i}"): i % 2 == 0 for i in range(len(ps))}


def test_gate_rows_count_shown_and_relevant_tops_at_each_threshold() -> None:
    ranked, labels = ranked_cases([0.95, 0.5, 0.6])

    rows = {round(r.threshold, 2): r for r in gate_rows(ranked, labels)}

    assert (rows[0.5].shown, rows[0.5].relevant, rows[0.5].queries) == (3, 2, 3)
    assert (rows[0.6].shown, rows[0.6].relevant) == (2, 2)
    assert rows[0.99].shown == 0


def gate(threshold: float, shown_: int, relevant: int, queries: int = 100) -> Gate:
    return Gate(threshold, shown_, relevant, queries)


def test_a_student_gate_is_the_smallest_threshold_clearing_precision_with_enough_shown() -> None:
    rows = [gate(0.1, 60, 30), gate(0.2, 40, 28), gate(0.3, MIN_SHOWN - 1, MIN_SHOWN - 1)]

    assert student_gate(rows) == rows[1]
    assert student_gate([rows[0], rows[2]]) is None
    assert MIN_PRECISION == 0.70


def test_the_gate_showing_more_wins_and_a_tie_goes_to_the_smaller_student() -> None:
    small = [gate(0.5, 30, 21)]
    large = [gate(0.4, 40, 28)]

    assert choose_student([("small", small), ("large", large)]).student == "large"
    assert choose_student([("small", small), ("large", small)]).student == "small"
    assert choose_student([("small", [gate(0.1, 50, 10)]), ("large", large)]).cleared


def test_without_a_gate_the_most_precise_row_is_taken_but_not_cleared() -> None:
    choice = choose_student([("small", [gate(0.1, 50, 30), gate(0.5, 25, 16)]),
                             ("large", [gate(0.6, 5, 5)])])

    assert (choice.student, choice.gate.threshold, choice.cleared) == ("small", 0.5, False)
    with pytest.raises(ValueError, match="no student"):
        choose_student([("small", [gate(0.6, 5, 5)])])


def test_a_query_with_an_unlabelled_candidate_is_left_out() -> None:
    labels = {("Q#1", "I#1"): True, ("Q#1", "I#2"): False, ("Q#2", "I#3"): True}

    assert complete_queries(ranked_pairs(), ["Q#1", "Q#2", "Q#3"], labels) == ["Q#1", "Q#3"]


def test_probabilities_must_be_the_pairs_in_their_order(tmp_path: Path) -> None:
    path = tmp_path / "p.jsonl"
    rows = [{"query": p.query, "incident": p.incident, "p_relevant": 0.5} for p in ranked_pairs()]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))

    assert read_probabilities(path, ranked_pairs())[("Q#2", "I#4")] == 0.5
    path.write_text("".join(json.dumps(r) + "\n" for r in reversed(rows)))
    with pytest.raises(ValueError, match="order"):
        read_probabilities(path, ranked_pairs())


def test_the_test_sample_holds_only_entries_past_the_gate() -> None:
    queries = [entry(f"T#{i}", "Pipe stuck", "stuck equipment") for i in range(5)]
    ranked = [Ranked(f"T#{i}", Pair(f"T#{i}", 1, "I", "R", "t"), 0.1 * i) for i in range(5)]

    assert [e.id for e in held_out_judged(queries, ranked, 0.25)] == ["T#3", "T#4"]
