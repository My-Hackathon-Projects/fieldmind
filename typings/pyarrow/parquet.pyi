from pathlib import Path
from types import TracebackType

from pyarrow import Schema, Table

class ColumnChunkMetaData:
    path_in_schema: str
    total_uncompressed_size: int
    num_values: int

class RowGroupMetaData:
    num_columns: int
    total_byte_size: int
    def column(self, i: int) -> ColumnChunkMetaData: ...

class ParquetSchema:
    def to_arrow_schema(self) -> Schema: ...

class FileMetaData:
    num_rows: int
    schema: ParquetSchema
    num_row_groups: int
    def row_group(self, i: int) -> RowGroupMetaData: ...

def read_metadata(where: str | Path) -> FileMetaData: ...
def read_table(source: str | Path, columns: list[str] | None = None) -> Table: ...

class ParquetFile:
    metadata: FileMetaData
    num_row_groups: int
    def __init__(self, source: str | Path, read_dictionary: list[str] | None = None) -> None: ...
    def __enter__(self) -> ParquetFile: ...
    def __exit__(self, kind: type[BaseException] | None, value: BaseException | None,
                 traceback: TracebackType | None) -> None: ...
    def read_row_group(self, i: int, columns: list[str] | None = None) -> Table: ...
