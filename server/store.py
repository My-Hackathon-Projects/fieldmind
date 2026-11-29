"""The chDB activity store: one session behind a lock, wellbores checked against an allow-list.

No request text is ever written into SQL: every query is a fixed string and values are bound as
query parameters. New entries, whose wellbore must be in the allow-list read at start-up, reach
chDB through a JSONEachRow file the server writes itself.
"""

import json
import tempfile
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from chdb.session import Session

from pipeline.data.split import TEST, TRAIN

DATABASE = "fm"
ACTIVITY_TABLE = "activity"
TABLE = f"{DATABASE}.{ACTIVITY_TABLE}"
FIELD_SPLIT = "field"
INSERT_FILE = "entry.jsonl"
ID_SEPARATOR = "#"
# Field entries carry a date but no clock time, so they sort at the start of their day.
SCHEMA = f"""
CREATE TABLE {TABLE} (
    id String,
    doc String,
    wellbore LowCardinality(String),
    date Date,
    t_start DateTime('UTC') DEFAULT toDateTime(date, 'UTC'),
    t_end DateTime('UTC') DEFAULT t_start,
    comment String,
    md_m Nullable(Float64),
    hours Float64,
    label LowCardinality(String),
    problem Bool,
    problem_type LowCardinality(String),
    split LowCardinality(String)
) ENGINE = MergeTree ORDER BY (wellbore, t_start)
"""
# Every query below names the table through chDB identifier parameters bound from TABLE_NAMES, and
# every query that reads entries selects exactly ENTRY_COLUMNS; a test holds them to both. They are
# fixed strings, so no query text is ever formatted.
TABLE_NAMES: Mapping[str, str] = MappingProxyType({"database": DATABASE, "table": ACTIVITY_TABLE})
ENTRY_COLUMNS = (
    "id, wellbore, toString(date) AS date, hours, comment, label, problem, problem_type, md_m")
WELLBORES = """
SELECT DISTINCT wellbore FROM {database:Identifier}.{table:Identifier} ORDER BY wellbore
"""
SPLIT_ROWS = """
SELECT count() AS rows FROM {database:Identifier}.{table:Identifier} WHERE split = {split:String}
"""
ENTRIES = """
SELECT id, wellbore, toString(date) AS date, hours, comment, label, problem, problem_type, md_m
FROM {database:Identifier}.{table:Identifier} ORDER BY wellbore, t_start, id
"""
SPLIT_ENTRIES = """
SELECT id, wellbore, toString(date) AS date, hours, comment, label, problem, problem_type, md_m
FROM {database:Identifier}.{table:Identifier} WHERE split = {split:String}
ORDER BY wellbore, t_start, id
"""
WELLBORE_ENTRIES = """
SELECT id, wellbore, toString(date) AS date, hours, comment, label, problem, problem_type, md_m
FROM {database:Identifier}.{table:Identifier} WHERE wellbore = {wellbore:String}
ORDER BY t_start, id
"""
# Reading no rows still fails on a store built before a column was added.
SCHEMA_CHECK = """
SELECT id, wellbore, toString(date) AS date, hours, comment, label, problem, problem_type, md_m
FROM {database:Identifier}.{table:Identifier} LIMIT 0
"""
FOLLOWING = """
SELECT id, wellbore, toString(date) AS date, hours, comment, label, problem, problem_type, md_m,
    toUInt32(substring(id, length(doc) + 2)) AS row
FROM {database:Identifier}.{table:Identifier} WHERE doc = {doc:String} AND row > {row:UInt32}
ORDER BY row LIMIT {count:UInt32}
"""
STATS = """
SELECT wellbore, label, sum(hours) AS hours, count() AS entries
FROM {database:Identifier}.{table:Identifier} WHERE problem
GROUP BY wellbore, label ORDER BY hours DESC, wellbore, label
"""
INSERT = """
INSERT INTO {database:Identifier}.{table:Identifier} SELECT * FROM file({path:String}, JSONEachRow)
"""
BY_ID = """
SELECT id, wellbore, toString(date) AS date, hours, comment, label, problem, problem_type, md_m
FROM {database:Identifier}.{table:Identifier} WHERE id = {id:String} LIMIT 1
"""


@dataclass(frozen=True)
class Entry:
    id: str
    wellbore: str
    date: str
    hours: float
    text: str
    activity: str
    problem: bool
    problem_type: str
    md_m: float | None = None


class FieldLogFullError(RuntimeError):
    """The store holds as many field entries as it may; nothing more is logged."""


def query_rows(session: Session, sql: str,
               params: Mapping[str, object] | None = None) -> list[dict[str, Any]]:
    result = session.query(sql, "JSONEachRow", params=params).data()
    return [json.loads(line) for line in result.splitlines()]


def split_id(entry_id: str) -> tuple[str, int]:
    """The report and the row number within it (from 1, in time order) of an entry id."""
    doc, _, number = entry_id.rpartition(ID_SEPARATOR)
    if not doc or not number.isdecimal():
        raise ValueError(f"entry id {entry_id!r} is not <report>{ID_SEPARATOR}<row>")
    return doc, int(number)


def _entry(row: Mapping[str, Any]) -> Entry:
    return Entry(id=row["id"], wellbore=row["wellbore"], date=row["date"],
                 hours=float(row["hours"]), text=row["comment"], activity=row["label"],
                 problem=bool(row["problem"]), problem_type=row["problem_type"],
                 md_m=None if row["md_m"] is None else float(row["md_m"]))


class Store:
    def __init__(self, path: Path, max_field_entries: int) -> None:
        if not path.exists():
            raise FileNotFoundError(f"no chDB store at {path}; run make db")
        self._path = path
        self._max_field_entries = max_field_entries
        self._lock = threading.Lock()
        self._session = Session(str(path))
        try:
            self._rows(SCHEMA_CHECK)
            self._wellbores = [row["wellbore"] for row in self._rows(WELLBORES)]
            [counted] = self._rows(SPLIT_ROWS, {"split": FIELD_SPLIT})
            self._field_entries = int(counted["rows"])
        except RuntimeError as err:
            self._session.close()
            raise RuntimeError(f"cannot read {TABLE} from {path}; run make db") from err

    def _rows(self, sql: str, params: Mapping[str, object] | None = None) -> list[dict[str, Any]]:
        return query_rows(self._session, sql, {**(params or {}), **TABLE_NAMES})

    def close(self) -> None:
        with self._lock:
            self._session.close()

    def wellbores(self) -> list[str]:
        return list(self._wellbores)

    def require_wellbore(self, wellbore: str) -> str:
        if wellbore not in self._wellbores:
            raise ValueError(f"unknown wellbore {wellbore!r}")
        return wellbore

    def require_room(self) -> None:
        """Raise FieldLogFullError when no more field entries may be logged; insert checks again."""
        if self._field_entries >= self._max_field_entries:
            raise FieldLogFullError(f"{self._path} holds {self._field_entries} field entries, the "
                               f"limit of {self._max_field_entries}; run make db to clear them")

    def stats(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._rows(STATS)
        return [{"wellbore": row["wellbore"], "label": row["label"], "hours": float(row["hours"]),
                 "entries": int(row["entries"])} for row in rows]

    def entries(self) -> list[Entry]:
        with self._lock:
            rows = self._rows(ENTRIES)
        return [_entry(row) for row in rows]

    def _split_entries(self, split: str) -> list[Entry]:
        with self._lock:
            rows = self._rows(SPLIT_ENTRIES, {"split": split})
        return [_entry(row) for row in rows]

    def wellbore_entries(self, wellbore: str) -> list[Entry]:
        """The wellbore's entries in time order; a field entry sorts at the start of its day."""
        with self._lock:
            rows = self._rows(WELLBORE_ENTRIES, {"wellbore": wellbore})
        return [_entry(row) for row in rows]

    def training_entries(self) -> list[Entry]:
        """The training-well report entries: never a test-well or a field entry."""
        return self._split_entries(TRAIN)

    def test_entries(self) -> list[Entry]:
        """The test-well report entries, for scoring only: never a field entry."""
        return self._split_entries(TEST)

    def following(self, entry_id: str, count: int) -> list[Entry]:
        """Up to count entries logged after this one in the same report, in time order."""
        if count < 1:
            raise ValueError(f"count must be at least 1, got {count}")
        doc, row = split_id(entry_id)
        params = {"doc": doc, "row": row, "count": count}
        with self._lock:
            rows = self._rows(FOLLOWING, params)
        return [_entry(row) for row in rows]

    def entry(self, entry_id: str) -> Entry | None:
        with self._lock:
            rows = self._rows(BY_ID, {"id": entry_id})
        return _entry(rows[0]) if rows else None

    def insert(self, entry: Entry) -> None:
        row = self._row(entry)
        with self._lock:
            self._write(row)

    def add_once(self, entry: Entry) -> tuple[Entry, bool]:
        """The entry stored under this id, and whether this call stored it: a retry of the same
        id finds the first one and records nothing, even once the field log is full."""
        row = self._row(entry)
        with self._lock:
            rows = self._rows(BY_ID, {"id": entry.id})
            if rows:
                return _entry(rows[0]), False
            self._write(row)
        return entry, True

    def _row(self, entry: Entry) -> dict[str, Any]:
        return {"id": entry.id, "doc": entry.id.partition(ID_SEPARATOR)[0],
                "wellbore": self.require_wellbore(entry.wellbore), "date": entry.date,
                "comment": entry.text, "hours": entry.hours, "label": entry.activity,
                "problem": entry.problem, "problem_type": entry.problem_type,
                "split": FIELD_SPLIT}

    def _write(self, row: dict[str, Any]) -> None:
        """Called with the lock held."""
        with tempfile.TemporaryDirectory(prefix="fm-insert-") as folder:
            self.require_room()
            path = Path(folder) / INSERT_FILE
            path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
            self._session.query(INSERT, params={"path": str(path), **TABLE_NAMES})
            self._field_entries += 1
