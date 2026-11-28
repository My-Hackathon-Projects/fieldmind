"""The held-out wells stay held out: read-only checks over the real prepared data and uploads.

Skipped when data/activities.parquet is absent (CI). Known overlap that already exists is pinned
by fingerprint (a hash of the normalised text, so no Volve text is committed) in
fixtures/known_overlap.json: any new overlap fails, and removing one means updating the fixture
in the same change. Exact repeats of a test entry are never allowed.
"""

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from pipeline.config import ROOT
from pipeline.data.distil_export import read_rows
from pipeline.data.split import TEST, TRAIN
from pipeline.evaluation.leakage import (
    TrainingText,
    fingerprint,
    near_duplicates,
    normalise,
    training_text,
)
from pipeline.evaluation.problem_alerts import VALIDATION_SLOTS, validation_entries

ACTIVITIES = ROOT / "data" / "activities.parquet"
LABELS = ROOT / "data" / "labels.json"
KNOWN = Path(__file__).resolve().parent / "fixtures" / "known_overlap.json"
GLOSSARY = ROOT / "server" / "glossary.json"
SAFETY_TERMS = ROOT / "server" / "safety_terms.json"
THRESHOLD = ROOT / "server" / "problem_threshold.json"
TASKS = ("activity", "problem")
# A sidetrack ("F-11 A") or re-entry ("F-11 T2", "F-11 AT2") belongs to its parent slot.
SIDETRACK = re.compile(r"(\s+[A-Z]?T\d+|\s+[A-Z])$")
TEST_WELL_NAME = re.compile(r"F[-_ ]?1[01]\b")
QUOTED = re.compile(r"'([^']+)'")

pytestmark = [pytest.mark.data,
              pytest.mark.skipif(not ACTIVITIES.exists(), reason="needs make data")]


def uploads() -> list[Path]:
    """Every file uploaded to distil labs to train a student, or generated there for training."""
    return sorted([*(ROOT / "distil").glob("*/train*.jsonl"),
                   *(ROOT / "distil" / "runs").glob(
                       "*/synthetic-data-generation-train/*/output/train.jsonl"),
                   *(ROOT / "data" / "mixes").glob("*/*/train.jsonl")])


@cache
def entries() -> pd.DataFrame:
    return pd.read_parquet(ACTIVITIES)


@cache
def uploaded() -> TrainingText:
    return training_text(uploads())


def split(name: str) -> pd.DataFrame:
    return entries()[entries()["split"] == name]


def known(kind: str) -> set[str]:
    data: dict[str, Any] = json.loads(KNOWN.read_text())
    return set(data[kind])


def slot(wellbore: str) -> str:
    return SIDETRACK.sub("", wellbore.strip())


def assert_pinned(kind: str, found: dict[str, str]) -> None:
    """found maps each fingerprint to the text behind it, shown only in a local failure."""
    new = {k: v for k, v in found.items() if k not in known(kind)}
    gone = known(kind) - set(found)
    assert not new and not gone, (
        f"{kind} changed. New (fix the data or, if harmless, pin them): {new}. "
        f"No longer found (remove from {KNOWN.name}): {sorted(gone)}")


def test_the_upload_files_exist() -> None:
    names = {str(p.relative_to(ROOT)) for p in uploads()}
    for task in TASKS:
        assert f"distil/{task}/train.jsonl" in names
        assert f"distil/{task}/train_real.jsonl" in names
    assert any(name.startswith("data/mixes/") for name in names)
    assert any("synthetic-data-generation-train" in name for name in names)


def test_no_test_entry_or_input_is_repeated_exactly_in_any_training_upload() -> None:
    test = split(TEST)
    comments = set(test["comment"])
    lower = {c.lower() for c in comments}
    assert not comments & uploaded().entries
    assert not lower & {e.lower() for e in uploaded().entries}
    assert not set(test["input"]) & uploaded().inputs


def test_normalised_repeats_of_test_entries_are_only_the_known_generic_lines() -> None:
    by_text = {normalise(e): e for e in uploaded().entries}
    found = {fingerprint(c): f"{c!r} = {by_text[normalise(c)]!r}" for c in split(TEST)["comment"]
             if normalise(c) in by_text}
    assert_pinned("normalised_duplicates", found)


def test_near_duplicates_of_test_entries_are_only_the_known_set() -> None:
    pairs = near_duplicates(sorted(set(split(TEST)["comment"])), sorted(uploaded().entries))
    assert_pinned("near_duplicates",
                  {fingerprint(c): f"{c!r} ~ {twin!r} ({score:.3f})"
                   for c, (twin, score) in pairs.items()})


def test_earlier_entry_lines_that_repeat_a_test_entry_are_only_the_known_set() -> None:
    found = {fingerprint(c): repr(c) for c in set(split(TEST)["comment"]) & uploaded().earlier}
    assert_pinned("context_lines", found)


def test_seed_and_real_rows_come_from_training_wells_only() -> None:
    train, test = set(split(TRAIN)["input"]), set(split(TEST)["input"])
    for task in TASKS:
        for name in ("train.jsonl", "train_real.jsonl"):
            users = {row.user for row in read_rows(ROOT / "distil" / task / name)}
            assert users <= train, f"distil/{task}/{name} holds a row outside the training wells"
            assert not users & test


def test_the_scored_rows_are_test_well_entries() -> None:
    test = set(split(TEST)["input"])
    for task in TASKS:
        users = [row.user for row in read_rows(ROOT / "distil" / task / "test.jsonl")]
        assert set(users) <= test


def test_no_well_is_in_both_splits_and_sidetracks_stay_with_their_parent() -> None:
    test_slots = {slot(w) for w in split(TEST)["wellbore"]}
    train_slots = {slot(w) for w in split(TRAIN)["wellbore"]}
    assert not test_slots & train_slots
    assert test_slots == set(json.loads(LABELS.read_text())["test_well_slots"])
    reports = entries().groupby("doc")["split"].nunique()
    assert (reports == 1).all(), "a report has entries in both splits"


def test_the_problem_threshold_was_chosen_on_training_wells() -> None:
    validation = validation_entries(entries())
    assert len(validation) > 0
    assert set(validation["split"]) == {TRAIN}
    test_slots = set(json.loads(LABELS.read_text())["test_well_slots"])
    assert not {slot(w) for w in validation["wellbore"]} & test_slots
    about = json.loads(THRESHOLD.read_text())["about"]
    for name in VALIDATION_SLOTS:
        assert name.removeprefix("NO 15/9-") in about
    assert not TEST_WELL_NAME.search(about)


def test_glossary_and_safety_terms_name_no_test_well() -> None:
    for path in (GLOSSARY, SAFETY_TERMS):
        assert not TEST_WELL_NAME.search(path.read_text()), path.name


def phrases() -> list[str]:
    terms = json.loads(SAFETY_TERMS.read_text())
    glossary = json.loads(GLOSSARY.read_text())
    return sorted({*(p for t in terms["terms"] for p in t["phrases"]),
                   *terms["overpull"]["phrases"], *terms["ignored"],
                   *(e["term"] for e in glossary), *(a for e in glossary for a in e["aliases"]),
                   *(q for e in glossary for q in QUOTED.findall(e["definition"]))})


def test_every_term_or_example_seen_in_test_wells_also_occurs_in_training_wells() -> None:
    def padded(frame: pd.DataFrame) -> list[str]:
        return [f" {normalise(c)} " for c in frame["comment"]]

    train, test = padded(split(TRAIN)), padded(split(TEST))
    test_only = []
    for phrase in phrases():
        words = f" {normalise(phrase)} "
        if words.strip() and any(words in c for c in test) and not any(words in c for c in train):
            test_only.append(phrase)
    assert not test_only, f"seen only in test-well text, so not allowed in a term list: {test_only}"
