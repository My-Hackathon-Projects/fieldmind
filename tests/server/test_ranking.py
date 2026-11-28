import pytest

from server.ranking import Bm25

DOCUMENTS = [
    ["stuck", "pipe", "jar", "free"],
    ["pipe", "tally", "pipe", "rack"],
    ["wait", "weather"],
    ["stuck", "logging", "tool", "wireline", "cable", "tension", "overpull", "free"],
]


def test_documents_sharing_no_query_term_score_zero() -> None:
    scores = Bm25(DOCUMENTS).scores(["cement"])
    assert scores.tolist() == [0.0, 0.0, 0.0, 0.0]


def test_a_rare_term_outweighs_a_common_one() -> None:
    scores = Bm25(DOCUMENTS).scores(["pipe", "jar"])
    assert scores.argmax() == 0
    assert scores[0] > scores[1] > 0


def test_a_shorter_document_with_the_same_match_ranks_higher() -> None:
    scores = Bm25(DOCUMENTS).scores(["stuck", "free"])
    assert scores[0] > scores[3] > 0


def test_term_frequency_saturates() -> None:
    once, many = Bm25([["leak"], ["leak"] * 50]).scores(["leak"])
    assert many < 2 * once


def test_added_documents_are_scored_and_counted() -> None:
    index = Bm25(DOCUMENTS)
    index.add(["leak", "cement", "unit"])
    assert index.scores(["cement"]).argmax() == len(DOCUMENTS)
    assert index.lengths().tolist() == [4, 4, 2, 8, 3]


def test_an_empty_index_scores_nothing() -> None:
    assert Bm25([]).scores(["pipe"]).tolist() == []


@pytest.mark.parametrize("query", [[], ["pipe", "pipe"]])
def test_repeated_or_missing_query_terms_are_safe(query: list[str]) -> None:
    assert len(Bm25(DOCUMENTS).scores(query)) == len(DOCUMENTS)
