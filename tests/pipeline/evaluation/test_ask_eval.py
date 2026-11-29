from collections.abc import Sequence
from typing import Any

from pipeline.data.split import well_slot
from pipeline.evaluation.ask import (
    ANSWERABLE,
    CORRECT,
    DECLINED,
    PARTIAL,
    UNCOVERED,
    WINDOW_AFTER,
    WINDOW_BEFORE,
    WRONG,
    CharSimilarity,
    Reranked,
    Windows,
    blinded,
    compared,
    questions,
    tally,
)
from server.question import Question, parse_question
from server.retrieval import Retriever
from server.store import Entry

WELLBORE = "NO 15/9-F-4"
TEST_WELLBORES = ["NO 15/9-F-10", "NO 15/9-F-11", "NO 15/9-F-11 A", "NO 15/9-F-11 B",
                  "NO 15/9-F-11 T2"]
TEST_SLOTS = {well_slot(w) for w in TEST_WELLBORES}
TEST_REPORTS = ("15_9_F_10_", "15_9_F_11_")


def entry(report: str, row: int, text: str, *, problem: bool = False) -> Entry:
    return Entry(id=f"{report}#{row}", wellbore=WELLBORE, date="2008-03-04", hours=1.0,
                 text=text, activity="drilling_trip", problem=problem,
                 problem_type="equipment failure" if problem else "")


ENTRIES = [
    entry("R", 1, "RIH with spear assembly to 2466 m"),
    entry("R", 2, "Inspected PRS dragchain, found lock nuts loose", problem=True),
    entry("R", 3, "Repaired aft PRS dragchain", problem=True),
    entry("R", 4, "RIH with spear assembly to 2562 m"),
    entry("S", 1, "Mud pump 2 out of service, changed valve seat", problem=True),
    entry("S", 2, "Drilled ahead with mud pump 1 and 3"),
]


def asked(text: str) -> Question:
    return parse_question(text, [WELLBORE])


class Reversed:
    """Scores the pool in reverse order, so the last of the pool ranks first."""

    def __init__(self) -> None:
        self.pools: list[list[str]] = []

    def __call__(self, question: Question, entries: Sequence[Entry]) -> Sequence[float]:
        self.pools.append([e.id for e in entries])
        return [float(n) for n in range(1, len(entries) + 1)]


def test_the_reranker_scores_the_whole_pool_without_the_cutoff() -> None:
    scorer = Reversed()
    question = asked("spear assembly dragchain")
    base = Retriever(ENTRIES)
    pool = [e.id for e, _ in base.ask(question, 30, cutoff=0.0)]

    found = Reranked(base, scorer).ask(question, 2)

    assert scorer.pools == [pool]
    assert [e.id for e, _ in found] == pool[::-1][:2]


def test_the_reranker_leaves_out_sources_under_the_cutoff_of_its_own_scores() -> None:
    found = Reranked(Retriever(ENTRIES), Reversed()).ask(asked("spear assembly dragchain"), 5)
    scores = [score for _, score in found]
    assert min(scores) >= scores[0] / 2


def test_char_similarity_ranks_the_closer_text_higher() -> None:
    near, far = CharSimilarity(ENTRIES)(asked("dragchain lock nuts"), [ENTRIES[1], ENTRIES[4]])
    assert near > far


def test_windows_send_an_entry_with_its_neighbours_and_never_one_entry_twice() -> None:
    sources = Windows(ENTRIES).sources(asked("PRS dragchain lock nuts repaired"), None)
    shown = [e.id for s in sources for e in (s.entry, *s.following)]

    first = [e.id for e in (sources[0].entry, *sources[0].following)]
    assert {"R#2", "R#3"} <= set(first)
    assert len(first) == WINDOW_BEFORE + 1 + WINDOW_AFTER
    assert len(shown) == len(set(shown))


def test_a_window_stops_at_the_edge_of_its_report() -> None:
    sources = Windows(ENTRIES).sources(asked("mud pump valve seat"), None)
    assert (sources[0].entry.id, [e.id for e in sources[0].following]) == ("S#1", ["S#2"])


def row(qid: str, variant: str, answer: str | None) -> dict[str, Any]:
    return {"id": qid, "variant": variant, "answer": answer, "prompt_tokens": 1,
            "sources": [{"n": 1, "id": "R#2", "text": "found lock nuts loose", "following": []}]}


def test_identical_answers_are_judged_once_under_a_seeded_code() -> None:
    rows = [row("q01", "baseline", "Lock nuts were loose [1]."),
            row("q01", "rerank", "Lock nuts were loose [1]."),
            row("q01", "windows", "The entries do not cover this.")]

    items = blinded(rows)

    assert sorted(len(item.rows) for item in items) == [1, 2]
    assert len({item.code for item in items}) == len(items)
    assert [item.code for item in blinded(rows)] == [item.code for item in items]


def test_a_decline_is_right_only_for_a_not_covered_question() -> None:
    counts = tally([(DECLINED, UNCOVERED), (DECLINED, ANSWERABLE), (CORRECT, ANSWERABLE),
                    (WRONG, UNCOVERED), (PARTIAL, ANSWERABLE)])
    assert counts == {"correct": 1, "declined_right": 1, "partial": 1, "wrong": 1,
                      "declined_omission": 1, "failed": 0, "correct_outcomes": 2}


def test_a_variant_is_kept_only_with_more_correct_and_no_more_wrong() -> None:
    expected = {"q1": ANSWERABLE, "q2": ANSWERABLE, "q3": UNCOVERED}
    base = {"q1": PARTIAL, "q2": CORRECT, "q3": DECLINED}

    better = compared(base, {"q1": CORRECT, "q2": CORRECT, "q3": DECLINED}, expected)
    traded = compared(base, {"q1": CORRECT, "q2": CORRECT, "q3": WRONG}, expected)
    riskier = compared(base, {"q1": CORRECT, "q2": WRONG, "q3": DECLINED}, expected)

    assert (better["correct_outcomes_diff"], better["wrong_diff"], better["kept"]) == (1, 0, True)
    assert traded["kept"] is False
    assert (riskier["only_variant_right"], riskier["only_baseline_right"]) == (1, 1)
    assert riskier["kept"] is False


def test_the_frozen_questions_are_about_training_wells_only() -> None:
    frozen = questions()

    assert len(frozen) == 20
    assert len({q["id"] for q in frozen}) == len(frozen)
    assert sum(q["expected"] == UNCOVERED for q in frozen) == 4
    assert {q["expected"] for q in frozen} == {ANSWERABLE, UNCOVERED}
    assert not [q for q in frozen if q["wellbore"] and well_slot(q["wellbore"]) in TEST_SLOTS]
    assert not [i for q in frozen for i in q["drafted_from"] if i.startswith(TEST_REPORTS)]
    assert not [q for q in frozen if parse_question(q["question"], TEST_WELLBORES).wellbores]
    assert all(q["drafted_from"] for q in frozen if q["expected"] == ANSWERABLE)
