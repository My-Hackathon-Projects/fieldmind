import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from pipeline.config import SAFETY_TERMS_FILE
from server.safety import (
    MODEL_REASON,
    SAFETY_REASON,
    clauses,
    decide,
    load_rules,
    load_terms,
    load_threshold,
    matched_terms,
    parse_terms,
)

CASES: list[dict[str, Any]] = json.loads(
    (Path(__file__).parent / "safety_cases.json").read_text())
TERMS = load_terms()
THRESHOLD = 0.2
RULES = replace(load_rules(), threshold=THRESHOLD)
SMALL: dict[str, Any] = {
    "negation": {"before": ["no"], "after": ["static"], "window": 2},
    "ignored": ["kick drill"],
    "terms": [{"name": "kick", "category": "well control", "phrases": ["kick"]}],
    "overpull": {"name": "overpull", "category": "overpull", "phrases": ["overpull", "op"],
                 "units": ["t"], "min_tonnes": 20},
}


@pytest.mark.parametrize("case", CASES, ids=[c["text"][:40] for c in CASES])
def test_the_shipped_term_list_matches_each_shared_case(case: dict[str, Any]) -> None:
    assert matched_terms(case["text"], TERMS) == case["terms"]


def test_text_splits_into_lower_case_clauses_keeping_decimal_numbers() -> None:
    assert clauses("POOH. Overpull 25,5 t; 2.5 T, then\nOK") == [
        ["pooh"], ["overpull", "25,5", "t"], ["2.5", "t"], ["then"], ["ok"]]


def test_a_negation_counts_only_inside_its_window_and_clause() -> None:
    small = parse_terms(SMALL)
    assert matched_terms("no kick", small) == []
    assert matched_terms("no gain after two words kick", small) == ["kick"]
    assert matched_terms("no gain, kick", small) == ["kick"]
    assert matched_terms("kick, well static", small) == ["kick"]
    assert matched_terms("kick static", small) == []


def test_drills_are_ignored_but_a_real_kick_in_the_same_entry_is_not() -> None:
    small = parse_terms(SMALL)
    assert matched_terms("Held kick drill. Took a kick.", small) == ["kick"]


def test_overpull_needs_a_tonnage_at_the_minimum_in_its_clause() -> None:
    small = parse_terms(SMALL)
    assert matched_terms("OP 19 t", small) == []
    assert matched_terms("OP 20 t", small) == ["overpull"]
    assert matched_terms("OP 20 m", small) == []
    assert matched_terms("OP, 30 t", small) == []


def test_an_unless_word_anywhere_in_the_entry_drops_only_its_term() -> None:
    small = parse_terms({**SMALL, "overpull": {**SMALL["overpull"], "unless": ["spear"]}})
    assert matched_terms("Took a kick. Engaged spear, OP 30 t", small) == ["kick"]
    assert matched_terms("Took a kick. OP 30 t", small) == ["kick", "overpull"]


def test_a_phrase_without_words_is_rejected() -> None:
    broken = {**SMALL, "ignored": ["--"]}
    with pytest.raises(ValueError, match="has no words"):
        parse_terms(broken)


def test_a_term_file_with_a_missing_key_names_the_file(tmp_path: Path) -> None:
    path = tmp_path / "terms.json"
    path.write_text(json.dumps({key: value for key, value in SMALL.items() if key != "terms"}))
    with pytest.raises(ValueError, match=re.escape("terms.json is missing 'terms'")):
        load_terms(path)


@pytest.mark.parametrize(("content", "reason"), [
    (None, "cannot read"), ("{not json", "cannot read"), ("[]", "must hold a JSON object")])
def test_a_term_file_that_is_missing_unreadable_or_not_an_object_names_the_file(
        tmp_path: Path, content: str | None, reason: str) -> None:
    path = tmp_path / "terms.json"
    if content is not None:
        path.write_text(content)
    with pytest.raises(ValueError, match=reason) as info:
        load_terms(path)
    assert str(path) in str(info.value)


@pytest.mark.parametrize("threshold", [0, 1.5, "0.3", None])
def test_a_threshold_outside_zero_to_one_is_rejected(tmp_path: Path, threshold: Any) -> None:
    path = tmp_path / "threshold.json"
    path.write_text(json.dumps({"threshold": threshold}))
    with pytest.raises(ValueError, match="threshold above 0"):
        load_threshold(path)


def test_the_shipped_rules_carry_the_term_file_as_written_for_the_phone() -> None:
    rules = load_rules()
    assert 0 < rules.threshold <= 1
    assert rules.terms == TERMS
    assert rules.terms_source == json.loads(SAFETY_TERMS_FILE.read_text())


def test_the_model_alone_flags_at_or_above_the_threshold() -> None:
    flagged = decide(THRESHOLD, "Top drive failed.", RULES)
    assert (flagged.problem, flagged.reasons, flagged.terms) == (True, [MODEL_REASON], [])
    assert flagged.confidence == THRESHOLD
    assert decide(THRESHOLD / 2, "Top drive failed.", RULES).problem is False


def test_a_safety_term_flags_whatever_the_model_says() -> None:
    decision = decide(0.01, "Lost circulation, pumped LCM pill.", RULES)
    assert (decision.problem, decision.reasons) == (True, [SAFETY_REASON])
    assert decision.terms == ["lost circulation", "LCM"]


def test_both_reasons_are_given_when_both_fire() -> None:
    decision = decide(0.9, "Stuck pipe at 2450 m.", RULES)
    assert decision.reasons == [MODEL_REASON, SAFETY_REASON]
