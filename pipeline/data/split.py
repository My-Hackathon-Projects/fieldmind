"""Hold out whole well slots so no well, sidetrack or crew phrasing appears in both splits."""

import re

import pandas as pd

TRAIN, TEST = "train", "test"
SIDETRACK_SUFFIX = re.compile(r"\s+[A-Z]$")


def well_slot(well: str) -> str:
    """'NO 15/9-F-11 B' -> 'NO 15/9-F-11': a well and its sidetracks share one slot."""
    return SIDETRACK_SUFFIX.sub("", well.strip())


def holdout_slots(entries: pd.DataFrame, test_fraction: float) -> list[str]:
    """Newest slots first (by first report year, then name) until test_fraction of entries."""
    slots = entries.assign(slot=entries["well"].map(well_slot))
    stats = slots.groupby("slot").agg(first_year=("year", "min"), n=("slot", "size")).reset_index()
    stats = stats.sort_values(["first_year", "slot"], ascending=[False, True])
    chosen, held = [], 0
    for slot, n in zip(stats["slot"], stats["n"], strict=True):
        if held >= test_fraction * len(entries):
            break
        chosen.append(str(slot))
        held += int(n)
    return chosen


def assign_split(entries: pd.DataFrame, held_out: list[str]) -> pd.Series:
    in_test = entries["well"].map(well_slot).isin(held_out)
    return in_test.map({True: TEST, False: TRAIN})


def held_out_entries(entries: pd.DataFrame) -> pd.DataFrame:
    """The test-well entries: they score models and tune nothing."""
    return entries[entries["split"] == TEST]


def training_entries(entries: pd.DataFrame) -> pd.DataFrame:
    return entries[entries["split"] == TRAIN]


def removal_masks(entries: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """The rows remove_leaks drops, as two masks: training rows whose comment repeats a test
    comment (ignoring case), and the other later repeats of a comment within a split."""
    key = entries["comment"].str.lower()
    is_test = entries["split"] == TEST
    leaked = ~is_test & key.isin(set(key[is_test]))
    duplicate = entries.assign(_key=key).duplicated(subset=["split", "_key"])
    return leaked, duplicate & ~leaked


def remove_leaks(entries: pd.DataFrame) -> pd.DataFrame:
    """Drop train rows whose comment also appears in test, then duplicate comments per split."""
    leaked, duplicate = removal_masks(entries)
    return entries[~leaked & ~duplicate].reset_index(drop=True)
