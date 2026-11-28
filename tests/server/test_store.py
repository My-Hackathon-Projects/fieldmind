from dataclasses import replace
from pathlib import Path

import pytest

from pipeline.data.load_chdb import load
from server.store import Entry, Store

HOSTILE_TEXTS = [
    "it's a \"quoted\" entry",
    "back\\slash \\n and \\' escapes",
    "first line\nsecond line\r\nthird\ttabbed",
    "'); DROP TABLE fm.activity; -- SELECT * FROM system.tables",
    "{wellbore:String} 1997 Å ø 0.5",
]


def field_entry(text: str, wellbore: str = "NO 1/1-A") -> Entry:
    return Entry(id="field-1#1", wellbore=wellbore, date="2024-03-04", hours=1.25, text=text,
                 activity="drilling_trip", problem=True)


def test_load_counts_rows_per_split(activities: Path, tmp_path: Path) -> None:
    assert load(activities, tmp_path / "db.chdb") == {"test": 1, "train": 4}


def test_load_rebuilds_from_scratch(activities: Path, store_path: Path) -> None:
    assert load(activities, store_path) == {"test": 1, "train": 4}


def test_wellbores_are_sorted_and_distinct(store: Store) -> None:
    assert store.wellbores() == ["NO 1/1-A", "NO 2/2-B"]


def test_entries_carry_stable_ids_within_each_report(store: Store) -> None:
    entries = {entry.id: entry for entry in store.entries()}
    assert sorted(entries) == ["A_2001_01_02#1", "A_2001_01_02#2", "A_2001_01_02#3",
                               "B_2002_05_06#1", "B_2002_05_06#2"]
    assert entries["A_2001_01_02#2"] == Entry(
        id="A_2001_01_02#2", wellbore="NO 1/1-A", date="2001-01-02", hours=6.0,
        text="Stuck pipe at 1200 m, worked pipe free", activity="drilling_trip", problem=True)


def test_stats_sums_problem_hours_per_wellbore_and_label(store: Store) -> None:
    assert store.stats() == [
        {"wellbore": "NO 1/1-A", "label": "drilling_trip", "hours": 6.0, "entries": 1},
        {"wellbore": "NO 2/2-B", "label": "drilling_trip", "hours": 3.0, "entries": 1},
        {"wellbore": "NO 1/1-A", "label": "interruption_wait", "hours": 2.0, "entries": 1},
        {"wellbore": "NO 2/2-B", "label": "interruption_wait", "hours": 1.5, "entries": 1},
    ]


def test_stats_filters_by_a_known_wellbore(store: Store) -> None:
    assert [row["label"] for row in store.stats("NO 2/2-B")] == ["drilling_trip",
                                                                 "interruption_wait"]


def test_an_unknown_wellbore_filter_is_rejected(store: Store) -> None:
    with pytest.raises(ValueError, match="NO 9/9-Z' OR 1=1"):
        store.stats("NO 9/9-Z' OR 1=1")


def test_an_entry_for_an_unknown_wellbore_is_rejected(store: Store) -> None:
    before = store.entries()
    with pytest.raises(ValueError, match="NO 9/9-Z"):
        store.insert(field_entry("Drilled ahead", wellbore="NO 9/9-Z"))
    assert store.entries() == before


@pytest.mark.parametrize("text", HOSTILE_TEXTS)
def test_inserted_text_reads_back_verbatim(store: Store, text: str) -> None:
    entry = field_entry(text)
    store.insert(entry)
    assert [e for e in store.entries() if e.id == entry.id] == [entry]


def test_inserted_entries_reach_the_stats(store: Store) -> None:
    store.insert(field_entry("Stuck again"))
    assert store.stats()[0] == {"wellbore": "NO 1/1-A", "label": "drilling_trip",
                                "hours": 7.25, "entries": 2}


def test_inserts_leave_no_temporary_files(store: Store, tmp_path: Path,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(scratch))
    store.insert(field_entry("Drilled ahead"))
    with pytest.raises(RuntimeError, match="not-a-date"):
        store.insert(replace(field_entry("Drilled ahead"), date="not-a-date"))
    assert list(scratch.iterdir()) == []


def test_opening_a_missing_store_names_the_path(tmp_path: Path) -> None:
    missing = tmp_path / "missing.chdb"
    with pytest.raises(FileNotFoundError, match="missing.chdb"):
        Store(missing)
    assert not missing.exists()
