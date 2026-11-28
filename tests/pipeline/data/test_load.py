from pathlib import Path

import pandas as pd
import pytest

from pipeline.data.load import ENTRY_COLUMNS, explode_activities, read_reports


def test_explode_gives_one_row_per_activity(reports: pd.DataFrame) -> None:
    entries = explode_activities(reports)
    assert len(entries) == sum(len(a) for a in reports["activity"])
    assert list(entries.columns) == ENTRY_COLUMNS


def test_reports_without_activities_add_no_rows(reports: pd.DataFrame) -> None:
    empty = reports[reports["activity"].map(len) == 0]
    assert len(empty) > 0
    assert explode_activities(empty).empty


def test_fields_are_mapped_and_report_ids_copied(reports: pd.DataFrame) -> None:
    first = explode_activities(reports.head(1)).iloc[0]
    assert first["well"] == "NO 1/1-A"
    assert first["code_raw"] == "drilling -- drill"
    assert first["md_raw"] == "1000"
    assert first["comment"].startswith("NO 1/1-A day 1")


def test_read_reports_reads_local_parquet(raw_dir: Path) -> None:
    assert len(read_reports(raw_dir)) == 24


def test_read_reports_fails_clearly_without_data(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no Parquet files"):
        read_reports(tmp_path)
