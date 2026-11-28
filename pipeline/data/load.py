"""Read the raw Volve daily drilling reports and turn them into one row per activity entry."""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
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
    """Upper limits checked from file sizes and Parquet footers before any data is read, and the
    longest string accepted in a field that is read."""

    files: int
    total_bytes: int
    rows: int
    uncompressed_bytes: int
    column_bytes: int
    string_chars: int


# The Volve set is 1 file of 2,180,278 bytes holding 1,759 reports. Its footer counts 5,338,020
# bytes once uncompressed, 2,786,528 of them in the largest column (the comments), and its
# longest string read is a comment of 1,102 characters. Each limit is about 4 times.
VOLVE_BUDGET = ParquetBudget(files=4, total_bytes=9_000_000, rows=7_000,
                             uncompressed_bytes=22_000_000, column_bytes=12_000_000,
                             string_chars=4_500)


def column_bytes(metadata: pq.FileMetaData) -> dict[str, int]:
    """Uncompressed bytes of every column over all row groups, as the footer states them."""
    sizes: dict[str, int] = {}
    for group_index in range(metadata.num_row_groups):
        group = metadata.row_group(group_index)
        for column_index in range(group.num_columns):
            column = group.column(column_index)
            sizes[column.path_in_schema] = (sizes.get(column.path_in_schema, 0)
                                            + column.total_uncompressed_size)
    return sizes


def check_budget(files: list[Path], budget: ParquetBudget) -> None:
    if len(files) > budget.files:
        raise ValueError(f"{len(files)} Parquet files exceed the limit of {budget.files} files")
    total_bytes = sum(f.stat().st_size for f in files)
    if total_bytes > budget.total_bytes:
        raise ValueError(f"{total_bytes} Parquet bytes exceed the limit of "
                         f"{budget.total_bytes} bytes")
    rows = 0
    uncompressed = 0
    for f in files:
        metadata = pq.read_metadata(f)
        rows += metadata.num_rows
        uncompressed += sum(metadata.row_group(i).total_byte_size
                            for i in range(metadata.num_row_groups))
        if uncompressed > budget.uncompressed_bytes:
            raise ValueError(f"{f} brings the Parquet footers to {uncompressed} uncompressed "
                             f"bytes, over the limit of {budget.uncompressed_bytes} bytes")
        for column, size in column_bytes(metadata).items():
            if size > budget.column_bytes:
                raise ValueError(f"{f} column {column} holds {size} uncompressed bytes, over the "
                                 f"limit of {budget.column_bytes} bytes")
    if rows > budget.rows:
        raise ValueError(f"{rows} Parquet rows exceed the limit of {budget.rows} rows")


def longest_strings(name: str, values: pa.ChunkedArray) -> Iterator[tuple[str, int]]:
    """The longest string, in characters, of every text field inside values; a field of any
    other type is refused, so no field escapes the check."""
    kind = values.type
    if pa.types.is_list(kind) or pa.types.is_large_list(kind):
        yield from longest_strings(name, pc.list_flatten(values))
    elif pa.types.is_struct(kind):
        for index in range(kind.num_fields):
            yield from longest_strings(f"{name}.{kind.field(index).name}",
                                       pc.struct_field(values, index))
    elif pa.types.is_string(kind) or pa.types.is_large_string(kind):
        yield name, pc.max(pc.utf8_length(values)).as_py() or 0
    else:
        raise ValueError(f"{name} is of type {kind}, not text")


def read_report_file(path: Path, budget: ParquetBudget) -> pd.DataFrame:
    table = pq.read_table(path, columns=REPORT_COLUMNS)
    for column in REPORT_COLUMNS:
        for field, longest in longest_strings(column, table.column(column)):
            if longest > budget.string_chars:
                raise ValueError(f"{path} {field} holds a string of {longest} characters, over "
                                 f"the limit of {budget.string_chars} characters")
    return table.to_pandas()


def read_reports(raw_dir: Path, budget: ParquetBudget = VOLVE_BUDGET) -> pd.DataFrame:
    """One row per daily report, read from the local Parquet files (works offline)."""
    files = sorted(raw_dir.glob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"no Parquet files in {raw_dir}; download the dataset first")
    check_budget(files, budget)
    return pd.concat([read_report_file(f, budget) for f in files], ignore_index=True)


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
