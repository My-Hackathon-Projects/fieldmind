import pytest

from server.retrieval import Retriever
from server.store import Entry

OTHER_WELLBORE = "NO 2/2-B"


def entry(n: int, text: str, wellbore: str = "NO 1/1-A", problem: bool = False,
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


def test_the_problem_filter_keeps_problem_entries_only(retriever: Retriever) -> None:
    results = retriever.similar("tripped out of hole", len(ENTRIES), problems_only=True)
    assert results
    assert all(found.problem for found, _ in results)


@pytest.mark.parametrize("text", ["qqq", ""])
def test_zero_score_entries_are_dropped(retriever: Retriever, text: str) -> None:
    assert retriever.similar(text, len(ENTRIES)) == []


def test_an_unknown_wellbore_finds_nothing(retriever: Retriever) -> None:
    assert retriever.similar("stuck pipe", 1, wellbore="NO 9/9-Z") == []


def test_added_entries_are_found(retriever: Retriever) -> None:
    added = entry(6, "Lost circulation at 2000 m, pumped LCM pill", problem=True)
    retriever.add(added)
    assert retriever.similar("lost circulation, pumped LCM", 1)[0][0] == added
    assert ids(retriever.similar("lost circulation", 1, problems_only=True)) == ["R#6"]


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
