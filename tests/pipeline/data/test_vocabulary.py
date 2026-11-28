import json

import pandas as pd
import pytest

from pipeline.config import PrepareConfig
from pipeline.data.glossary import GLOSSARY_FILE
from pipeline.data.vocabulary import abbreviation_counts, is_abbreviation

ACTIVITIES = PrepareConfig().data_dir / "activities.parquet"
COVERAGE_SHARE = 0.005
# Units and plain words that the abbreviation rule also matches; they need no definition.
NOT_GLOSSARY_TERMS = {"m/hr", "m/hrs", "m/min", "l/min", "l/min/", "hr", "hrs", "lbs", "up/down"}


@pytest.mark.parametrize(("token", "expected"), [
    ("POOH", True), ("M/U", True), ("w/", True), ("csg", True), ("cmt", True),
    ("A", False), ("casing", False), ("Drilled", False), ("pipe", False),
])
def test_is_abbreviation(token: str, expected: bool) -> None:
    assert is_abbreviation(token) is expected


def test_counts_are_per_comment_and_skip_all_caps_comments() -> None:
    counts = abbreviation_counts([
        "RIH w/ BHA, RIH again", "POOH to shoe", "PULLED OUT OF HOLE WITH BHA"])
    assert counts == {"RIH": 1, "w/": 1, "BHA": 1, "POOH": 1}


@pytest.mark.skipif(not ACTIVITIES.exists(), reason="needs the local Volve data (make data)")
def test_glossary_covers_every_common_abbreviation() -> None:
    comments = pd.read_parquet(ACTIVITIES)["comment"]
    entries = json.loads(GLOSSARY_FILE.read_text())
    covered = {form.lower() for e in entries for form in [e["term"], *e["aliases"]]}
    threshold = COVERAGE_SHARE * len(comments)
    missing = {token: n for token, n in abbreviation_counts(comments).items()
               if n >= threshold and token.lower() not in covered | NOT_GLOSSARY_TERMS}
    assert not missing, f"add these to server/glossary.json: {missing}"
