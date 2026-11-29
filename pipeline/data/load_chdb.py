"""Load data/activities.parquet into the chDB store the server reads, rebuilt from scratch.

Run: python -m pipeline.data.load_chdb   (or: make db)
Needs data/activities.parquet (make data). Writes settings.chdb_path and prints rows per split.
"""

from pathlib import Path

from chdb.session import Session

from pipeline.config import ACTIVITIES_NAME
from pipeline.data.labels import PROBLEM, SUCCESS
from server.settings import settings
from server.store import DATABASE, ID_SEPARATOR, SCHEMA, TABLE, query_rows

# server.store names the table with its database, as database.table.
TABLE_NAME = TABLE.removeprefix(f"{DATABASE}.")
NAMES = {"database": DATABASE, "table": TABLE_NAME}
DROP_DATABASE = "DROP DATABASE IF EXISTS {database:Identifier}"
CREATE_DATABASE = "CREATE DATABASE {database:Identifier}"
# _row_number is the row's position in the parquet file, which lists each report in time order.
# A problem flagged by a failed state keeps "success" as its detail, which names no problem type.
LOAD = """
INSERT INTO {database:Identifier}.{table:Identifier}
SELECT
    concat(doc, {separator:String},
           toString(row_number() OVER (PARTITION BY doc ORDER BY _row_number))) AS id,
    doc, wellbore, toDate(date) AS date,
    parseDateTimeBestEffort(t_start, 'UTC') AS t_start,
    parseDateTimeBestEffort(t_end, 'UTC') AS t_end,
    comment, md_m, hours, label, problem = {problem:String} AS is_problem,
    if(is_problem AND lower(ifNull(state_detail, '')) != {success:String},
       lower(ifNull(state_detail, '')), '') AS problem_type,
    split
FROM file({parquet:String}, Parquet)
"""
SPLIT_COUNTS = ("SELECT split, count() AS rows FROM {database:Identifier}.{table:Identifier} "
                "GROUP BY split ORDER BY split")

def load(parquet: Path, chdb_path: Path) -> dict[str, int]:
    if not parquet.exists():
        raise FileNotFoundError(f"{parquet} not found; run make data first")
    session = Session(str(chdb_path))
    try:
        session.query(DROP_DATABASE, params=NAMES)
        session.query(CREATE_DATABASE, params=NAMES)
        session.query(SCHEMA)
        session.query(LOAD, params={**NAMES, "parquet": str(parquet.resolve()), "problem": PROBLEM,
                                    "success": SUCCESS, "separator": ID_SEPARATOR})
        rows = query_rows(session, SPLIT_COUNTS, NAMES)
    finally:
        session.close()
    return {row["split"]: int(row["rows"]) for row in rows}


def main() -> None:
    counts = load(settings.data_dir / ACTIVITIES_NAME, settings.chdb_path)
    for split, rows in counts.items():
        print(f"{split}: {rows} rows")
    print(f"loaded {sum(counts.values())} rows into {TABLE} at {settings.chdb_path}")


if __name__ == "__main__":
    main()
