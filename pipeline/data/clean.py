"""Clean activity entries: text, depth, duration and report date."""

import pandas as pd

DOC_DATE = r"(\d{4})_(\d{2})_(\d{2})$"
SECONDS_PER_HOUR = 3600
HOURS_DECIMALS = 2


def normalize_text(text: object) -> str:
    return " ".join(str(text or "").split())


def report_dates(docs: pd.Series) -> pd.Series:
    """'15_9_19_A_1997_07_25' -> '1997-07-25'; missing when the name has no date suffix."""
    parts = docs.str.extract(DOC_DATE)
    dates = parts[0] + "-" + parts[1] + "-" + parts[2]
    return dates.where(parts.notna().all(axis=1))


def depths_m(raw: pd.Series) -> pd.Series:
    """Numeric measured depth; Volve uses negative sentinels such as -999.25 for missing."""
    depth = pd.to_numeric(raw, errors="coerce")
    return depth.where(depth >= 0)


def durations_h(start: pd.Series, end: pd.Series, max_hours: float) -> pd.Series:
    t0 = pd.to_datetime(start, errors="coerce", utc=True)
    t1 = pd.to_datetime(end, errors="coerce", utc=True)
    hours = ((t1 - t0).dt.total_seconds() / SECONDS_PER_HOUR).round(HOURS_DECIMALS)
    return hours.where((hours >= 0) & (hours <= max_hours))


def clean_entries(entries: pd.DataFrame, min_comment_chars: int, max_hours: float) -> pd.DataFrame:
    df = entries.copy()
    df["comment"] = df["comment"].map(normalize_text)
    df = df[df["comment"].str.len() >= min_comment_chars].copy()
    df["md_m"] = depths_m(df["md_raw"])
    df["hours"] = durations_h(df["t_start"], df["t_end"], max_hours)
    df["date"] = report_dates(df["doc"])
    df["year"] = pd.to_numeric(df["date"].str[:4], errors="coerce").astype("Int64")
    df["code_raw"] = df["code_raw"].fillna("unknown")
    return df.drop(columns=["md_raw"]).reset_index(drop=True)
