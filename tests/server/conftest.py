from collections.abc import Iterator
from pathlib import Path

import pandas as pd
import pytest

from pipeline.data.load_chdb import load
from server.settings import load_settings
from server.store import Store

MAX_FIELD_ENTRIES = load_settings({}).max_field_entries

COLUMNS = ("doc", "wellbore", "t_start", "t_end", "comment", "md_m", "hours", "date",
           "label", "problem", "state_detail", "split")
ROWS = [
    ("A_2001_01_02", "NO 1/1-A", "2001-01-01T00:00:00+01:00", "2001-01-01T04:00:00+01:00",
     "Drilled 12 1/4in hole from 1000 m to 1200 m", 1200.0, 4.0, "2001-01-02",
     "drilling_drill", "ok", "success", "train"),
    ("A_2001_01_02", "NO 1/1-A", "2001-01-01T04:00:00+01:00", "2001-01-01T10:00:00+01:00",
     "Stuck pipe at 1200 m, worked pipe free", 1200.0, 6.0, "2001-01-02",
     "drilling_trip", "problem", "Stuck Equipment", "train"),
    ("A_2001_01_02", "NO 1/1-A", "2001-01-01T10:00:00+01:00", "2001-01-01T12:00:00+01:00",
     "Waited on weather, crane stopped by wind", None, 2.0, "2001-01-02",
     "interruption_wait", "problem", "success", "test"),
    ("B_2002_05_06", "NO 2/2-B", "2002-05-05T08:00:00+02:00", "2002-05-05T11:00:00+02:00",
     "Stuck pipe while tripping out, jarred free", 800.0, 3.0, "2002-05-06",
     "drilling_trip", "problem", "stuck equipment", "train"),
    ("B_2002_05_06", "NO 2/2-B", "2002-05-05T11:00:00+02:00", "2002-05-05T12:30:00+02:00",
     "Waited on weather", None, 1.5, "2002-05-06", "interruption_wait", "problem",
     "operation failed", "train"),
]


@pytest.fixture
def activities(tmp_path: Path) -> Path:
    path = tmp_path / "activities.parquet"
    pd.DataFrame(ROWS, columns=list(COLUMNS)).to_parquet(path)
    return path


@pytest.fixture
def store_path(tmp_path: Path, activities: Path) -> Path:
    path = tmp_path / "fieldmind.chdb"
    load(activities, path)
    return path


@pytest.fixture
def store(store_path: Path) -> Iterator[Store]:
    opened = Store(store_path, MAX_FIELD_ENTRIES)
    yield opened
    opened.close()
