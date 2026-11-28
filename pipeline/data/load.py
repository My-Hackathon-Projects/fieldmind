"""Read the raw Volve daily drilling reports and turn them into one row per activity entry."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq

ENTRY_COLUMNS = ["doc", "well", "wellbore", "t_start", "t_end", "md_raw", "phase", "code_raw",
                 "state", "state_detail", "comment"]

REPORT_COLUMNS = ["docName", "nameWell", "nameWellbore", "activity"]
# The busiest Volve report has 49 activities; about 4 times that.
MAX_ACTIVITIES_PER_REPORT = 200

ACTIVITY_FIELDS = {
    "dTimStart": "t_start",
    "dTimEnd": "t_end",
    "md": "md_raw",
    "phase": "phase",
    "proprietaryCode": "code_raw",
    "state": "state",
    "stateDetailActivity": "state_detail",
    "comments": "comment",
}


@dataclass(frozen=True)
class ParquetBudget:
    """Upper limits checked from file sizes and Parquet footers before any data is read."""

    files: int
    total_bytes: int
    rows: int


# The Volve set is 1 file of 2,180,278 bytes holding 1,759 reports; each limit is about 4 times.
VOLVE_BUDGET = ParquetBudget(files=4, total_bytes=9_000_000, rows=7_000)


def check_budget(files: list[Path], budget: ParquetBudget) -> None:
    if len(files) > budget.files:
        raise ValueError(f"{len(files)} Parquet files exceed the limit of {budget.files} files")
    total_bytes = sum(f.stat().st_size for f in files)
    if total_bytes > budget.total_bytes:
        raise ValueError(f"{total_bytes} Parquet bytes exceed the limit of "
                         f"{budget.total_bytes} bytes")
    rows = sum(pq.read_metadata(f).num_rows for f in files)
    if rows > budget.rows:
        raise ValueError(f"{rows} Parquet rows exceed the limit of {budget.rows} rows")


def read_reports(raw_dir: Path, budget: ParquetBudget = VOLVE_BUDGET) -> pd.DataFrame:
    """One row per daily report, read from the local Parquet files (works offline)."""
    files = sorted(raw_dir.glob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"no Parquet files in {raw_dir}; download the dataset first")
    check_budget(files, budget)
    return pd.concat([pd.read_parquet(f, columns=REPORT_COLUMNS) for f in files],
                     ignore_index=True)


def explode_activities(reports: pd.DataFrame,
                       max_activities: int = MAX_ACTIVITIES_PER_REPORT) -> pd.DataFrame:
    """One row per activity entry, with the report's identifiers on every row."""
    rows: list[dict[str, Any]] = []
    for doc, well, wellbore, activities in zip(
        reports["docName"], reports["nameWell"], reports["nameWellbore"], reports["activity"],
        strict=True,
    ):
        activities = activities if activities is not None else []
        if len(activities) > max_activities:
            raise ValueError(f"report {doc} has {len(activities)} activities, over the limit "
                             f"of {max_activities} activities")
        for activity in activities:
            fields = {ours: activity.get(theirs) for theirs, ours in ACTIVITY_FIELDS.items()}
            rows.append({"doc": doc, "well": well, "wellbore": wellbore, **fields})
    return pd.DataFrame(rows, columns=ENTRY_COLUMNS)
