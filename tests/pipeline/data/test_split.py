import pandas as pd

from pipeline.data.clean import clean_entries
from pipeline.data.load import explode_activities
from pipeline.data.split import (
    TEST,
    TRAIN,
    assign_split,
    held_out_entries,
    holdout_slots,
    removal_masks,
    remove_leaks,
    training_entries,
    well_slot,
)


def entries(reports: pd.DataFrame) -> pd.DataFrame:
    return clean_entries(explode_activities(reports), min_comment_chars=8, max_hours=24.0)


def test_well_slot_groups_sidetracks_with_their_parent() -> None:
    assert well_slot("NO 15/9-F-11 B") == "NO 15/9-F-11"
    assert well_slot("NO 15/9-F-11") == "NO 15/9-F-11"
    assert well_slot("NO 15/9-19 S") == "NO 15/9-19"


def test_newest_slot_is_held_out_with_its_sidetrack(reports: pd.DataFrame) -> None:
    df = entries(reports)
    held = holdout_slots(df, test_fraction=0.10)
    assert held == ["NO 1/1-C"]
    split = assign_split(df, held)
    assert set(df.loc[split == TEST, "well"]) == {"NO 1/1-C", "NO 1/1-C A"}


def test_more_slots_are_added_until_the_fraction_is_reached(reports: pd.DataFrame) -> None:
    assert holdout_slots(entries(reports), test_fraction=0.6) == ["NO 1/1-C", "NO 1/1-B"]


def test_no_slot_appears_in_both_splits(reports: pd.DataFrame) -> None:
    df = entries(reports)
    df["split"] = assign_split(df, holdout_slots(df, 0.3))
    slots = df.assign(slot=df["well"].map(well_slot)).groupby("slot")["split"].nunique()
    assert (slots == 1).all()


def test_remove_leaks_drops_train_copies_of_test_comments_and_duplicates() -> None:
    df = pd.DataFrame({
        "comment": ["Tripped out", "TRIPPED OUT", "Drilled ahead", "Drilled ahead", "Circulated"],
        "split": [TEST, TRAIN, TRAIN, TRAIN, TEST],
    })
    kept = remove_leaks(df)
    assert list(zip(kept["comment"], kept["split"], strict=True)) == [
        ("Tripped out", TEST), ("Drilled ahead", TRAIN), ("Circulated", TEST)]


def test_removal_masks_name_the_leaked_rows_and_the_other_repeats() -> None:
    entries = pd.DataFrame({
        "split": [TRAIN, TRAIN, TRAIN, TRAIN, TEST, TEST],
        "comment": ["RIH.", "rih.", "POOH.", "Pooh.", "Rih.", "Rih."]})
    leaked, duplicate = removal_masks(entries)
    assert list(leaked) == [True, True, False, False, False, False]
    assert list(duplicate) == [False, False, False, True, False, True]
    assert list(remove_leaks(entries)["comment"]) == ["POOH.", "Rih."]


def test_held_out_and_training_entries_follow_the_split_column() -> None:
    entries = pd.DataFrame({"split": [TRAIN, TEST, TRAIN], "comment": ["a", "b", "c"]})
    assert list(held_out_entries(entries)["comment"]) == ["b"]
    assert list(training_entries(entries)["comment"]) == ["a", "c"]
