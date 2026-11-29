from collections.abc import Sequence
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

class StructScalar(Scalar):
    def __getitem__(self, key: str) -> Scalar: ...

class Array:
    type: Any
    dictionary: Array
    indices: Array
    def sum(self) -> Scalar: ...

class ChunkedArray:
    type: Any
    chunks: list[Array]

class Schema:
    def field(self, name: str) -> Field: ...

class Table:
    column_names: list[str]
    def column(self, name: str) -> ChunkedArray: ...
    def cast(self, target_schema: Schema) -> Table: ...
    def to_pandas(self) -> pd.DataFrame: ...

def schema(fields: Sequence[Field]) -> Schema: ...
def concat_tables(tables: Sequence[Table]) -> Table: ...
