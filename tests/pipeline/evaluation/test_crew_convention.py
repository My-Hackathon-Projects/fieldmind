import json
from pathlib import Path

import pytest

from pipeline.evaluation.candidates import SELECTION_RULE, selection_section
from pipeline.evaluation.crew_convention import crew_convention, crew_labels
from server.safety import load_terms

COMMENTS = [
    "POOH, took 30 MT overpull at 2840 m, worked pipe free.",  # overpull, crew problem
    "Pulled 35 MT overpull at 1200 m, reamed through.",  # overpull, crew ok
    "Confirmed packer set with 25 MT overpull.",  # deliberate pull: not a mention
    "Took 5 MT overpull at 900 m.",  # under min_tonnes: not a mention
    "Held kick drill with crew.",  # a drill: not a mention, but the plain word counts
    "Took a kick, shut in well.",  # kick, crew problem
    "Pipe stuck at 2455 m.",  # stuck pipe, crew ok
    "Losses 6 m3/hr while drilling.",  # losses, crew ok
    "Circulated with no losses.",  # negated: not a mention
]
LABELS = ["problem", "ok", "ok", "ok", "ok", "problem", "ok", "ok", "ok"]


def by_mention(rows: list[dict[str, object]]) -> dict[object, tuple[object, object]]:
    return {row["mention"]: (row["entries"], row["crew_ok"]) for row in rows}


def test_mentions_follow_the_safety_matcher() -> None:
    found = crew_convention(COMMENTS, LABELS, load_terms())
    assert (found["entries"], found["crew_ok"]) == (9, 7)
    assert by_mention(found["safety_terms"]) == {
        "overpull": (2, 1), "kick": (1, 0), "stuck pipe": (1, 1), "losses": (1, 1)}
    categories = by_mention(found["safety_categories"])
    assert categories["overpull"] == (2, 1)
    assert categories["well control"] == (1, 0)


def test_plain_words_count_every_occurrence_drills_included() -> None:
    found = crew_convention(COMMENTS, LABELS, load_terms())
    assert by_mention(found["plain_words"]) == {"overpull": (4, 3), "kick": (2, 1)}


def test_shares_and_empty_mentions() -> None:
    assert crew_labels("x", [True, True, False, True], ["ok", "problem", "ok", "ok"]).ok_share \
        == pytest.approx(2 / 3)
    assert crew_labels("x", [False], ["ok"]).ok_share == 0.0
    with pytest.raises(ValueError, match="2 comments but 1 labels"):
        crew_convention(["a", "b"], ["ok"], load_terms())


def test_selection_section_carries_the_stored_result_and_the_rule(tmp_path: Path) -> None:
    stored = {"runs": [{"recipe": "real", "run": 1, "mcc": 0.4}],
              "selection": {"recipes": [], "noise": 0.012, "qualified": [], "winner": "real"}}
    path = tmp_path / "selection.json"
    path.write_text(json.dumps(stored))
    section = selection_section(path)
    assert section["rule"] == SELECTION_RULE
    assert section["runs"] == stored["runs"]
    assert (section["noise"], section["winner"]) == (0.012, "real")
