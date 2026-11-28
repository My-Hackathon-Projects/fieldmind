from dataclasses import replace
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

BUDGET = ParquetBudget(files=4, total_bytes=10**7, rows=1000, uncompressed_bytes=10**7,
                       column_bytes=10**7, string_chars=1000)
# Repetitive enough to compress to a few kilobytes, as a decompression bomb would.
BOMB_CHARS = 2 * 1024 * 1024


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
        read_reports(raw_dir, replace(BUDGET, total_bytes=size - 1))


def test_too_many_rows_are_refused(raw_dir: Path) -> None:
    with pytest.raises(ValueError, match="rows"):
        read_reports(raw_dir, replace(BUDGET, rows=23))


def test_a_report_with_too_many_activities_is_refused(reports: pd.DataFrame) -> None:
    with pytest.raises(ValueError, match="activities"):
        explode_activities(reports, max_activities=2)


def write_bomb(raw: Path, reports: pd.DataFrame) -> Path:
    path = raw / "bomb.parquet"
    reports.assign(nameWell="x" * BOMB_CHARS).to_parquet(path, index=False, compression="zstd")
    return path


def test_a_footer_over_the_uncompressed_budget_is_refused_naming_the_file(
        tmp_path: Path, reports: pd.DataFrame) -> None:
    path = write_bomb(tmp_path, reports)
    assert path.stat().st_size < BUDGET.total_bytes
    with pytest.raises(ValueError, match=f"{path}.* uncompressed bytes.* limit of 1000000 bytes"):
        read_reports(tmp_path, replace(BUDGET, uncompressed_bytes=10**6))


def test_a_column_over_the_column_budget_is_refused_naming_the_file_and_column(
        tmp_path: Path, reports: pd.DataFrame) -> None:
    path = write_bomb(tmp_path, reports)
    with pytest.raises(ValueError, match=f"{path} column nameWell .* limit of 1000000 bytes"):
        read_reports(tmp_path, replace(BUDGET, uncompressed_bytes=10**9, column_bytes=10**6))


def test_a_long_report_field_is_refused_naming_the_file_and_the_cap(
        tmp_path: Path, reports: pd.DataFrame) -> None:
    path = tmp_path / "all.parquet"
    reports.assign(nameWellbore="w" * (BUDGET.string_chars + 1)).to_parquet(path, index=False)
    with pytest.raises(ValueError, match=f"{path} nameWellbore .* limit of 1000 characters"):
        read_reports(tmp_path, BUDGET)


def test_a_long_activity_comment_is_refused(tmp_path: Path, reports: pd.DataFrame) -> None:
    activities = list(reports["activity"])
    activities[0] = [{**activities[0][0], "comments": "c" * (BUDGET.string_chars + 1)}]
    reports.assign(activity=activities).to_parquet(tmp_path / "all.parquet", index=False)
    with pytest.raises(ValueError, match="activity.comments .* limit of 1000 characters"):
        read_reports(tmp_path, BUDGET)


def test_strings_up_to_the_cap_are_read(tmp_path: Path, reports: pd.DataFrame) -> None:
    reports.assign(nameWellbore="w" * BUDGET.string_chars).to_parquet(
        tmp_path / "all.parquet", index=False)
    assert read_reports(tmp_path, BUDGET)["nameWellbore"].str.len().max() == BUDGET.string_chars
