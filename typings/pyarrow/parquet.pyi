from pathlib import Path

class FileMetaData:
    num_rows: int

def read_metadata(where: str | Path) -> FileMetaData: ...
