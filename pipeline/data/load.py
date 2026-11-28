"""Read the raw Volve daily drilling reports and turn them into one row per activity entry."""

from pathlib import Path
from typing import Any

import pandas as pd

ENTRY_COLUMNS = ["doc", "well", "wellbore", "t_start", "t_end", "md_raw", "phase", "code_raw",
                 "state", "state_detail", "comment"]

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


def read_reports(raw_dir: Path) -> pd.DataFrame:
    """One row per daily report, read from the local Parquet files (works offline)."""
    files = sorted(raw_dir.glob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"no Parquet files in {raw_dir}; download the dataset first")
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)


def explode_activities(reports: pd.DataFrame) -> pd.DataFrame:
    """One row per activity entry, with the report's identifiers on every row."""
    rows: list[dict[str, Any]] = []
    for doc, well, wellbore, activities in zip(
        reports["docName"], reports["nameWell"], reports["nameWellbore"], reports["activity"],
        strict=True,
    ):
        for activity in activities if activities is not None else []:
            fields = {ours: activity.get(theirs) for theirs, ours in ACTIVITY_FIELDS.items()}
            rows.append({"doc": doc, "well": well, "wellbore": wellbore, **fields})
    return pd.DataFrame(rows, columns=ENTRY_COLUMNS)
