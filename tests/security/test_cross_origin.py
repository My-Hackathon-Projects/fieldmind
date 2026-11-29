"""The app adds no CORS headers, so a browser lets only pages from the app's own origin read its
answers; a page on another site cannot use a paired phone's token through the browser."""

from collections.abc import Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient

from server.api import Services
from server.app import create_app
from server.prompts import Source
from server.question import Question
from server.settings import load_settings
from server.store import Entry
from server.voice.base import Transcript

TOKEN = "cross-origin-test-token-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
OTHER_ORIGIN = "https://other-site.example"
WELLBORE = "NO 1/1-A"
CLASSIFY: dict[str, Any] = {"text": "Drilled 12 1/4 in hole to 1200 m", "earlier": [],
                            "wellbore": None}
WAV = b"RIFF\x00\x00\x00\x00WAVEfmt "
PREFLIGHT = {"Origin": OTHER_ORIGIN, "Access-Control-Request-Method": "POST",
             "Access-Control-Request-Headers": "authorization, content-type"}


class FakeStore:
    def wellbores(self) -> list[str]:
        return [WELLBORE]

    def require_wellbore(self, wellbore: str) -> str:
        return wellbore

    def require_room(self) -> None:
        pass

    def stats(self) -> list[dict[str, Any]]:
        return []

    def insert(self, entry: Entry) -> None:
        pass

    def entry(self, entry_id: str) -> Entry | None:
        return None

    def add_once(self, entry: Entry) -> tuple[Entry, bool]:
        return entry, True

    def following(self, entry_id: str, count: int) -> list[Entry]:
        return []

    def wellbore_entries(self, wellbore: str) -> list[Entry]:
        return []


class FakeRetriever:
    def similar(self, text: str, k: int,
                wellbore: str | None = None) -> list[tuple[Entry, float]]:
        return []

    def ask(self, question: Question, k: int,
            wellbore: str | None = None) -> list[tuple[Entry, float]]:
        return []

    def add(self, entry: Entry) -> None:
        pass


class FakeLlm:
    async def classify_activity(self, text: str, earlier: Sequence[str]) -> str:
        return "drilling_drill"

    async def problem_probability(self, text: str, earlier: Sequence[str]) -> float:
        return 0.0

    async def answer(self, question: str, entries: Sequence[Source]) -> str:
        return "The entries do not cover this."

    async def health(self) -> dict[str, bool]:
        return {"activity": True, "problem": True, "answer": True}


class FakeVoice:
    def transcribe(self, audio: bytes, suffix: str) -> Transcript:
        return Transcript("", 0.0)

    def speak(self, text: str) -> bytes:
        return WAV


@pytest.fixture
def client() -> TestClient:
    voice = FakeVoice()
    return TestClient(create_app(Services(load_settings({"FM_TOKEN": TOKEN}), FakeStore(),
                                          FakeRetriever(), FakeLlm(), voice, voice)))


@pytest.mark.parametrize(("method", "path", "headers", "body"), [
    ("GET", "/api/health", {"Origin": OTHER_ORIGIN}, None),
    ("GET", "/api/wellbores", {"Origin": OTHER_ORIGIN, **AUTH}, None),
    ("POST", "/api/classify", {"Origin": OTHER_ORIGIN, **AUTH}, CLASSIFY),
    ("OPTIONS", "/api/classify", PREFLIGHT, None),
    ("GET", "/", {"Origin": OTHER_ORIGIN}, None),
])
def test_a_request_from_another_origin_gets_no_cors_header(
        client: TestClient, method: str, path: str, headers: dict[str, str],
        body: dict[str, Any] | None) -> None:
    resp = client.request(method, path, headers=headers, json=body)

    granted = sorted(name for name in resp.headers if name.startswith("access-control-"))
    assert granted == [], f"{method} {path} answered {resp.status_code} with {granted}"


def test_a_preflight_from_another_origin_is_not_approved(client: TestClient) -> None:
    resp = client.options("/api/classify", headers=PREFLIGHT)

    assert not resp.is_success, resp.status_code
