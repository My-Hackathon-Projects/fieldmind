import math

import pandas as pd

from pipeline.data.clean import clean_entries, depths_m, durations_h, normalize_text, report_dates


def test_normalize_text_collapses_whitespace_and_handles_missing() -> None:
    assert normalize_text("  POOH \n to   shoe ") == "POOH to shoe"
    assert normalize_text(None) == ""


def test_depth_sentinels_and_garbage_become_missing() -> None:
    depths = depths_m(pd.Series(["2840", "-999.25", "-999.99", "n/a", None]))
    assert depths.iloc[0] == 2840.0
    assert depths.iloc[1:].isna().all()


def test_durations_outside_a_day_are_missing() -> None:
    start = pd.Series(["2010-01-01T06:00:00+00:00"] * 3)
    end = pd.Series(["2010-01-01T07:30:00+00:00", "2010-01-01T05:00:00+00:00",
                     "2010-01-03T06:00:00+00:00"])
    hours = durations_h(start, end, max_hours=24.0)
    assert hours.iloc[0] == 1.5
    assert math.isnan(hours.iloc[1])
    assert math.isnan(hours.iloc[2])


def test_report_date_comes_from_the_document_name() -> None:
    dates = report_dates(pd.Series(["15_9_19_A_1997_07_25", "no_date_here"]))
    assert dates.iloc[0] == "1997-07-25"
    assert pd.isna(dates.iloc[1])


def test_clean_entries_drops_short_comments_and_fills_codes() -> None:
    raw = pd.DataFrame({
        "doc": ["W_2010_01_01"] * 3,
        "comment": ["ok", "  Drilled  ahead to 2840 m ", "Tripped out"],
        "md_raw": ["1", "2840", "-999.25"], "t_start": ["2010-01-01T00:00:00+00:00"] * 3,
        "t_end": ["2010-01-01T01:00:00+00:00"] * 3, "code_raw": ["a", None, "b"],
    })
    cleaned = clean_entries(raw, min_comment_chars=8, max_hours=24.0)
    assert list(cleaned["comment"]) == ["Drilled ahead to 2840 m", "Tripped out"]
    assert cleaned["code_raw"].iloc[0] == "unknown"
    assert cleaned["year"].iloc[0] == 2010
    assert "md_raw" not in cleaned.columns
