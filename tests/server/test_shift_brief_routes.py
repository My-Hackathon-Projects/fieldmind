from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from pipeline.digest import sha256_file
from server.api import Services
from server.app import create_app
from server.flags import FLAGS_NAME, flags_source, write_flags
from server.safety import MODEL_REASON, load_rules
from server.settings import load_settings
from server.store import Entry, Store
from tests.server.test_hidden import Unused

TOKEN = "brief-test-pairing-token-0123456789ab"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
A, B = "NO 1/1-A", "NO 2/2-B"
GGUF = b"GGUF problem model"
# The conftest reports: three entries of A, the first logged as ok, and two of B.
IDS = ["A_2001_01_02#1", "A_2001_01_02#2", "A_2001_01_02#3", "B_2002_05_06#1", "B_2002_05_06#2"]
CREW = [False, True, True, True, True]
FLAGS = pd.DataFrame({
    "id": IDS, "split": ["train", "train", "test", "train", "train"],
    "wellbore": [A, A, A, B, B], "date": ["2001-01-02"] * 3 + ["2002-05-06"] * 2,
    "crew_problem": CREW, "p_problem": [0.6, 0.0, 0.0, 0.0, 0.0],
    "reasons": [[MODEL_REASON], [], [], [], []], "terms": [[], [], [], [], []]})


@dataclass
class Brief:
    client: TestClient
    store: Store
    flags: Path
    model: Path
    reports: Path

    def get(self, wellbore: str) -> Any:
        response = self.client.get("/api/brief", params={"wellbore": wellbore}, headers=AUTH)
        assert response.status_code == 200, response.text
        return response.json()

    def write(self, frame: pd.DataFrame) -> None:
        source = flags_source(sha256_file(self.model), sha256_file(self.reports), load_rules())
        write_flags(frame, source, self.flags)


@pytest.fixture
def brief(tmp_path: Path, activities: Path, store_path: Path) -> Iterator[Brief]:
    models = tmp_path / "models"
    models.mkdir()
    model = models / "fm-problem-q8_0.gguf"
    model.write_bytes(GGUF)
    settings = replace(load_settings({"FM_TOKEN": TOKEN}), models_dir=models,
                       activity_model=models / "fm-activity-q8_0.gguf", problem_model=model,
                       data_dir=activities.parent)
    store = Store(store_path, settings.max_field_entries)
    unused = Unused()
    client = TestClient(create_app(Services(settings, store, unused, unused, unused, unused)))
    served = Brief(client, store, activities.parent / FLAGS_NAME, model, activities)
    served.write(FLAGS)
    yield served
    store.close()


def test_the_route_needs_the_pairing_token(brief: Brief) -> None:
    for headers in ({}, {"Authorization": "Bearer wrong-token"}):
        response = brief.client.get("/api/brief", params={"wellbore": A}, headers=headers)
        assert response.status_code == 401


@pytest.mark.parametrize("params", [{"wellbore": "NO 9/9-Z"}, {"wellbore": ""}, {}])
def test_an_unknown_or_missing_wellbore_is_refused(brief: Brief, params: dict[str, str]) -> None:
    response = brief.client.get("/api/brief", params=params, headers=AUTH)
    assert response.status_code == 422
    assert "NO 9/9-Z" not in response.text


def test_the_brief_lists_the_flagged_entries_the_hidden_problems_and_the_activity_mix(
        brief: Brief) -> None:
    body = brief.get(A)
    assert {key: body[key] for key in ("wellbore", "hours", "flags_ready", "message", "flagged",
                                       "hidden")} == {
        "wellbore": A, "hours": 12.0, "flags_ready": True, "message": "",
        "flagged": [1, 2, 3], "hidden": [1]}
    assert [(e["n"], e["id"], e["problem"], e["reason"]) for e in body["entries"]] == [
        (1, IDS[0], False, "model"), (2, IDS[1], True, None), (3, IDS[2], True, None)]
    assert body["activity_mix"] == [
        {"activity": "drilling_trip", "hours": 6.0, "cites": [2]},
        {"activity": "drilling_drill", "hours": 4.0, "cites": [1]},
        {"activity": "interruption_wait", "hours": 2.0, "cites": [3]}]
    assert [(s["section"], s["kind"], s["text"], s["cites"]) for s in body["sentences"]] == [
        ("window", "count", f"3 entries log 12 hours for {A} on 2001-01-02.", [1, 2, 3]),
        ("flagged", "count", "3 entries are flagged as a problem.", [1, 2, 3]),
        ("flagged", "count", "2 entries are logged as a problem.", [2, 3]),
        ("flagged", "quote", "Stuck pipe at 1200 m, worked pipe free", [2]),
        ("flagged", "quote", "Waited on weather, crane stopped by wind", [3]),
        ("hidden", "count", "FieldMind flags 1 entry logged as OK.", [1]),
        ("hidden", "quote", "Drilled 12 1/4in hole from 1000 m to 1200 m", [1]),
        ("activity", "count", "drilling trip: 6 hours in 1 entry.", [2]),
        ("activity", "count", "drilling drill: 4 hours in 1 entry.", [1]),
        ("activity", "count", "interruption wait: 2 hours in 1 entry.", [3])]
    assert body["spoken"] == " ".join(
        s["text"] if s["text"].endswith(".") else f"{s['text']}." for s in body["sentences"])


def test_without_the_flags_file_the_brief_says_why_and_keeps_the_logged_problems(
        brief: Brief) -> None:
    brief.flags.unlink()
    body = brief.get(A)
    assert body["flags_ready"] is False
    assert "make flags" in body["message"]
    assert (body["flagged"], body["hidden"]) == ([2, 3], [])
    assert [e["reason"] for e in body["entries"]] == [None, None, None]
    assert {s["section"] for s in body["sentences"]} == {"window", "flagged", "activity"}


def test_a_flag_that_no_longer_matches_its_entry_leaves_the_flags_out(brief: Brief) -> None:
    brief.write(FLAGS.assign(date=["2001-01-05", *FLAGS["date"][1:]]))
    body = brief.get(A)
    assert body["flags_ready"] is False
    assert body["hidden"] == []


def test_a_field_entry_logged_today_counts_with_its_stored_label(brief: Brief) -> None:
    today = datetime.now(UTC).astimezone().date().isoformat()
    brief.store.insert(Entry("field-0123#1", B, today, 0.0, "Kick, shut in the well",
                             "drilling_drill", problem=True, problem_type=""))
    body = brief.get(B)
    assert [(e["id"], e["reason"]) for e in body["entries"]] == [
        (IDS[3], None), (IDS[4], None), ("field-0123#1", None)]
    assert body["flagged"] == [1, 2, 3]
    assert body["sentences"][0]["text"] == (
        f"3 entries log 4.5 hours for {B} from 2002-05-06 to {today}.")
