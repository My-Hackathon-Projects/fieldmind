from pathlib import Path

import pandas as pd
import pytest

from pipeline.data.load import (
    ENTRY_COLUMNS,
    REPORT_COLUMNS,
    ParquetBudget,
    explode_activities,
    read_reports,
)

BUDGET = ParquetBudget(files=4, total_bytes=10**7, rows=1000)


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


def test_only_the_report_columns_are_read(tmp_path: Path, reports: pd.DataFrame) -> None:
    reports.assign(fluid="large unused column").to_parquet(
        tmp_path / "all.parquet", index=False)
    assert list(read_reports(tmp_path).columns) == REPORT_COLUMNS


def test_too_many_files_are_refused(tmp_path: Path, reports: pd.DataFrame) -> None:
    for i in range(BUDGET.files + 1):
        reports.head(1).to_parquet(tmp_path / f"part-{i}.parquet", index=False)
    with pytest.raises(ValueError, match="files"):
        read_reports(tmp_path, BUDGET)


def test_too_many_bytes_are_refused(raw_dir: Path) -> None:
    size = sum(f.stat().st_size for f in raw_dir.glob("*.parquet"))
    with pytest.raises(ValueError, match="bytes"):
        read_reports(raw_dir, ParquetBudget(BUDGET.files, size - 1, BUDGET.rows))


def test_too_many_rows_are_refused(raw_dir: Path) -> None:
    with pytest.raises(ValueError, match="rows"):
        read_reports(raw_dir, ParquetBudget(BUDGET.files, BUDGET.total_bytes, 23))


def test_a_report_with_too_many_activities_is_refused(reports: pd.DataFrame) -> None:
    with pytest.raises(ValueError, match="activities"):
        explode_activities(reports, max_activities=2)
