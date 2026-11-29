from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from pipeline.data.load_chdb import load
from server.api import Services
from server.app import create_app
from server.incident_summary import NO_CLOSE_MATCH, NOTHING_FOUND
from server.incidents import Incident, IncidentIndex
from server.prompts import Source
from server.retrieval import Retriever
from server.settings import load_settings
from server.store import Store
from server.voice.base import Transcript

TOKEN = "test-pairing-token-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SETTINGS = load_settings({"FM_TOKEN": TOKEN})
OVERPULL = "Overpull 25 t at 2840 m while pulling out, worked pipe free"
COLUMNS = ("doc", "wellbore", "t_start", "t_end", "comment", "md_m", "hours", "date",
           "label", "problem", "state_detail", "split")


def report(doc: str, split: str, comments: Sequence[tuple[str, bool]]) -> list[tuple[Any, ...]]:
    wellbore = f"NO {doc}"
    return [(doc, wellbore, f"2001-01-01T{hour:02d}:00:00+01:00",
             f"2001-01-01T{hour + 1:02d}:00:00+01:00", text, 1000.0 + hour, 1.0, "2001-01-02",
             "drilling_trip", "problem" if flagged else "ok",
             "stuck equipment" if flagged else "success", split)
            for hour, (text, flagged) in enumerate(comments)]


ROWS = [
    *report("TRAIN_A", "train", [("Drilled ahead", False), ("Overpull 40 t, pipe stuck", True),
                                 ("Jarred pipe free", False), ("Circulated bottoms up", False),
                                 ("Pulled out of hole", False), ("Laid down BHA", False)]),
    *report("TRAIN_B", "train", [("Tight hole, overpull 30 t while pulling out", True),
                                 ("Backreamed through tight spot", False)]),
    *report("TRAIN_C", "train", [("Pipe stuck while pulling out", True),
                                 ("Worked pipe free with overpull", False),
                                 ("Top drive failed", True)]),
    *report("TRAIN_D", "train", [("Overpull 25 t at 2840 m while pulling out", True),
                                 ("Pumped out of hole", False)]),
    *report("TEST_T", "test", [(OVERPULL, True), ("Worked pipe free, test well", False)]),
]


class FakeModels:
    """The incident route needs no model; any call would be counted here."""

    def __init__(self) -> None:
        self.calls = 0

    async def classify_activity(self, text: str, earlier: Sequence[str]) -> str:
        self.calls += 1
        return "drilling_trip"

    async def problem_probability(self, text: str, earlier: Sequence[str]) -> float:
        self.calls += 1
        return 1.0

    async def answer(self, question: str, entries: Sequence[Source]) -> str:
        self.calls += 1
        return ""

    async def health(self) -> dict[str, bool]:
        return {"activity": True, "problem": True, "answer": True}


class FakeVoice:
    def transcribe(self, audio: bytes, suffix: str) -> Transcript:
        return Transcript("", 0.0)

    def speak(self, text: str) -> bytes:
        return b""


class RecordingIndex(IncidentIndex):
    searched: list[str]

    def search(self, text: str, k: int,
               skip: Callable[[Incident], bool] | None = None) -> list[Incident]:
        self.searched.append(text)
        return super().search(text, k, skip)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    parquet, path = tmp_path / "activities.parquet", tmp_path / "fieldmind.chdb"
    pd.DataFrame(ROWS, columns=list(COLUMNS)).to_parquet(parquet)
    load(parquet, path)
    opened = Store(path, SETTINGS.max_field_entries)
    yield opened
    opened.close()


class Api:
    def __init__(self, store: Store, *, loaded: bool = True) -> None:
        self.models = FakeModels()
        self.index = RecordingIndex(store.training_entries())
        self.index.searched = []
        services = Services(SETTINGS, store, Retriever(store.entries()), self.models,
                            FakeVoice(), FakeVoice(), incidents=self.index if loaded else None)
        self.client = TestClient(create_app(services))

    def post(self, body: dict[str, Any], headers: dict[str, str] = AUTH) -> Any:
        return self.client.post("/api/incidents", json=body, headers=headers)


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-the-token"}])
def test_past_incidents_need_the_pairing_token(store: Store, headers: dict[str, str]) -> None:
    api = Api(store)

    response = api.post({"text": OVERPULL}, headers)

    assert response.status_code == 401
    assert api.index.searched == []


@pytest.mark.parametrize("body", [{"text": ""}, {"text": "   "}, {"text": "x" * 2001},
                                  {"text": 3}, {}])
def test_a_request_is_validated_before_any_search(store: Store, body: dict[str, Any]) -> None:
    api = Api(store)

    response = api.post(body)

    assert response.status_code == 422
    assert api.index.searched == []


def test_past_incidents_ask_no_model(store: Store) -> None:
    api = Api(store)

    assert api.post({"text": OVERPULL}).status_code == 200
    assert api.models.calls == 0


def test_three_past_incidents_come_with_what_followed_them_and_cited_entries(
        store: Store) -> None:
    response = Api(store).post({"text": "Overpull and pipe stuck"})

    assert response.status_code == 200
    body = response.json()
    assert len(body["incidents"]) == 3
    by_report = {incident["report"]: incident for incident in body["incidents"]}
    first = by_report["TRAIN_A"]
    assert (first["date"], first["wellbore"], first["md_m"]) == ("2001-01-02", "NO TRAIN_A",
                                                                 1001.0)
    assert [e["text"] for e in first["happened"]] == ["Overpull 40 t, pipe stuck"]
    assert [e["text"] for e in first["resolved"]] == [
        "Jarred pipe free", "Circulated bottoms up", "Pulled out of hole"]
    numbers = [e["n"] for incident in body["incidents"]
               for e in (*incident["happened"], *incident["resolved"])]
    assert numbers == list(range(1, len(numbers) + 1))


def test_what_followed_stops_at_the_next_problem_run(store: Store) -> None:
    body = Api(store).post({"text": "Pipe stuck while tripping"}).json()

    train_c = [i for i in body["incidents"] if i["happened"][0]["text"].startswith("Pipe stuck")]
    assert [e["text"] for e in train_c[0]["resolved"]] == ["Worked pipe free with overpull"]


def test_only_training_well_incidents_are_returned(store: Store) -> None:
    body = Api(store).post({"text": "Overpull at 2840 m, worked pipe free"}).json()

    assert body["incidents"]
    assert all(incident["report"].startswith("TRAIN_") for incident in body["incidents"])


def test_an_incident_from_the_entrys_own_report_is_never_returned(store: Store) -> None:
    body = Api(store).post({"text": "overpull 25 t at 2840 m   while pulling out"}).json()

    assert body["incidents"]
    assert "TRAIN_D" not in [incident["report"] for incident in body["incidents"]]


@pytest.mark.parametrize("text", ["Overpull 40 t, stuck", "The top drive failed again",
                                  "Overpull 25 t at 2840 m while pulling out"])
def test_found_incidents_are_never_claimed_as_a_match_only_offered_for_reference(
        store: Store, text: str) -> None:
    body = Api(store).post({"text": text}).json()

    assert body["incidents"]
    assert body["summary"] == NO_CLOSE_MATCH


def test_the_response_names_no_match_and_carries_no_score(store: Store) -> None:
    body = Api(store).post({"text": "The top drive failed again"}).json()

    assert set(body) == {"incidents", "summary", "ms"}
    assert {key for incident in body["incidents"] for key in incident} == {
        "report", "date", "wellbore", "md_m", "happened", "resolved"}


def test_no_similar_incident_says_none_was_found(store: Store) -> None:
    body = Api(store).post({"text": "Rigged up cement unit"}).json()

    assert body["incidents"] == []
    assert body["summary"] == NOTHING_FOUND


def test_a_server_without_past_incidents_says_so(store: Store) -> None:
    response = Api(store, loaded=False).post({"text": OVERPULL})

    assert response.status_code == 503
    assert response.json() == {"detail": "past incidents are not loaded on this server"}
