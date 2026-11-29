from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from pipeline.data.load_chdb import load
from pipeline.digest import sha256_file
from server.api import Services
from server.app import create_app
from server.flags import FLAGS_NAME, SOURCE_ATTR, flags_source, write_flags
from server.hidden import FOLLOWING_SHOWN, MAX_PAGE_GROUPS
from server.prompts import Source
from server.question import Question
from server.safety import MODEL_REASON, SAFETY_REASON, ProblemRules, load_rules
from server.settings import load_settings
from server.store import Entry, Store

TOKEN = "hidden-test-pairing-token-0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
A, B = "NO 1/1-A", "NO 2/2-B"
COLUMNS = ("doc", "wellbore", "t_start", "t_end", "comment", "md_m", "hours", "date",
           "label", "problem", "state_detail", "split")
# (report, wellbore, date, comment, crew label, split, P(problem), reasons, terms)
PLAN: list[tuple[str, str, str, str, str, str, float, list[str], list[str]]] = [
    ("A_2001_01_02", A, "2001-01-02", "Drilled <b>12 1/4in</b> hole to 1200 m", "ok", "train",
     0.6, [MODEL_REASON], []),
    ("A_2001_01_02", A, "2001-01-02", "Losses 3 m3/hr while circulating", "ok", "train",
     0.8, [MODEL_REASON, SAFETY_REASON], ["losses"]),
    ("A_2001_01_02", A, "2001-01-02", "Pumped viscous pill", "ok", "train", 0.1, [], []),
    ("A_2001_01_02", A, "2001-01-02", "Stuck pipe, worked free", "problem", "train",
     0.9, [MODEL_REASON, SAFETY_REASON], ["stuck pipe", "worked pipe free"]),
    ("A_2001_01_02", A, "2001-01-02", "Circulated bottoms up", "ok", "train", 0.0, [], []),
    ("A_2001_01_03", A, "2001-01-03", "Tight hole, overpull 30 t", "ok", "train",
     0.1, [SAFETY_REASON], ["overpull"]),
    ("A_2001_01_03", A, "2001-01-03", "Reamed through", "ok", "train", 0.0, [], []),
    ("B_2002_05_06", B, "2002-05-06", "Flow check, well static", "ok", "test",
     0.3, [MODEL_REASON], []),
    ("B_2002_05_06", B, "2002-05-06", "Pulled out of hole", "ok", "test", 0.0, [], []),
]
GGUF = b"GGUF problem model"


def _activities() -> pd.DataFrame:
    rows = [(doc, wellbore, f"{day}T{n:02d}:00:00+00:00", f"{day}T{n + 1:02d}:00:00+00:00",
             comment, None, 1.0, day, "drilling_drill", crew, "success", split)
            for n, (doc, wellbore, day, comment, crew, split, *_) in enumerate(PLAN)]
    return pd.DataFrame(rows, columns=list(COLUMNS))


def _ids() -> list[str]:
    rows: dict[str, int] = {}
    ids = []
    for doc, *_ in PLAN:
        rows[doc] = rows.get(doc, 0) + 1
        ids.append(f"{doc}#{rows[doc]}")
    return ids


def flags_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "id": _ids(), "split": [row[5] for row in PLAN], "wellbore": [row[1] for row in PLAN],
        "date": [row[2] for row in PLAN], "crew_problem": [row[4] == "problem" for row in PLAN],
        "p_problem": [row[6] for row in PLAN], "reasons": [row[7] for row in PLAN],
        "terms": [row[8] for row in PLAN]})


class Unused:
    """The services this route never calls."""

    def similar(self, text: str, k: int,
                wellbore: str | None = None) -> list[tuple[Entry, float]]:
        raise AssertionError("not called")

    def ask(self, question: Question, k: int,
            wellbore: str | None = None) -> list[tuple[Entry, float]]:
        raise AssertionError("not called")

    def add(self, entry: Entry) -> None:
        raise AssertionError("not called")

    async def classify_activity(self, text: str, earlier: Sequence[str]) -> str:
        raise AssertionError("not called")

    async def problem_probability(self, text: str, earlier: Sequence[str]) -> float:
        raise AssertionError("not called")

    async def answer(self, question: str, entries: Sequence[Source]) -> str:
        raise AssertionError("not called")

    async def health(self) -> dict[str, bool]:
        return {}

    def transcribe(self, audio: bytes, suffix: str) -> Any:
        raise AssertionError("not called")

    def speak(self, text: str) -> bytes:
        raise AssertionError("not called")


@dataclass
class Hidden:
    client: TestClient
    model: Path
    flags: Path
    store: Store
    reports_sha256: str

    def get(self, **params: Any) -> Any:
        response = self.client.get("/api/hidden", params=params, headers=AUTH)
        assert response.status_code == 200, response.text
        return response.json()

    def write(self, frame: pd.DataFrame, rules: ProblemRules | None = None) -> None:
        """The flags file as make flags writes it from the reports the fixture started with."""
        source = flags_source(sha256_file(self.model), self.reports_sha256, rules or load_rules())
        write_flags(frame, source, self.flags)


def serve(tmp_path: Path, stored: pd.DataFrame | None = None) -> Hidden:
    """The app over the fixture reports; stored, when given, replaces them after make flags."""
    parquet, store_path = tmp_path / "activities.parquet", tmp_path / "fieldmind.chdb"
    _activities().to_parquet(parquet)
    reports_sha256 = sha256_file(parquet)
    if stored is not None:
        stored.to_parquet(parquet)
    load(parquet, store_path)
    models = tmp_path / "models"
    models.mkdir()
    model = models / "fm-problem-q8_0.gguf"
    model.write_bytes(GGUF)
    settings = replace(load_settings({"FM_TOKEN": TOKEN}), models_dir=models,
                       activity_model=models / "fm-activity-q8_0.gguf", problem_model=model,
                       data_dir=tmp_path)
    store = Store(store_path, settings.max_field_entries)
    unused = Unused()
    services = Services(settings, store, unused, unused, unused, unused)
    served = Hidden(TestClient(create_app(services)), model, tmp_path / FLAGS_NAME, store,
                    reports_sha256)
    served.write(flags_frame())
    return served


@pytest.fixture
def hidden(tmp_path: Path) -> Iterator[Hidden]:
    served = serve(tmp_path)
    yield served
    served.store.close()


def _ids_of(body: dict[str, Any]) -> list[list[str]]:
    return [[entry["id"] for entry in group["entries"]] for group in body["groups"]]


def test_the_route_needs_the_pairing_token(hidden: Hidden) -> None:
    for headers in ({}, {"Authorization": "Bearer wrong-token"}):
        assert hidden.client.get("/api/hidden", headers=headers).status_code == 401


@pytest.mark.parametrize("params", [{"wellbore": "NO 9/9-Z"}, {"reason": "crew"},
                                    {"offset": -1}, {"limit": 0},
                                    {"limit": MAX_PAGE_GROUPS + 1}, {"offset": "first"}])
def test_bad_filters_and_pages_are_refused(hidden: Hidden, params: dict[str, Any]) -> None:
    response = hidden.client.get("/api/hidden", params=params, headers=AUTH)
    assert response.status_code == 422


def test_ok_entries_that_fieldmind_flags_are_grouped_by_wellbore_and_date(hidden: Hidden) -> None:
    body = hidden.get()

    assert body["ready"] is True
    assert body["message"] == ""
    assert [(g["wellbore"], g["date"]) for g in body["groups"]] == [
        (A, "2001-01-02"), (A, "2001-01-03"), (B, "2002-05-06")]
    assert _ids_of(body) == [["A_2001_01_02#1", "A_2001_01_02#2"], ["A_2001_01_03#1"],
                             ["B_2002_05_06#1"]]
    assert (body["total_entries"], body["total_groups"], body["next_offset"]) == (4, 3, None)
    assert body["wellbores"] == [A, B]


def test_each_entry_carries_its_text_reason_confidence_terms_and_what_followed(
        hidden: Hidden) -> None:
    first, second = hidden.get()["groups"][0]["entries"]

    assert first["text"] == "Drilled <b>12 1/4in</b> hole to 1200 m"
    assert first["problem"] is False
    assert (first["reason"], first["confidence"], first["terms"]) == ("model", 0.6, [])
    assert (second["reason"], second["confidence"], second["terms"]) == ("both", 0.8, ["losses"])
    assert [after["id"] for after in first["following"]] == [
        f"A_2001_01_02#{n}" for n in range(2, 2 + FOLLOWING_SHOWN)]
    assert [after["text"] for after in second["following"]] == [
        "Pumped viscous pill", "Stuck pipe, worked free", "Circulated bottoms up"]


@pytest.mark.parametrize(("reason", "ids"), [
    ("model", [["A_2001_01_02#1"], ["B_2002_05_06#1"]]),
    ("term", [["A_2001_01_03#1"]]),
    ("both", [["A_2001_01_02#2"]]),
])
def test_the_reason_filter_keeps_only_that_reason(hidden: Hidden, reason: str,
                                                  ids: list[list[str]]) -> None:
    assert _ids_of(hidden.get(reason=reason)) == ids


def test_the_wellbore_filter_keeps_only_that_wellbore(hidden: Hidden) -> None:
    body = hidden.get(wellbore=B)
    assert _ids_of(body) == [["B_2002_05_06#1"]]
    assert body["wellbores"] == [A, B]


def test_pages_hold_whole_report_days(hidden: Hidden) -> None:
    first, last = hidden.get(limit=2), hidden.get(offset=2, limit=2)

    assert (_ids_of(first), first["next_offset"]) == (
        [["A_2001_01_02#1", "A_2001_01_02#2"], ["A_2001_01_03#1"]], 2)
    assert (_ids_of(last), last["next_offset"], last["offset"]) == (
        [["B_2002_05_06#1"]], None, 2)


def _not_ready(hidden: Hidden) -> str:
    body = hidden.get()
    assert (body["ready"], body["groups"], body["total_entries"]) == (False, [], 0)
    assert "make flags" in body["message"]
    assert "Traceback" not in body["message"]
    message: str = body["message"]
    return message


def test_a_missing_flags_file_names_make_flags(hidden: Hidden) -> None:
    hidden.flags.unlink()
    assert "not been built" in _not_ready(hidden)


def test_flags_built_for_another_problem_model_are_refused(hidden: Hidden) -> None:
    assert hidden.get()["ready"] is True
    hidden.model.write_bytes(GGUF + b" retrained")
    assert "another problem model" in _not_ready(hidden)


def test_flags_built_with_another_threshold_are_refused(hidden: Hidden) -> None:
    other = replace(load_rules(), threshold=load_rules().threshold / 2)
    hidden.write(flags_frame(), other)
    assert "threshold or safety term" in _not_ready(hidden)


def test_an_unreadable_flags_file_names_make_flags(hidden: Hidden) -> None:
    hidden.flags.write_bytes(b"not parquet")
    assert "cannot be read" in _not_ready(hidden)


def test_a_flags_file_without_its_source_record_names_make_flags(hidden: Hidden) -> None:
    flags_frame().to_parquet(hidden.flags)
    assert "cannot be read" in _not_ready(hidden)


def _write_raw(hidden: Hidden, frame: pd.DataFrame, source: dict[str, Any]) -> None:
    frame.attrs = {SOURCE_ATTR: source}
    frame.to_parquet(hidden.flags)


def test_a_flags_file_with_an_unknown_source_record_names_make_flags(hidden: Hidden) -> None:
    _write_raw(hidden, flags_frame(), {"built_by": "another tool"})
    assert "cannot be read" in _not_ready(hidden)


def test_a_flags_file_without_a_column_names_make_flags(hidden: Hidden) -> None:
    source = flags_source(sha256_file(hidden.model), hidden.reports_sha256, load_rules())
    _write_raw(hidden, flags_frame().drop(columns="terms"), asdict(source))
    assert "cannot be read" in _not_ready(hidden)


def test_a_missing_problem_model_names_make_flags(hidden: Hidden) -> None:
    assert hidden.get()["ready"] is True
    hidden.model.unlink()
    assert "problem model file is missing" in _not_ready(hidden)


def test_flags_that_name_entries_the_store_does_not_hold_are_refused(hidden: Hidden) -> None:
    moved = flags_frame().assign(id=lambda frame: frame["id"].str.replace("#", "#9"))
    hidden.write(moved)
    assert "stored reports" in _not_ready(hidden)


def test_a_rebuilt_flags_file_is_read_again(hidden: Hidden) -> None:
    assert hidden.get()["total_entries"] == 4
    every = flags_frame()
    hidden.write(every[every["wellbore"] == B])
    assert _ids_of(hidden.get()) == [["B_2002_05_06#1"]]


def _reworded() -> pd.DataFrame:
    """The first entry reworded so that FieldMind's decision on it stays the same."""
    reports = _activities()
    reports.loc[0, "comment"] = "Drilled 8 1/2in hole to 2000 m"
    return reports


@pytest.mark.parametrize("stored", [_activities().drop(index=0).reset_index(drop=True),
                                    _reworded()], ids=["renumbered", "reworded"])
def test_flags_built_from_reports_that_changed_since_are_refused(
        tmp_path: Path, stored: pd.DataFrame) -> None:
    changed = serve(tmp_path, stored=stored)
    try:
        assert "stored reports" in _not_ready(changed)
    finally:
        changed.store.close()


@pytest.mark.parametrize(("column", "value"), [("date", "2001-01-05"), ("wellbore", B),
                                                ("terms", ["kick"])])
def test_a_flag_that_disagrees_with_its_stored_entry_refuses_the_file(
        hidden: Hidden, column: str, value: Any) -> None:
    edited = flags_frame()
    edited[column] = edited[column].astype(object)
    edited.at[1, column] = value
    hidden.write(edited)
    assert "stored reports" in _not_ready(hidden)


def _without_separator(frame: pd.DataFrame) -> None:
    frame.loc[0, "id"] = "no-separator"


def _null_terms(frame: pd.DataFrame) -> None:
    frame["terms"] = [None, *frame["terms"][1:]]


def _null_reasons(frame: pd.DataFrame) -> None:
    frame["reasons"] = [None, *frame["reasons"][1:]]


def _no_probability(frame: pd.DataFrame) -> None:
    frame["p_problem"] = [None, *frame["p_problem"][1:]]


@pytest.mark.parametrize("damage", [_without_separator, _null_terms, _null_reasons,
                                    _no_probability])
def test_a_flags_file_with_malformed_rows_names_make_flags(hidden: Hidden, damage: Any) -> None:
    frame = flags_frame()
    damage(frame)
    hidden.write(frame)
    assert "cannot be read" in _not_ready(hidden)


def _edited(row: int, column: str, value: Any) -> pd.DataFrame:
    frame = flags_frame()
    frame[column] = [value if n == row else old for n, old in enumerate(frame[column])]
    return frame


@pytest.mark.parametrize(("row", "params"), [(2, {}), (8, {"limit": 1})],
                         ids=["on the page", "on a later page"])
def test_a_model_reason_below_the_threshold_refuses_the_file(
        hidden: Hidden, row: int, params: dict[str, Any]) -> None:
    assert PLAN[row][6] < load_rules().threshold
    hidden.write(_edited(row, "reasons", [MODEL_REASON]))
    body = hidden.get(**params)
    assert (body["ready"], body["groups"]) == (False, [])
    assert "make flags" in body["message"]


def test_terms_without_the_safety_reason_refuse_the_file(hidden: Hidden) -> None:
    hidden.write(_edited(8, "terms", ["kick"]))
    assert "cannot be read" in _not_ready(hidden)
