import json
from pathlib import Path

import pytest

from pipeline.data.context import model_input
from pipeline.data.distil_export import message_row
from pipeline.evaluation.leakage import (
    TrainingText,
    fingerprint,
    near_duplicates,
    normalise,
    overlap,
    overlap_counts,
    split_input,
    training_text,
)


def test_normalise_drops_case_and_punctuation_but_keeps_digits() -> None:
    text = 'Changed handling equipment to 5 1/2".'
    assert normalise(text) == "changed handling equipment to 5 1 2"


def test_fingerprints_match_for_texts_that_normalise_alike() -> None:
    assert fingerprint("Performed choke drill.") == fingerprint("PERFORMED CHOKE DRILL")
    assert fingerprint("Performed choke drill.") != fingerprint("Performed kick drill.")
    assert len(fingerprint("x")) == 16


def test_split_input_reads_the_model_input_format() -> None:
    assert split_input(model_input("RIH to 1000 m.", ["Held TBT.", "M/U BHA."])) == (
        ["Held TBT.", "M/U BHA."], "RIH to 1000 m.")
    assert split_input(model_input("RIH.", [])) == ([], "RIH.")
    assert split_input("EARLIER ENTRIES IN THIS REPORT:\n1. A\n\nENTRY TO CLASSIFY:\nB") == (
        ["A"], "B")
    assert split_input("Earlier entries in this report:\nnone\n\nEntry to classify: B") == ([], "B")
    assert split_input("1. A\n\nEntry to classiffy:\nB") == (["A"], "B")
    assert split_input("1. A\n\nEntry to provide classify:\nB") == (["A"], "B")
    assert split_input("free text") == ([], "free text")


def test_training_text_collects_inputs_entries_and_earlier_lines(tmp_path: Path) -> None:
    path = tmp_path / "train.jsonl"
    path.write_text(json.dumps(
        message_row(model_input("POOH.", ["Circulated."]), "drilling_trip")) + "\n")
    text = training_text([path])
    assert text.entries == {"POOH."}
    assert text.earlier == {"Circulated."}
    assert len(text.inputs) == 1


def test_near_duplicates_find_identical_and_nearly_identical_lines_only() -> None:
    corpus = ["Changed handling equipment to 5 1/2\"", "Drilled 12 1/4\" hole to 2180 m.",
              "Flow checked well on trip tank OK."]
    queries = ["Changed handling equipment to 5 1/2\".", "Flow checked well on trip tank.",
               "Pulled out of hole."]
    found = near_duplicates(queries, corpus)
    assert set(found) == {queries[0], queries[1]}
    assert found[queries[0]][0] == corpus[0]
    assert found[queries[0]][1] == pytest.approx(1.0)
    # 12 of 13 words and pairs shared against 11: 11 / sqrt(11 * 13)
    assert found[queries[1]][1] == pytest.approx(11 / (11 * 13) ** 0.5)
    assert near_duplicates([], corpus) == {}


def test_overlap_and_its_counts_cover_entries_and_earlier_lines() -> None:
    text = TrainingText(inputs=set(), entries={"Performed choke drill"},
                        earlier={"Cleaned rig floor."})
    test = ["Performed choke drill.", "Cleaned rig floor", "Drilled to 2180 m."]
    found = overlap(test, text)
    assert len(found["normalised_duplicates"]) == 1
    assert len(found["context_lines"]) == 1
    training = [model_input("RIH.", ["Cleaned rig floor."]), model_input("POOH.", [])]
    counts = overlap_counts(found, test, scored=[0, 2], training_inputs=training)
    assert counts["normalised_duplicates"] == {"distinct_texts": 1, "test_entries": 1,
                                               "test_share": 1 / 3, "scored_rows": 1}
    assert counts["context_lines"]["training_rows_carrying_one"] == 1
    assert counts["context_lines"]["scored_rows"] == 0
