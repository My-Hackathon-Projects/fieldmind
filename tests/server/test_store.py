import re
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from chdb.session import Session

from pipeline.data.load_chdb import load
from server import store as store_module
from server.settings import load_settings
from server.store import DATABASE, ENTRY_COLUMNS, Entry, FieldLogFullError, Store

MAX_FIELD_ENTRIES = load_settings({}).max_field_entries

LONG_REPORT_ROWS = 11

HOSTILE_TEXTS = [
    "it's a \"quoted\" entry",
    "back\\slash \\n and \\' escapes",
    "first line\nsecond line\r\nthird\ttabbed",
    "'); DROP TABLE fm.activity; -- SELECT * FROM system.tables",
    "{wellbore:String} 1997 Å ø 0.5",
]


def field_entry(text: str, wellbore: str = "NO 1/1-A") -> Entry:
    return Entry(id="field-1#1", wellbore=wellbore, date="2024-03-04", hours=1.25, text=text,
                 activity="drilling_trip", problem=True, problem_type="")

QUERY_START = re.compile(r"\s*(?:SELECT|INSERT)\b")
SELECT_LIST = re.compile(r"\s*SELECT\s+(.*?)\s+FROM\s", re.DOTALL)
TABLE_REFERENCE = "{database:Identifier}.{table:Identifier}"
# What FOLLOWING selects after the entry columns: the entry's row number within its report.
ROW_COLUMN = "toUInt32(substring(id, length(doc) + 2)) AS row"
QUERIES = {name: sql for name, sql in vars(store_module).items()
           if name.isupper() and isinstance(sql, str) and QUERY_START.match(sql)}
ENTRY_QUERIES = {name: sql for name, sql in QUERIES.items()
                 if (found := SELECT_LIST.match(sql)) and found.group(1).startswith("id,")}


def test_the_store_runs_every_query_it_defines() -> None:
    assert set(QUERIES) == {"WELLBORES", "SPLIT_ROWS", "ENTRIES", "SCHEMA_CHECK", "FOLLOWING",
                            "STATS", "INSERT", "BY_ID", "SPLIT_ENTRIES", "WELLBORE_ENTRIES"}
    assert set(ENTRY_QUERIES) == {"ENTRIES", "SCHEMA_CHECK", "FOLLOWING", "BY_ID",
                                  "SPLIT_ENTRIES", "WELLBORE_ENTRIES"}


@pytest.mark.parametrize("name", sorted(QUERIES))
def test_every_query_names_the_table_only_through_identifier_parameters(name: str) -> None:
    sql = QUERIES[name]
    assert TABLE_REFERENCE in sql
    assert f"{DATABASE}." not in sql
    assert store_module.ACTIVITY_TABLE not in sql


@pytest.mark.parametrize("name", sorted(ENTRY_QUERIES))
def test_every_entry_query_selects_the_entry_columns(name: str) -> None:
    found = SELECT_LIST.match(ENTRY_QUERIES[name])
    assert found is not None
    expected = f"{ENTRY_COLUMNS}, {ROW_COLUMN}" if name == "FOLLOWING" else ENTRY_COLUMNS
    assert " ".join(found.group(1).split()) == expected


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
        text="Stuck pipe at 1200 m, worked pipe free", activity="drilling_trip", problem=True,
        problem_type="stuck equipment", md_m=1200.0)


def test_entries_carry_the_logged_depth_or_none(store: Store) -> None:
    assert {entry.id: entry.md_m for entry in store.entries()} == {
        "A_2001_01_02#1": 1200.0, "A_2001_01_02#2": 1200.0, "A_2001_01_02#3": None,
        "B_2002_05_06#1": 800.0, "B_2002_05_06#2": None}


def test_only_problem_entries_carry_the_crews_problem_type(store: Store) -> None:
    assert {entry.id: entry.problem_type for entry in store.entries()} == {
        "A_2001_01_02#1": "", "A_2001_01_02#2": "stuck equipment", "A_2001_01_02#3": "",
        "B_2002_05_06#1": "stuck equipment", "B_2002_05_06#2": "operation failed"}


def ids(entries: list[Entry]) -> list[str]:
    return [entry.id for entry in entries]


def test_a_wellbores_entries_come_in_time_order_with_field_entries_at_the_start_of_their_day(
        store: Store) -> None:
    store.insert(replace(field_entry("Drilled ahead", wellbore="NO 2/2-B"), date="2002-05-05"))
    assert ids(store.wellbore_entries("NO 1/1-A")) == [
        "A_2001_01_02#1", "A_2001_01_02#2", "A_2001_01_02#3"]
    assert ids(store.wellbore_entries("NO 2/2-B")) == [
        "field-1#1", "B_2002_05_06#1", "B_2002_05_06#2"]
    assert store.wellbore_entries("NO 9/9-Z") == []


def test_following_gives_the_next_entries_of_the_same_report(store: Store) -> None:
    assert ids(store.following("A_2001_01_02#1", 2)) == ["A_2001_01_02#2", "A_2001_01_02#3"]
    assert ids(store.following("A_2001_01_02#2", 5)) == ["A_2001_01_02#3"]
    assert ids(store.following("B_2002_05_06#1", 1)) == ["B_2002_05_06#2"]
    assert store.following("A_2001_01_02#3", 2) == []
    assert store.following("A_2001_01_02#2", 1) == [
        e for e in store.entries() if e.id == "A_2001_01_02#3"]


def test_following_orders_rows_by_number_past_nine(activities: Path, tmp_path: Path) -> None:
    report = pd.read_parquet(activities).head(1).loc[[0] * LONG_REPORT_ROWS].reset_index(drop=True)
    report["t_start"] = [f"2001-01-01T{hour:02d}:00:00+01:00" for hour in report.index]
    report["comment"] = [f"step {hour}" for hour in report.index]
    report.to_parquet(tmp_path / "long.parquet")
    load(tmp_path / "long.parquet", tmp_path / "long.chdb")
    long = Store(tmp_path / "long.chdb", MAX_FIELD_ENTRIES)
    try:
        assert ids(long.following("A_2001_01_02#8", 3)) == [
            "A_2001_01_02#9", "A_2001_01_02#10", "A_2001_01_02#11"]
    finally:
        long.close()


def test_a_field_entry_has_no_following_entries(store: Store) -> None:
    store.insert(field_entry("Drilled ahead"))
    assert store.following("field-1#1", 2) == []


@pytest.mark.parametrize(("entry_id", "count", "message"), [
    ("A_2001_01_02", 1, "is not <report>#<row>"),
    ("A_2001_01_02#x", 1, "is not <report>#<row>"),
    ("#1", 1, "is not <report>#<row>"),
    ("A_2001_01_02#1", 0, "count must be at least 1"),
])
def test_following_rejects_a_malformed_id_or_count(store: Store, entry_id: str, count: int,
                                                   message: str) -> None:
    with pytest.raises(ValueError, match=message):
        store.following(entry_id, count)


def test_stats_sums_problem_hours_per_wellbore_and_label(store: Store) -> None:
    assert store.stats() == [
        {"wellbore": "NO 1/1-A", "label": "drilling_trip", "hours": 6.0, "entries": 1},
        {"wellbore": "NO 2/2-B", "label": "drilling_trip", "hours": 3.0, "entries": 1},
        {"wellbore": "NO 1/1-A", "label": "interruption_wait", "hours": 2.0, "entries": 1},
        {"wellbore": "NO 2/2-B", "label": "interruption_wait", "hours": 1.5, "entries": 1},
    ]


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


def test_a_store_built_before_problem_types_asks_for_a_rebuild(tmp_path: Path) -> None:
    path = tmp_path / "old.chdb"
    session = Session(str(path))
    session.query(f"CREATE DATABASE {DATABASE}")
    session.query(f"CREATE TABLE {DATABASE}.activity (id String, wellbore String, date Date, "
                  "hours Float64, comment String, label String, problem Bool) "
                  "ENGINE = MergeTree ORDER BY id")
    session.close()
    with pytest.raises(RuntimeError, match="run make db"):
        Store(path, MAX_FIELD_ENTRIES)


def test_opening_a_missing_store_names_the_path(tmp_path: Path) -> None:
    missing = tmp_path / "missing.chdb"
    with pytest.raises(FileNotFoundError, match=re.escape("missing.chdb")):
        Store(missing, MAX_FIELD_ENTRIES)
    assert not missing.exists()


def test_a_full_field_log_refuses_more_entries_and_writes_nothing(store_path: Path) -> None:
    store = Store(store_path, 1)
    try:
        store.require_room()
        store.insert(field_entry("Drilled ahead"))
        before = store.entries()

        with pytest.raises(FieldLogFullError):
            store.require_room()
        with pytest.raises(FieldLogFullError):
            store.insert(replace(field_entry("Drilled ahead again"), id="field-2#1"))
        assert store.entries() == before
    finally:
        store.close()


def test_field_entries_already_in_the_store_count_at_start_up(store_path: Path) -> None:
    first = Store(store_path, 2)
    try:
        first.insert(field_entry("Drilled ahead"))
    finally:
        first.close()

    reopened = Store(store_path, 1)
    try:
        with pytest.raises(FieldLogFullError):
            reopened.require_room()
    finally:
        reopened.close()


def test_an_entry_is_found_by_its_id_or_is_none(store: Store) -> None:
    entry = field_entry("Drilled ahead")
    assert store.entry(entry.id) is None
    store.insert(entry)
    assert store.entry(entry.id) == entry


def test_adding_an_entry_once_records_it_a_single_time(store: Store) -> None:
    first = field_entry("Drilled ahead")
    retry = replace(first, text="Drilled ahead again", activity="drilling_drill")

    assert store.add_once(first) == (first, True)
    assert store.add_once(retry) == (first, False)
    assert [e for e in store.entries() if e.id == first.id] == [first]


def test_adding_an_entry_once_for_an_unknown_wellbore_is_rejected(store: Store) -> None:
    before = store.entries()
    with pytest.raises(ValueError, match="NO 9/9-Z"):
        store.add_once(field_entry("Drilled ahead", wellbore="NO 9/9-Z"))
    assert store.entries() == before


def test_a_resent_entry_is_found_even_when_the_field_log_is_full(store_path: Path) -> None:
    store = Store(store_path, 1)
    try:
        first = field_entry("Drilled ahead")
        store.add_once(first)

        assert store.add_once(first) == (first, False)
        with pytest.raises(FieldLogFullError):
            store.add_once(replace(first, id="field-2#1"))
    finally:
        store.close()
