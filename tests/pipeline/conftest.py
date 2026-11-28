from pathlib import Path
from typing import Any

import pandas as pd
import pytest


def activity(comment: str, code: str = "drilling -- drill", state: str = "ok",
             detail: str = "success", md: str = "1000", start: str = "2010-01-01T06:00:00+00:00",
             end: str = "2010-01-01T08:00:00+00:00") -> dict[str, Any]:
    return {"comments": comment, "proprietaryCode": code, "state": state,
            "stateDetailActivity": detail, "md": md, "phase": "drilling",
            "dTimStart": start, "dTimEnd": end}


def report(well: str, wellbore: str, date: str, activities: list[dict[str, Any]]) -> dict[str, Any]:
    return {"docName": f"{wellbore.replace(' ', '_').replace('/', '_')}_{date}",
            "nameWell": well, "nameWellbore": wellbore, "activity": activities}


CODES = ["drilling -- drill", "drilling -- trip", "drilling -- casing"]


def synthetic_reports() -> pd.DataFrame:
    rows = []
    plan = [("NO 1/1-A", "NO 1/1-A", "2010"), ("NO 1/1-B", "NO 1/1-B", "2011"),
            ("NO 1/1-C", "NO 1/1-C", "2014"), ("NO 1/1-C A", "NO 1/1-C T2", "2015")]
    for w, (well, wellbore, year) in enumerate(plan):
        for day in range(1, 6):
            acts = [activity(f"{well} day {day} step {i} {code}", code=code,
                             state="fail" if i == 0 and day == 1 else "ok",
                             detail="stuck equipment" if i == 1 and day == 2 else "success")
                    for i, code in enumerate(CODES)]
            rows.append(report(well, wellbore, f"{year}_01_{day:02d}", acts))
        rows.append(report(well, wellbore, f"{year}_02_0{w + 1}", []))
    return pd.DataFrame(rows)


@pytest.fixture
def reports() -> pd.DataFrame:
    return synthetic_reports()


@pytest.fixture
def raw_dir(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    synthetic_reports().to_parquet(raw / "all-00000-of-00001.parquet", index=False)
    return raw
