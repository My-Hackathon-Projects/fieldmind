from pathlib import Path

import pandas as pd
import pytest
from chdb.session import Session

from pipeline.data.load_chdb import NAMES, load
from server.store import query_rows

COLUMNS = ("doc", "wellbore", "t_start", "t_end", "comment", "md_m", "hours", "date", "label",
           "problem", "state_detail", "split")
ROWS = [
    ("A_2001_01_02", "NO 1/1-A", "2001-01-01T00:00:00+00:00", "2001-01-01T04:00:00+00:00",
     "Drilled ahead", 1200.0, 4.0, "2001-01-02", "drilling_drill", "ok", "success", "train"),
    ("A_2001_01_02", "NO 1/1-A", "2001-01-01T04:00:00+00:00", "2001-01-01T10:00:00+00:00",
     "Stuck pipe", 1200.0, 6.0, "2001-01-02", "drilling_trip", "problem", "Stuck Equipment",
     "train"),
    ("B_2002_05_06", "NO 2/2-B", "2002-05-05T08:00:00+00:00", "2002-05-05T11:00:00+00:00",
     "Waited on weather", None, 3.0, "2002-05-06", "interruption_wait", "problem", "success",
     "test"),
]
STORED = ("SELECT id, problem, problem_type FROM {database:Identifier}.{table:Identifier} "
          "ORDER BY id")


@pytest.fixture
def parquet(tmp_path: Path) -> Path:
    path = tmp_path / "activities.parquet"
    pd.DataFrame(ROWS, columns=list(COLUMNS)).to_parquet(path)
    return path


def stored(path: Path) -> list[dict[str, object]]:
    session = Session(str(path))
    try:
        return query_rows(session, STORED, NAMES)
    finally:
        session.close()


def test_load_counts_rows_per_split_and_rebuilds_from_scratch(parquet: Path,
                                                               tmp_path: Path) -> None:
    store = tmp_path / "db.chdb"
    assert load(parquet, store) == {"test": 1, "train": 2}
    assert load(parquet, store) == {"test": 1, "train": 2}


def test_entries_get_ids_per_report_and_a_problem_type_only_when_the_crew_named_one(
        parquet: Path, tmp_path: Path) -> None:
    store = tmp_path / "db.chdb"
    load(parquet, store)
    assert stored(store) == [
        {"id": "A_2001_01_02#1", "problem": False, "problem_type": ""},
        {"id": "A_2001_01_02#2", "problem": True, "problem_type": "stuck equipment"},
        {"id": "B_2002_05_06#1", "problem": True, "problem_type": ""}]


def test_a_missing_parquet_file_is_refused_with_the_command_that_makes_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="run make data first"):
        load(tmp_path / "absent.parquet", tmp_path / "db.chdb")
