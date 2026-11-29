from dataclasses import replace

import pytest

from server.incidents import RESOLUTION_ENTRIES, Incident, IncidentIndex, incidents
from server.store import Entry, Store

STUCK = "stuck equipment"
LOSSES = "circulation loss"
FAILURE = "equipment failure"


def entry(report: str, row: int, text: str) -> Entry:
    return Entry(id=f"{report}#{row}", wellbore=f"NO {report}", date="2001-01-02", hours=1.0,
                 text=text, activity="drilling_trip", problem=False, problem_type="",
                 md_m=1000.0)


def problem(report: str, row: int, text: str, problem_type: str) -> Entry:
    return replace(entry(report, row, text), problem=True, problem_type=problem_type)


REPORTS = [
    entry("A", 1, "Drilled ahead to 2000 m"),
    problem("A", 2, "Pipe stuck at 2000 m", STUCK),
    problem("A", 3, "Jarred on stuck pipe", STUCK),
    entry("A", 4, "Worked pipe free with 40 t overpull"),
    entry("A", 5, "Circulated bottoms up"),
    entry("A", 6, "Pulled out of hole"),
    entry("A", 7, "Laid down BHA"),
    problem("B", 1, "Lost circulation, losses 20 m3/h", LOSSES),
    entry("B", 2, "Pumped LCM pill, full returns regained"),
    problem("B", 3, "Top drive failed, repaired top drive", FAILURE),
    problem("C", 1, "Tight hole and overpull while pulling out, pipe stuck", STUCK),
]


def test_an_incident_is_a_run_of_crew_flagged_entries_with_what_followed_until_the_next_run(
        ) -> None:
    found = incidents(REPORTS)

    assert [[e.id for e in incident.happened] for incident in found] == [
        ["A#2", "A#3"], ["B#1"], ["B#3"], ["C#1"]]
    assert [[e.id for e in incident.resolved] for incident in found] == [
        ["A#4", "A#5", "A#6"][:RESOLUTION_ENTRIES], ["B#2"], [], []]
    assert [incident.report for incident in found] == ["A", "B", "B", "C"]


def test_incidents_follow_row_order_not_input_order() -> None:
    found = incidents(list(reversed(REPORTS)))

    assert [[e.id for e in incident.happened] for incident in found] == [
        ["A#2", "A#3"], ["B#1"], ["B#3"], ["C#1"]]


def test_an_incident_names_the_date_wellbore_depth_and_crew_problem_types() -> None:
    first = incidents(REPORTS)[0]

    assert (first.date, first.wellbore, first.md_m) == ("2001-01-02", "NO A", 1000.0)
    assert first.problem_types == frozenset({STUCK})


PUMPS = problem("D", 1, "Mud pumps tripped, pumps repaired", FAILURE)
UNTYPED = problem("E", 1, "Overpull and stuck pipe while pulling out", "")


@pytest.fixture
def index() -> IncidentIndex:
    return IncidentIndex(REPORTS)


def reports(found: list[Incident]) -> list[str]:
    return [incident.report for incident in found]


def test_the_most_similar_incidents_come_first(index: IncidentIndex) -> None:
    found = index.search("Overpull and stuck pipe while pulling out", 2)

    assert reports(found) == ["C", "A"]


def test_the_problem_type_the_words_point_to_lifts_incidents_of_that_type() -> None:
    query = "Mud pumps tripped and string packed off at 2000 m"
    lexical = IncidentIndex([*REPORTS, PUMPS], problem_type_bonus=0.0)
    typed = IncidentIndex([*REPORTS, PUMPS], problem_type_bonus=1.0)

    assert reports(lexical.search(query, 1)) == ["D"]
    assert typed.search(query, 1)[0].problem_types == frozenset({STUCK})


def test_an_incident_sharing_no_word_is_never_returned_even_of_the_named_type() -> None:
    found = IncidentIndex([*REPORTS, PUMPS], problem_type_bonus=1.0).search("Pumps packed off", 3)

    assert reports(found) == ["D"]


def test_an_event_the_crew_flagged_without_a_problem_type_is_never_returned() -> None:
    found = IncidentIndex([*REPORTS, UNTYPED]).search("stuck pipe and overpull pulling out", 3)

    assert found
    assert "E" not in reports(found)


def test_skip_leaves_out_the_incidents_it_names(index: IncidentIndex) -> None:
    found = index.search("Overpull and stuck pipe while pulling out", 3,
                         skip=lambda incident: incident.report == "C")

    assert reports(found) == ["A"]


def test_an_incident_from_the_report_of_the_query_text_is_never_returned(
        index: IncidentIndex) -> None:
    found = index.search("Jarred on stuck pipe", 3)

    assert "A" not in reports(found)
    assert found


def test_text_sharing_no_word_finds_nothing(index: IncidentIndex) -> None:
    assert index.search("qqq zzz", 3) == []


def test_k_must_be_positive(index: IncidentIndex) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        index.search("stuck", 0)


def test_similarity_is_a_cosine_to_the_incidents_entry_most_like_the_text(
        index: IncidentIndex) -> None:
    stuck = incidents(REPORTS)[0]

    assert index.similarity("Jarred on stuck pipe", stuck) == pytest.approx(1.0)
    assert 0.0 < index.similarity("Stuck pipe", stuck) < 1.0
    assert index.similarity("qqq zzz", stuck) == 0.0


def test_an_index_needs_at_least_one_incident() -> None:
    with pytest.raises(ValueError, match="no crew-flagged"):
        IncidentIndex([entry("A", 1, "Drilled ahead")])


def test_the_store_gives_training_well_entries_only(store: Store) -> None:
    store.insert(Entry("field-1#1", "NO 1/1-A", "2024-03-04", 1.0, "Stuck pipe in the field",
                       "drilling_trip", problem=True, problem_type=""))

    trained = store.training_entries()

    assert {e.id for e in trained} == {"A_2001_01_02#1", "A_2001_01_02#2", "B_2002_05_06#1",
                                       "B_2002_05_06#2"}


def test_the_store_gives_test_well_entries_apart_for_scoring(store: Store) -> None:
    store.insert(Entry("field-1#1", "NO 1/1-A", "2024-03-04", 1.0, "Stuck pipe in the field",
                       "drilling_trip", problem=True, problem_type=""))

    assert [e.id for e in store.test_entries()] == ["A_2001_01_02#3"]
