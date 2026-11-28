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
# Parquet names a nested column by its path, such as activity.list.element.comments.
PATH_SEPARATOR = "."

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
    longest string accepted in a field that is read.

    decoded_chars bounds the text a file can decode to: every value the footer counts in the
    columns read, at string_chars characters each. Dictionary encoding stores a repeated string
    once, so the uncompressed sizes alone do not bound it. text_chars bounds the text actually
    read, counted while it is still dictionary-encoded, before it is expanded.
    """

    files: int
    total_bytes: int
    rows: int
    uncompressed_bytes: int
    column_bytes: int
    string_chars: int
    decoded_chars: int
    text_chars: int


# The Volve set is 1 file of 2,180,278 bytes holding 1,759 reports. Its footer counts 5,338,020
# bytes once uncompressed, 2,786,528 of them in the largest column (the comments), and 192,925
# values in the columns read (868,162,500 characters at string_chars each). The text read is
# 4,905,065 characters, the longest string a comment of 1,102. Each limit is about 4 times.
VOLVE_BUDGET = ParquetBudget(files=4, total_bytes=9_000_000, rows=7_000,
                             uncompressed_bytes=22_000_000, column_bytes=12_000_000,
                             string_chars=4_500, decoded_chars=3_500_000_000,
                             text_chars=20_000_000)


@dataclass
class ColumnFooter:
    """What the footer states for one column over all row groups."""

    uncompressed_bytes: int = 0
    values: int = 0


def column_footers(metadata: pq.FileMetaData) -> dict[str, ColumnFooter]:
    columns: dict[str, ColumnFooter] = {}
    for group_index in range(metadata.num_row_groups):
        group = metadata.row_group(group_index)
        for column_index in range(group.num_columns):
            chunk = group.column(column_index)
            footer = columns.setdefault(chunk.path_in_schema, ColumnFooter())
            footer.uncompressed_bytes += chunk.total_uncompressed_size
            footer.values += chunk.num_values
    return columns


def check_columns(path: Path, metadata: pq.FileMetaData, budget: ParquetBudget) -> None:
    """Refuse a column the footer says is too large, or values that could decode past the
    budget. A column nested in a report (a field of its activities) holds one value per
    activity, so it may hold at most MAX_ACTIVITIES_PER_REPORT values for each report."""
    nested_limit = metadata.num_rows * MAX_ACTIVITIES_PER_REPORT
    values_read = 0
    for column, footer in column_footers(metadata).items():
        if footer.uncompressed_bytes > budget.column_bytes:
            raise ValueError(f"{path} column {column} holds {footer.uncompressed_bytes} "
                             f"uncompressed bytes, over the limit of {budget.column_bytes} bytes")
        top, *nested = column.split(PATH_SEPARATOR)
        if top not in REPORT_COLUMNS:
            continue
        if nested and footer.values > nested_limit:
            raise ValueError(f"{path} column {column} holds {footer.values} values, over the "
                             f"limit of {nested_limit} for {metadata.num_rows} reports of at "
                             f"most {MAX_ACTIVITIES_PER_REPORT} activities")
        values_read += footer.values
    decoded = values_read * budget.string_chars
    if decoded > budget.decoded_chars:
        raise ValueError(f"{path} brings the decoded text to at most {decoded} characters "
                         f"({values_read} values of up to {budget.string_chars}), over the limit "
                         f"of {budget.decoded_chars} characters")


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
        check_columns(f, metadata, budget)
    if rows > budget.rows:
        raise ValueError(f"{rows} Parquet rows exceed the limit of {budget.rows} rows")


@dataclass(frozen=True)
class TextField:
    """One text field of a row group: its longest string and all of its text, in characters."""

    name: str
    longest: int
    chars: int


def text_fields(name: str, values: pa.ChunkedArray) -> Iterator[TextField]:
    """Every text field inside values, measured without expanding a dictionary: each value's
    length is its dictionary entry's length. A field of any other type is refused, so no field
    escapes the check."""
    kind = values.type
    if pa.types.is_list(kind) or pa.types.is_large_list(kind):
        yield from text_fields(name, pc.list_flatten(values))
    elif pa.types.is_struct(kind):
        for index in range(kind.num_fields):
            yield from text_fields(f"{name}.{kind.field(index).name}",
                                   pc.struct_field(values, index))
    elif is_text(kind) or (pa.types.is_dictionary(kind) and is_text(kind.value_type)):
        longest = chars = 0
        for chunk in values.chunks:
            lengths = (pc.take(pc.utf8_length(chunk.dictionary), chunk.indices)
                       if pa.types.is_dictionary(kind) else pc.utf8_length(chunk))
            longest = max(longest, pc.max(lengths).as_py() or 0)
            chars += pc.sum(lengths).as_py() or 0
        yield TextField(name, longest, chars)
    else:
        raise ValueError(f"{name} is of type {kind}, not text")


def is_text(kind: pa.DataType) -> bool:
    return pa.types.is_string(kind) or pa.types.is_large_string(kind)


@dataclass(frozen=True)
class CheckedFile:
    """The report columns of one file with their text still dictionary-encoded, and the plain
    schema they expand to."""

    table: pa.Table
    plain: pa.Schema


def read_checked(path: Path, budget: ParquetBudget, chars_before: int) -> tuple[CheckedFile, int]:
    """The file read row group by row group with every text field kept dictionary-encoded, and
    the text read so far; refused at the first string over string_chars or once the text read
    passes text_chars."""
    chars = chars_before
    groups = []
    with pq.ParquetFile(path, read_dictionary=report_leaves(path)) as parquet:
        plain = parquet.metadata.schema.to_arrow_schema()
        for group_index in range(parquet.num_row_groups):
            group = parquet.read_row_group(group_index, columns=REPORT_COLUMNS)
            for column in REPORT_COLUMNS:
                for field in text_fields(column, group.column(column)):
                    if field.longest > budget.string_chars:
                        raise ValueError(f"{path} {field.name} holds a string of {field.longest} "
                                         f"characters, over the limit of {budget.string_chars} "
                                         "characters")
                    chars += field.chars
                    if chars > budget.text_chars:
                        raise ValueError(f"{path} brings the text read to {chars} characters, "
                                         f"over the limit of {budget.text_chars} characters")
            groups.append(group)
    table = pa.concat_tables(groups)
    return CheckedFile(table, pa.schema([plain.field(name) for name in table.column_names])), chars


def report_leaves(path: Path) -> list[str]:
    return [column for column in column_footers(pq.read_metadata(path))
            if column.split(PATH_SEPARATOR)[0] in REPORT_COLUMNS]


def expand_text(checked: CheckedFile) -> pd.DataFrame:
    return checked.table.cast(checked.plain).to_pandas()


def read_reports(raw_dir: Path, budget: ParquetBudget = VOLVE_BUDGET) -> pd.DataFrame:
    """One row per daily report, read from the local Parquet files (works offline). Every file is
    checked before any text is expanded."""
    files = sorted(raw_dir.glob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"no Parquet files in {raw_dir}; download the dataset first")
    check_budget(files, budget)
    checked = []
    chars = 0
    for f in files:
        read, chars = read_checked(f, budget, chars)
        checked.append(read)
    return pd.concat([expand_text(read) for read in checked], ignore_index=True)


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
