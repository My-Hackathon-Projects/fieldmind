import logging
from collections.abc import Sequence
from dataclasses import replace

import pytest

from server.question import parse_question
from server.retrieval import Retriever
from server.store import Entry

OTHER_WELLBORE = "NO 2/2-B"


def entry(n: int, text: str, *, wellbore: str = "NO 1/1-A", problem: bool = False,
          problem_type: str = "") -> Entry:
    return Entry(id=f"R#{n}", wellbore=wellbore, date="2001-01-02", hours=1.0, text=text,
                 activity="drilling_trip", problem=problem, problem_type=problem_type)


ENTRIES = [
    entry(1, "Stuck pipe at 1200 m, worked pipe free", problem=True),
    entry(2, "Stuck pipe while tripping out, jarred free", wellbore=OTHER_WELLBORE, problem=True),
    entry(3, "Tripped out of hole to surface"),
    entry(4, "Waited on weather, crane stopped by wind", problem=True),
    entry(5, "Ran casing to 1500 m", wellbore=OTHER_WELLBORE),
]


@pytest.fixture
def retriever() -> Retriever:
    return Retriever(ENTRIES)


def ids(results: list[tuple[Entry, float]]) -> list[str]:
    return [found.id for found, _ in results]


def test_the_closest_entries_rank_first(retriever: Retriever) -> None:
    results = retriever.similar("pipe stuck at 1200 m", 2)
    assert ids(results) == ["R#1", "R#2"]
    assert results[0][1] > results[1][1] > 0


def test_the_wellbore_filter_applies_before_ranking(retriever: Retriever) -> None:
    query = "pipe stuck at 1200 m"
    assert ids(retriever.similar(query, 2)) == ["R#1", "R#2"]
    assert ids(retriever.similar(query, 2, wellbore=OTHER_WELLBORE)) == ["R#2", "R#5"]


@pytest.mark.parametrize("text", ["qqq", ""])
def test_zero_score_entries_are_dropped(retriever: Retriever, text: str) -> None:
    assert retriever.similar(text, len(ENTRIES)) == []


def test_an_unknown_wellbore_finds_nothing(retriever: Retriever) -> None:
    assert retriever.similar("stuck pipe", 1, wellbore="NO 9/9-Z") == []


def test_added_entries_are_found(retriever: Retriever) -> None:
    added = entry(6, "Lost circulation at 2000 m, pumped LCM pill", problem=True)
    retriever.add(added)
    assert retriever.similar("lost circulation, pumped LCM", 1)[0][0] == added


def test_the_problem_type_is_matched_when_the_comment_does_not_name_it() -> None:
    entries = [entry(1, "Circulated bottoms up"), entry(2, "Circulated hole clean"),
               entry(3, "Circulated and conditioned mud"),
               entry(4, "Pumped at 400 lpm, no returns, mixed LCM pill", problem=True,
                     problem_type="circulation loss"),
               entry(5, "Pump liner washed out", problem=True, problem_type="equipment failure")]
    assert ids(Retriever(entries).similar("When did we lose circulation before?", 1)) == ["R#4"]


def test_an_added_entry_is_found_by_its_problem_type(retriever: Retriever) -> None:
    retriever.add(entry(6, "Pumped at 400 lpm, no returns", problem=True,
                        problem_type="circulation loss"))
    assert ids(retriever.similar("circulation loss", 1)) == ["R#6"]


def test_k_below_one_is_rejected(retriever: Retriever) -> None:
    with pytest.raises(ValueError, match="k"):
        retriever.similar("stuck pipe", 0)


F1, F14 = "NO 15/9-F-1", "NO 15/9-F-14"
ASK_WELLBORES = [F1, F14]


def logged(entry_id: str, wellbore: str, day: str, text: str,
           md_m: float | None = None) -> Entry:
    return Entry(id=entry_id, wellbore=wellbore, date=day, hours=1.0, text=text,
                 activity="drilling_drill", problem=False, problem_type="", md_m=md_m)


def with_problem(logged_entry: Entry, problem_type: str) -> Entry:
    return replace(logged_entry, problem=True, problem_type=problem_type)


LOGGED = (
    with_problem(logged("L_2008_05_28#1", F14, "2008-05-28", "Attempted to pressure up to 35 bar "
                        "to set the lock down sub without success", 140.0), "operation failed"),
    logged("M_2013_08_04#1", F1, "2013-08-04", "Pressure tested lock down sub to 35 bar, ok",
           200.0),
    logged("N_2013_08_07#1", F1, "2013-08-07", 'Drilled 17 1/2" hole from 2000 m to 2054 m',
           2054.0),
    with_problem(logged("N_2013_08_07#2", F1, "2013-08-07", "Observed shut down of mud pump, "
                        "drilled ahead with reduced flow rate", 2054.0), "equipment failure"),
    with_problem(logged("P_2014_02_01#1", F1, "2014-02-01", "Mud pump shut down due to washout "
                        "in valve seat, changed valve", 3000.0), "equipment failure"),
    logged("W_2007_11_21#1", F14, "2007-11-21", "WAITING ON WEATHER"),
    logged("W_2007_11_21#2", F14, "2007-11-21", "Waited on weather, wind 25 m/s and heave 4 m, "
           "cranes stopped, crew prepared the riser"),
)


def ask(question: str, k: int = 5, wellbore: str | None = None,
        entries: Sequence[Entry] = LOGGED) -> list[str]:
    return ids(Retriever(entries).ask(parse_question(question, ASK_WELLBORES), k, wellbore))


def test_a_wellbore_named_in_the_question_narrows_the_sources() -> None:
    assert ask("What went wrong with the lock down sub on F-14?") == ["L_2008_05_28#1"]


def test_a_filter_that_leaves_nothing_is_dropped_and_logged(
        caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="server.retrieval"):
        found = ask("When did a mud pump shut down on F-14?")

    assert set(found[:2]) == {"N_2013_08_07#2", "P_2014_02_01#1"}
    assert "wellbores" in caplog.text
    assert "mud pump" not in caplog.text


def test_the_least_certain_filter_is_dropped_first(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="server.retrieval"):
        found = ask("When did a mud pump shut down at 900 m in 2014?")

    assert found == ["P_2014_02_01#1"]
    assert "depth" in caplog.text
    assert "dates" not in caplog.text


@pytest.mark.parametrize(("question", "expected"), [
    ("When did a mud pump shut down in 2014?", "P_2014_02_01#1"),
    ("When did a mud pump shut down at 2054 m?", "N_2013_08_07#2"),
    ('When did a mud pump shut down in the 17 1/2" hole?', "N_2013_08_07#2"),
])
def test_dates_depths_and_sections_narrow_the_sources(question: str, expected: str) -> None:
    found = ask(question)
    assert found[0] == expected
    assert "P_2014_02_01#1" not in found[1:]


def test_entries_of_the_asked_problem_type_rank_above_routine_text() -> None:
    entries = [logged("C#1", F1, "2001-01-01", "Circulated bottoms up, full circulation"),
               with_problem(logged("C#2", F1, "2001-01-01", "Pumped at 400 lpm, mixed LCM pill"),
                            "circulation loss")]
    assert ask("When did we lose circulation?", entries=entries)[0] == "C#2"


def test_a_short_generic_entry_ranks_below_a_detailed_one() -> None:
    assert ask("What did the crew do while waiting on weather?")[0] == "W_2007_11_21#2"


def test_weak_sources_are_left_out() -> None:
    lexical = Retriever(LOGGED).similar("lock down sub", len(LOGGED))
    found = ask("lock down sub")

    assert len(lexical) > len(found)
    assert set(found) == {"L_2008_05_28#1", "M_2013_08_04#1"}


def test_without_a_cutoff_every_entry_sharing_a_word_is_a_source() -> None:
    question = parse_question("mud pump valve", ASK_WELLBORES)
    found = ids(Retriever(LOGGED).ask(question, len(LOGGED), cutoff=0.0))
    assert ask("mud pump valve") == ["P_2014_02_01#1"]
    assert found == ["P_2014_02_01#1", "N_2013_08_07#2"]


def test_the_callers_wellbore_is_never_dropped() -> None:
    assert ask("lock down sub", wellbore="NO 9/9-Z") == []
    assert ask("mud pump shut down", wellbore=F14) == []


def test_added_entries_are_found_by_questions() -> None:
    index = Retriever(LOGGED)
    index.add(logged("field-1#1", F14, "2024-03-04", "Iron roughneck hydraulic leak"))
    found = index.ask(parse_question("Leak on the iron roughneck on F-14?", ASK_WELLBORES), 5)
    assert ids(found) == ["field-1#1"]


def test_a_question_needs_at_least_one_source() -> None:
    with pytest.raises(ValueError, match="k"):
        Retriever(LOGGED).ask(parse_question("lock down sub", ASK_WELLBORES), 0)
