from pathlib import Path

from pyarrow import Table

class ColumnChunkMetaData:
    path_in_schema: str
    total_uncompressed_size: int
    num_values: int

class RowGroupMetaData:
    num_columns: int
    total_byte_size: int
    def column(self, i: int) -> ColumnChunkMetaData: ...

class FileMetaData:
    num_rows: int
    num_row_groups: int
    def row_group(self, i: int) -> RowGroupMetaData: ...

def read_metadata(where: str | Path) -> FileMetaData: ...
def read_table(source: str | Path, columns: list[str] | None = None) -> Table: ...
