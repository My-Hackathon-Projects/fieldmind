"""The chDB activity store: one session behind a lock, wellbores checked against an allow-list.

No request text is ever written into SQL. Wellbore filters must be in the allow-list read at
start-up and are bound as query parameters; new entries reach chDB through a JSONEachRow file
the server writes itself.
"""

import json
import tempfile
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from chdb.session import Session

DATABASE = "fm"
TABLE = f"{DATABASE}.activity"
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
    split LowCardinality(String)
) ENGINE = MergeTree ORDER BY (wellbore, t_start)
"""
WELLBORES = f"SELECT DISTINCT wellbore FROM {TABLE} ORDER BY wellbore"
ENTRIES = f"""
SELECT id, wellbore, toString(date) AS date, hours, comment, label, problem
FROM {TABLE} ORDER BY wellbore, t_start, id
"""
STATS = f"""
SELECT wellbore, label, sum(hours) AS hours, count() AS entries
FROM {TABLE} WHERE {{where}}
GROUP BY wellbore, label ORDER BY hours DESC, wellbore, label
"""
INSERT = f"INSERT INTO {TABLE} SELECT * FROM file({{path:String}}, JSONEachRow)"


@dataclass(frozen=True)
class Entry:
    id: str
    wellbore: str
    date: str
    hours: float
    text: str
    activity: str
    problem: bool


def query_rows(session: Session, sql: str,
               params: Mapping[str, object] | None = None) -> list[dict[str, Any]]:
    result = session.query(sql, "JSONEachRow", params=params).data()
    return [json.loads(line) for line in result.splitlines()]


class Store:
    def __init__(self, path: Path) -> None:
        if not path.exists():
            raise FileNotFoundError(f"no chDB store at {path}; run make db")
        self._lock = threading.Lock()
        self._session = Session(str(path))
        try:
            self._wellbores = [row["wellbore"] for row in query_rows(self._session, WELLBORES)]
        except RuntimeError as err:
            self._session.close()
            raise RuntimeError(f"cannot read {TABLE} from {path}; run make db") from err

    def close(self) -> None:
        with self._lock:
            self._session.close()

    def wellbores(self) -> list[str]:
        return list(self._wellbores)

    def require_wellbore(self, wellbore: str) -> str:
        if wellbore not in self._wellbores:
            raise ValueError(f"unknown wellbore {wellbore!r}")
        return wellbore

    def stats(self, wellbore: str | None = None) -> list[dict[str, Any]]:
        if wellbore is None:
            sql, params = STATS.format(where="problem"), None
        else:
            sql = STATS.format(where="problem AND wellbore = {wellbore:String}")
            params = {"wellbore": self.require_wellbore(wellbore)}
        with self._lock:
            rows = query_rows(self._session, sql, params)
        return [{"wellbore": row["wellbore"], "label": row["label"], "hours": float(row["hours"]),
                 "entries": int(row["entries"])} for row in rows]

    def entries(self) -> list[Entry]:
        with self._lock:
            rows = query_rows(self._session, ENTRIES)
        return [Entry(id=row["id"], wellbore=row["wellbore"], date=row["date"],
                      hours=float(row["hours"]), text=row["comment"], activity=row["label"],
                      problem=bool(row["problem"])) for row in rows]

    def insert(self, entry: Entry) -> None:
        row = {"id": entry.id, "doc": entry.id.partition(ID_SEPARATOR)[0],
               "wellbore": self.require_wellbore(entry.wellbore), "date": entry.date,
               "comment": entry.text, "hours": entry.hours, "label": entry.activity,
               "problem": entry.problem, "split": FIELD_SPLIT}
        with self._lock, tempfile.TemporaryDirectory(prefix="fm-insert-") as folder:
            path = Path(folder) / INSERT_FILE
            path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
            self._session.query(INSERT, params={"path": str(path)})
