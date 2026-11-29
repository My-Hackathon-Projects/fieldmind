"""The flags file: FieldMind's problem decision for every report entry, built by `make flags`.

One row per entry of data/activities.parquet, under the id the store gives it. The file also
records what the decision was computed from (the problem model's sha256, the reports file's
sha256, the threshold and the safety terms), so a reader can refuse it once any of them changes:
make data and make db renumber the entries of a changed report, so an old id can name another
entry.
"""

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import pandas as pd

from server.safety import MODEL_REASON, SAFETY_REASON, ProblemRules

FLAGS_NAME = "flags.parquet"
SOURCE_ATTR = "fieldmind_flags_source"
COLUMNS = ("id", "split", "wellbore", "date", "crew_problem", "p_problem", "reasons", "terms")


class Reason(StrEnum):
    """Why FieldMind flags an entry: the problem model, a safety term, or both."""

    MODEL = "model"
    TERM = "term"
    BOTH = "both"


@dataclass(frozen=True)
class FlagsSource:
    model_sha256: str
    reports_sha256: str
    threshold: float
    terms_sha256: str


class FlagsFileError(ValueError):
    """The flags file is missing a column or its source record."""


def terms_digest(terms_source: dict[str, Any]) -> str:
    canonical = json.dumps(terms_source, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def flags_source(model_sha256: str, reports_sha256: str, rules: ProblemRules) -> FlagsSource:
    return FlagsSource(model_sha256, reports_sha256, rules.threshold,
                       terms_digest(rules.terms_source))


def reason_of(reasons: list[str]) -> Reason | None:
    """The reason category of safety.decide's reasons, or None when nothing flags the entry."""
    model, term = MODEL_REASON in reasons, SAFETY_REASON in reasons
    if model and term:
        return Reason.BOTH
    if model:
        return Reason.MODEL
    return Reason.TERM if term else None


def _missing_columns(frame: pd.DataFrame, path: Path) -> None:
    missing = [column for column in COLUMNS if column not in frame.columns]
    if missing:
        raise FlagsFileError(f"{path} has no column {', '.join(missing)}")


def write_flags(frame: pd.DataFrame, source: FlagsSource, path: Path) -> None:
    """Write the file in one step, so a reader never sees half of it."""
    _missing_columns(frame, path)
    table = frame.loc[:, list(COLUMNS)].reset_index(drop=True)
    table.attrs = {SOURCE_ATTR: asdict(source)}
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    os.close(descriptor)
    partial = Path(name)
    try:
        table.to_parquet(partial, index=False)
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


def read_flags(path: Path) -> tuple[FlagsSource, pd.DataFrame]:
    frame = pd.read_parquet(path)
    _missing_columns(frame, path)
    recorded = frame.attrs.get(SOURCE_ATTR)
    unrecorded = FlagsFileError(f"{path} does not record what its flags were built from")
    if not isinstance(recorded, dict):
        raise unrecorded
    try:
        source = FlagsSource(**recorded)
    except TypeError as error:
        raise unrecorded from error
    return source, frame
