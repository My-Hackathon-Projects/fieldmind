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

from pipeline.config import (
    ACTIVITIES_FILE,
    DISTIL_DIR,
    GLOSSARY_FILE,
    LABELS_FILE,
    ROOT,
    SAFETY_TERMS_FILE,
    TASKS,
    THRESHOLD_FILE,
)
from pipeline.data.distil_export import read_rows
from pipeline.data.split import TEST, TRAIN
from pipeline.evaluation.leakage import (
    ENTRY_MARK,
    OVERLAP_KINDS,
    SHIPPED_UPLOADS,
    TrainingText,
    normalise,
    overlap,
    training_text,
    uploads,
)
from pipeline.evaluation.problem_alerts import VALIDATION_SLOTS, validation_entries

KNOWN = Path(__file__).resolve().parent / "fixtures" / "known_overlap.json"
# A sidetrack ("F-11 A") or re-entry ("F-11 T2", "F-11 AT2") belongs to its parent slot.
SIDETRACK = re.compile(r"(\s+[A-Z]?T\d+|\s+[A-Z])$")
TEST_WELL_NAME = re.compile(r"F[-_ ]?1[01]\b")
QUOTED = re.compile(r"'([^']+)'")

# make data writes distil/<task>/train*.jsonl; the mixes and the distil labs downloads come only
# from the team's distil labs account. With either present every upload check is strict. The run
# ledgers in distil/runs are tracked, so the downloads are told apart by their own folders.
PRIVATE_UPLOAD_DIRS = (ROOT / "data" / "mixes",
                       *(ROOT / "distil" / "runs" / task / "synthetic-data-generation-train"
                         for task in TASKS))
needs_private_uploads = pytest.mark.skipif(
    not any(folder.is_dir() for folder in PRIVATE_UPLOAD_DIRS),
    reason="needs the team's distil labs downloads (data/mixes and the generations in "
           "distil/runs), which a fresh clone does not have; make data alone covers the other "
           "leakage checks")

pytestmark = [pytest.mark.data,
              pytest.mark.skipif(not ACTIVITIES_FILE.exists(), reason="needs make data")]


@cache
def entries() -> pd.DataFrame:
    return pd.read_parquet(ACTIVITIES_FILE)


@cache
def uploaded() -> TrainingText:
    return training_text(uploads())


@cache
def found_overlap() -> dict[str, dict[str, str]]:
    return overlap(list(split(TEST)["comment"]), uploaded())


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
    assert not new, f"{kind} has new overlap (fix the data or, if harmless, pin it): {new}"
    assert not gone, f"{kind} overlap no longer found (remove from {KNOWN.name}): {sorted(gone)}"


def test_the_uploads_made_by_make_data_exist() -> None:
    names = {str(p.relative_to(ROOT)) for p in uploads()}
    for task in TASKS:
        assert f"distil/{task}/train.jsonl" in names
        assert f"distil/{task}/train_real.jsonl" in names


@needs_private_uploads
def test_the_uploads_behind_the_shipped_models_and_the_generations_exist() -> None:
    names = {str(p.relative_to(ROOT)) for p in uploads()}
    assert set(SHIPPED_UPLOADS) <= set(uploads()), "an upload behind a shipped model is missing"
    assert any("synthetic-data-generation-train" in name for name in names)


def test_every_upload_row_has_an_entry_to_classify() -> None:
    for path in uploads():
        for row in read_rows(path):
            assert ENTRY_MARK.search(row.user), f"{path.name}: {row.user[:80]!r}"


def test_no_test_entry_or_input_is_repeated_exactly_in_any_training_upload() -> None:
    test = split(TEST)
    comments = set(test["comment"])
    lower = {c.lower() for c in comments}
    assert not comments & uploaded().entries
    assert not lower & {e.lower() for e in uploaded().entries}
    assert not set(test["input"]) & uploaded().inputs


@needs_private_uploads
@pytest.mark.parametrize("kind", OVERLAP_KINDS)
def test_test_entries_repeated_in_training_uploads_are_only_the_known_set(kind: str) -> None:
    """Normalised and near-identical repeats, as an entry or as an earlier-entry line."""
    assert_pinned(kind, found_overlap()[kind])


def test_seed_and_real_rows_come_from_training_wells_only() -> None:
    train, test = set(split(TRAIN)["input"]), set(split(TEST)["input"])
    for task in TASKS:
        for name in ("train.jsonl", "train_real.jsonl"):
            users = {row.user for row in read_rows(DISTIL_DIR / task / name)}
            assert users <= train, f"distil/{task}/{name} holds a row outside the training wells"
            assert not users & test


def test_the_scored_rows_are_test_well_entries() -> None:
    test = set(split(TEST)["input"])
    for task in TASKS:
        users = [row.user for row in read_rows(DISTIL_DIR / task / "test.jsonl")]
        assert set(users) <= test


def test_no_well_is_in_both_splits_and_sidetracks_stay_with_their_parent() -> None:
    test_slots = {slot(w) for w in split(TEST)["wellbore"]}
    train_slots = {slot(w) for w in split(TRAIN)["wellbore"]}
    assert not test_slots & train_slots
    assert test_slots == set(json.loads(LABELS_FILE.read_text())["test_well_slots"])
    reports = entries().groupby("doc")["split"].nunique()
    assert (reports == 1).all(), "a report has entries in both splits"


def test_the_problem_threshold_was_chosen_on_training_wells() -> None:
    validation = validation_entries(entries())
    assert len(validation) > 0
    assert set(validation["split"]) == {TRAIN}
    test_slots = set(json.loads(LABELS_FILE.read_text())["test_well_slots"])
    assert not {slot(w) for w in validation["wellbore"]} & test_slots
    about = json.loads(THRESHOLD_FILE.read_text())["about"]
    for name in VALIDATION_SLOTS:
        assert name.removeprefix("NO 15/9-") in about
    assert not TEST_WELL_NAME.search(about)


def test_glossary_and_safety_terms_name_no_test_well() -> None:
    for path in (GLOSSARY_FILE, SAFETY_TERMS_FILE):
        assert not TEST_WELL_NAME.search(path.read_text()), path.name


def phrases() -> list[str]:
    terms = json.loads(SAFETY_TERMS_FILE.read_text())
    glossary = json.loads(GLOSSARY_FILE.read_text())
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
