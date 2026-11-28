from typing import Any

import pandas as pd
from pyarrow import types as types

class DataType: ...

class Field:
    name: str

class StructType(DataType):
    num_fields: int
    def field(self, i: int) -> Field: ...

class Scalar:
    def as_py(self) -> Any: ...

class ChunkedArray:
    type: Any

class Table:
    def column(self, name: str) -> ChunkedArray: ...
    def to_pandas(self) -> pd.DataFrame: ...
