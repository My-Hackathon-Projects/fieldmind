import asyncio
import json
import logging
import stat
from collections.abc import MutableMapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute, APIRouter
from fastapi.testclient import TestClient

from pipeline.config import SAFETY_TERMS_FILE
from server.api import Services
from server.app import build_app, create_app
from server.llm import ModelError, ModelUnavailableError
from server.prompts import Source, load_prompts
from server.question import Question
from server.safety import MODEL_REASON, SAFETY_REASON, load_threshold
from server.settings import Settings, load_settings
from server.store import Entry, FieldLogFullError
from server.voice.base import Transcript, UnusableRecordingError, VoiceError

TOKEN = "test-pairing-token-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SETTINGS = load_settings({"FM_TOKEN": TOKEN})
WELLBORES = ["NO 1/1-A", "NO 2/2-B"]
WAV = b"RIFF\x00\x00\x00\x00WAVEfmt "
ENTRIES = [
    Entry(f"A_2001_01_02#{n}", WELLBORES[0], "2001-01-02", float(n), f"Lost circulation {n}",
          "drilling_drill", problem=n % 2 == 0,
          problem_type="circulation loss" if n % 2 == 0 else "")
    for n in range(1, 7)]
NEXT = [Entry(f"B_2002_05_06#{n}", WELLBORES[1], "2002-05-06", 1.0, f"Pumped LCM pill {n}",
              "drilling_drill", problem=False, problem_type="") for n in range(1, 4)]
STATS = [{"wellbore": WELLBORES[0], "label": "drilling_trip", "hours": 6.0, "entries": 2}]
CLASSIFY = {"text": "Lost circulation at 1200 m", "earlier": ["Drilled to 1200 m"],
            "wellbore": WELLBORES[0]}
ASK = {"question": "When did we lose circulation before?", "wellbore": None}
TTS = {"text": "Circulation was lost twice."}
FIELD_LOG_PATH = "/Users/operator/data/fieldmind.chdb"
SERVER_LEAK = "/Users/operator/models/fm-problem.gguf: Traceback (most recent call last)"


CLIENT_ID = "0123456789abcdef0123456789abcdef"
RIG_TIME = timezone(timedelta(hours=1))


def logged(ago: timedelta) -> datetime:
    return (datetime.now(UTC) - ago).astimezone(RIG_TIME)


FIELD_ENTRY: dict[str, Any] = {
    "id": CLIENT_ID, "wellbore": WELLBORES[0], "text": "Lost circulation at 1200 m",
    "earlier": ["Drilled to 1200 m"], "logged_at": logged(timedelta(hours=1)).isoformat()}


def entry_json(entry: Entry) -> dict[str, Any]:
    return {"id": entry.id, "wellbore": entry.wellbore, "date": entry.date,
            "hours": entry.hours, "text": entry.text, "activity": entry.activity,
            "problem": entry.problem, "problem_type": entry.problem_type}


class FakeStore:
    def __init__(self) -> None:
        self.inserted: list[Entry] = []
        self.followed: list[tuple[str, int]] = []
        self.full = False

    def wellbores(self) -> list[str]:
        return list(WELLBORES)

    def require_wellbore(self, wellbore: str) -> str:
        if wellbore not in WELLBORES:
            raise ValueError(f"unknown wellbore {wellbore!r}")
        return wellbore

    def stats(self) -> list[dict[str, Any]]:
        return STATS

    def require_room(self) -> None:
        if self.full:
            raise FieldLogFullError(f"{FIELD_LOG_PATH} holds its limit of field entries")

    def insert(self, entry: Entry) -> None:
        self.require_room()
        self.inserted.append(entry)

    def following(self, entry_id: str, count: int) -> list[Entry]:
        self.followed.append((entry_id, count))
        return NEXT[:count]

    def wellbore_entries(self, wellbore: str) -> list[Entry]:
        return [entry for entry in ENTRIES if entry.wellbore == wellbore]

    def entry(self, entry_id: str) -> Entry | None:
        return next((entry for entry in self.inserted if entry.id == entry_id), None)

    def add_once(self, entry: Entry) -> tuple[Entry, bool]:
        stored = [known for known in self.inserted if known.id == entry.id]
        if stored:
            return stored[0], False
        self.require_room()
        self.inserted.append(entry)
        return entry, True


class FakeRetriever:
    def __init__(self) -> None:
        self.added: list[Entry] = []
        self.searches: list[tuple[str, int, str | None]] = []
        self.asked: list[tuple[Question, int, str | None]] = []

    def similar(self, text: str, k: int,
                wellbore: str | None = None) -> list[tuple[Entry, float]]:
        self.searches.append((text, k, wellbore))
        return [(entry, 1.0 / n) for n, entry in enumerate(ENTRIES[:k], start=1)]

    def ask(self, question: Question, k: int,
            wellbore: str | None = None) -> list[tuple[Entry, float]]:
        self.asked.append((question, k, wellbore))
        return [(entry, 1.0 / n) for n, entry in enumerate(ENTRIES[:k], start=1)]

    def add(self, entry: Entry) -> None:
        self.added.append(entry)


class FakeLlm:
    def __init__(self, error: Exception | None = None,
                 health: dict[str, bool] | None = None, p_problem: float = 0.9) -> None:
        self.error = error
        self.p_problem = p_problem
        self.servers = health or {"activity": True, "problem": True, "answer": True}
        self.sources: list[Source] = []
        self.calls = 0

    def _check(self) -> None:
        self.calls += 1
        if self.error is not None:
            raise self.error

    async def classify_activity(self, text: str, earlier: Sequence[str]) -> str:
        self._check()
        return "drilling_trip"

    async def problem_probability(self, text: str, earlier: Sequence[str]) -> float:
        self._check()
        return self.p_problem

    async def answer(self, question: str, entries: Sequence[Source]) -> str:
        self._check()
        self.sources = list(entries)
        return "Circulation was lost [1][2]."

    async def health(self) -> dict[str, bool]:
        return self.servers


class FakeVoice:
    def __init__(self, error: VoiceError | None = None) -> None:
        self.error = error
        self.heard: list[tuple[bytes, str]] = []

    def transcribe(self, audio: bytes, suffix: str) -> Transcript:
        if self.error is not None:
            raise self.error
        self.heard.append((audio, suffix))
        return Transcript("pulled out of hole", 12.0)

    def speak(self, text: str) -> bytes:
        if self.error is not None:
            raise self.error
        return WAV


class Api:
    def __init__(self, llm: FakeLlm | None = None, voice: FakeVoice | None = None,
                 settings: Settings = SETTINGS) -> None:
        self.store = FakeStore()
        self.retriever = FakeRetriever()
        self.llm = llm or FakeLlm()
        self.voice = voice or FakeVoice()
        self.settings = settings
        self.client = TestClient(create_app(Services(settings, self.store, self.retriever,
                                                     self.llm, self.voice, self.voice)))


@pytest.fixture
def api() -> Api:
    return Api()


def asgi_scope(method: str, path: str, headers: list[tuple[bytes, bytes]]) -> dict[str, Any]:
    """A request scope sent straight to the app, so the path reaches it exactly as written."""
    return {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
            "root_path": "", "query_string": b"", "server": ("testserver", 80),
            "client": ("testclient", 50000), "headers": headers}


def upload(name: str = "speech.wav", content_type: str = "audio/wav",
           audio: bytes = WAV) -> dict[str, tuple[str, bytes, str]]:
    return {"audio": (name, audio, content_type)}


PROTECTED: list[tuple[str, str, dict[str, Any]]] = [
    ("GET", "/api/wellbores", {}),
    ("GET", "/api/stats", {}),
    ("POST", "/api/classify", {"json": CLASSIFY}),
    ("POST", "/api/ask", {"json": ASK}),
    ("POST", "/api/tts", {"json": TTS}),
    ("POST", "/api/stt", {"files": upload()}),
    ("POST", "/api/entries", {"json": FIELD_ENTRY}),
]


@pytest.mark.parametrize(("method", "path", "body"), PROTECTED)
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong-token"},
                                     {"Authorization": TOKEN},
                                     {"Authorization": f"Basic {TOKEN}"}])
def test_protected_routes_need_the_pairing_token(api: Api, method: str, path: str,
                                                 body: dict[str, Any],
                                                 headers: dict[str, str]) -> None:
    resp = api.client.request(method, path, headers=headers, **body)

    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"
    assert api.llm.calls == 0
    assert api.voice.heard == []
    assert api.store.inserted == []


@pytest.mark.parametrize(("method", "path", "body"), PROTECTED)
def test_protected_routes_answer_with_the_token(api: Api, method: str, path: str,
                                                body: dict[str, Any]) -> None:
    assert api.client.request(method, path, headers=AUTH, **body).status_code == 200


def test_health_needs_no_token_and_names_the_servers_and_voice() -> None:
    down = {"activity": True, "problem": False, "answer": True}

    assert Api().client.get("/api/health").json() == {
        "ok": True, "servers": {"activity": True, "problem": True, "answer": True},
        "voice": "local"}
    assert Api(FakeLlm(health=down)).client.get("/api/health").json() == {
        "ok": False, "servers": down, "voice": "local"}


def test_wellbores_and_stats_have_the_contract_shape(api: Api) -> None:
    assert api.client.get("/api/wellbores", headers=AUTH).json() == {"wellbores": WELLBORES}
    assert api.client.get("/api/stats", headers=AUTH).json() == {"rows": STATS}


def test_classify_returns_labels_and_similar_entries_and_logs_the_entry(api: Api) -> None:
    body = api.client.post("/api/classify", headers=AUTH, json=CLASSIFY).json()

    assert body["activity"] == "drilling_trip"
    assert body["problem"] is True
    assert body["ms"] >= 0
    assert body["similar"] == [entry_json(entry) for entry in ENTRIES[:3]]
    assert api.retriever.searches == [(CLASSIFY["text"], 3, WELLBORES[0])]
    assert api.store.inserted == api.retriever.added
    [stored] = api.store.inserted
    assert (stored.wellbore, stored.text, stored.activity, stored.problem) == (
        WELLBORES[0], CLASSIFY["text"], "drilling_trip", True)
    assert stored.id.startswith("field-")
    assert stored.id.endswith("#1")


def test_classify_says_why_an_entry_is_a_problem_with_the_model_confidence(api: Api) -> None:
    body = api.client.post("/api/classify", headers=AUTH, json=CLASSIFY).json()

    assert body["problem_confidence"] == pytest.approx(0.9)
    assert body["problem_reasons"] == [MODEL_REASON, SAFETY_REASON]
    assert body["safety_terms"] == ["lost circulation"]


def test_a_safety_term_flags_and_logs_an_entry_the_model_calls_ok() -> None:
    api = Api(FakeLlm(p_problem=0.01))

    body = api.client.post("/api/classify", headers=AUTH, json=CLASSIFY).json()

    assert (body["problem"], body["problem_reasons"]) == (True, [SAFETY_REASON])
    assert api.store.inserted[0].problem is True


def test_an_entry_below_the_threshold_without_safety_terms_is_ok() -> None:
    api = Api(FakeLlm(p_problem=load_threshold() / 2))
    routine = {**CLASSIFY, "text": "Drilled 12 1/4in hole to 1200 m"}

    body = api.client.post("/api/classify", headers=AUTH, json=routine).json()

    assert (body["problem"], body["problem_reasons"], body["safety_terms"]) == (False, [], [])
    assert api.store.inserted[0].problem is False


def test_classify_without_a_wellbore_searches_everything_and_logs_nothing(api: Api) -> None:
    resp = api.client.post("/api/classify", headers=AUTH, json={**CLASSIFY, "wellbore": None})

    assert resp.status_code == 200
    assert api.retriever.searches == [(CLASSIFY["text"], 3, None)]
    assert api.store.inserted == []
    assert api.retriever.added == []


def test_a_full_field_log_is_507_before_any_model_runs(api: Api) -> None:
    api.store.full = True

    resp = api.client.post("/api/classify", headers=AUTH, json=CLASSIFY)
    unlogged = api.client.post("/api/classify", headers=AUTH, json={**CLASSIFY, "wellbore": None})

    assert resp.status_code == 507
    assert resp.json() == {"detail": "the field log is full; clear it with make db on the laptop"}
    assert unlogged.status_code == 200
    assert api.llm.calls == 2
    assert api.store.inserted == []
    assert api.retriever.added == []


def test_two_classified_entries_get_different_ids(api: Api) -> None:
    for _ in range(2):
        api.client.post("/api/classify", headers=AUTH, json=CLASSIFY)

    assert len({entry.id for entry in api.store.inserted}) == 2


def test_ask_numbers_the_sources_in_the_order_the_model_saw_them(api: Api) -> None:
    body = api.client.post("/api/ask", headers=AUTH, json=ASK).json()

    assert body["answer"] == "Circulation was lost [1][2]."
    assert body["ms"] >= 0
    assert body["sources"] == [{**entry_json(entry), "n": n}
                               for n, entry in enumerate(ENTRIES[:5], start=1)]
    assert [source.entry for source in api.llm.sources] == ENTRIES[:5]
    assert [(q.question, k, w) for q, k, w in api.retriever.asked] == [(ASK["question"], 5, None)]


def test_ask_shows_the_model_what_followed_each_problem_source_under_its_number(api: Api) -> None:
    body = api.client.post("/api/ask", headers=AUTH, json=ASK).json()

    problems = [entry.id for entry in ENTRIES[:5] if entry.problem]
    assert api.store.followed == [(entry_id, 2) for entry_id in problems]
    assert [list(source.following) for source in api.llm.sources] == [
        NEXT[:2] if entry.problem else [] for entry in ENTRIES[:5]]
    assert [source["id"] for source in body["sources"]] == [entry.id for entry in ENTRIES[:5]]
    assert [source["n"] for source in body["sources"]] == [1, 2, 3, 4, 5]


def test_ask_filters_by_a_known_wellbore(api: Api) -> None:
    api.client.post("/api/ask", headers=AUTH, json={**ASK, "wellbore": WELLBORES[1]})

    assert [(q.question, k, w) for q, k, w in api.retriever.asked] == [
        (ASK["question"], 5, WELLBORES[1])]


def test_ask_reads_a_wellbore_and_year_named_in_the_question(api: Api) -> None:
    question = f"When did we lose circulation on {WELLBORES[1]} in 2002?"
    api.client.post("/api/ask", headers=AUTH, json={**ASK, "question": question})

    [(parsed, _, wellbore)] = api.retriever.asked
    assert parsed.wellbores == (WELLBORES[1],)
    assert parsed.dates == ("2002-01-01", "2002-12-31")
    assert "circulation loss" in parsed.problem_types
    assert wellbore is None


@pytest.mark.parametrize(("path", "body"), [
    ("/api/classify", {**CLASSIFY, "text": "x" * (SETTINGS.max_entry_chars + 1)}),
    ("/api/classify", {**CLASSIFY, "text": "  "}),
    ("/api/classify", {**CLASSIFY, "earlier": ["one", "two", "three"]}),
    ("/api/classify", {**CLASSIFY, "earlier": ["x" * (SETTINGS.max_entry_chars + 1)]}),
    ("/api/classify", {**CLASSIFY, "wellbore": "NO 9/9-Z"}),
    ("/api/ask", {**ASK, "question": "x" * (SETTINGS.max_question_chars + 1)}),
    ("/api/ask", {**ASK, "question": ""}),
    ("/api/ask", {**ASK, "wellbore": "NO 9/9-Z"}),
    ("/api/tts", {"text": "x" * (SETTINGS.max_tts_chars + 1)}),
    ("/api/tts", {"text": ""}),
])
def test_invalid_input_is_rejected_before_any_model_runs(api: Api, path: str,
                                                         body: dict[str, Any]) -> None:
    resp = api.client.post(path, headers=AUTH, json=body)

    assert resp.status_code == 422
    assert api.llm.calls == 0
    assert api.retriever.searches == []
    assert api.retriever.asked == []
    assert api.store.inserted == []


def test_an_unknown_wellbore_is_refused_without_echoing_it(api: Api) -> None:
    resp = api.client.post("/api/classify", headers=AUTH, json={**CLASSIFY, "wellbore": "NO 9"})

    assert resp.status_code == 422
    assert resp.json() == {"detail": "unknown wellbore"}
    assert "NO 9" not in resp.text


def test_texts_at_the_limits_are_accepted(api: Api) -> None:
    entry = "x" * SETTINGS.max_entry_chars
    classify = {**CLASSIFY, "text": entry, "earlier": [entry, entry]}

    assert api.client.post("/api/classify", headers=AUTH, json=classify).status_code == 200
    assert api.client.post("/api/ask", headers=AUTH, json={
        **ASK, "question": "x" * SETTINGS.max_question_chars}).status_code == 200
    assert api.client.post("/api/tts", headers=AUTH, json={
        "text": "x" * SETTINGS.max_tts_chars}).status_code == 200


def test_tts_returns_wav_audio(api: Api) -> None:
    resp = api.client.post("/api/tts", headers=AUTH, json=TTS)

    assert resp.headers["content-type"] == "audio/wav"
    assert resp.content == WAV


@pytest.mark.parametrize(("name", "content_type", "suffix"), [
    ("speech.wav", "application/octet-stream", ".wav"),
    ("blob", "audio/webm;codecs=opus", ".webm"),
    ("speech.mp4", "audio/mp4", ".mp4"),
])
def test_stt_transcribes_with_the_suffix_of_the_upload(api: Api, name: str, content_type: str,
                                                       suffix: str) -> None:
    resp = api.client.post("/api/stt", headers=AUTH, files=upload(name, content_type))

    assert resp.json() == {"text": "pulled out of hole", "ms": 12.0}
    assert api.voice.heard == [(WAV, suffix)]


@pytest.mark.parametrize("files", [
    upload("notes.txt", "text/plain"),
    upload(audio=b""),
    {"recording": ("speech.wav", WAV, "audio/wav")},
])
def test_stt_rejects_a_missing_empty_or_unsupported_upload(
        api: Api, files: dict[str, tuple[str, bytes, str]]) -> None:
    resp = api.client.post("/api/stt", headers=AUTH, files=files)

    assert resp.status_code == 422
    assert api.voice.heard == []


def test_stt_accepts_audio_at_the_size_limit(api: Api) -> None:
    resp = api.client.post("/api/stt", headers=AUTH,
                           files=upload(audio=b"\x00" * SETTINGS.max_audio_bytes))

    assert resp.status_code == 200


def test_stt_rejects_audio_over_the_size_limit(api: Api) -> None:
    resp = api.client.post("/api/stt", headers=AUTH,
                           files=upload(audio=b"\x00" * (SETTINGS.max_audio_bytes + 1)))

    assert resp.status_code == 413
    assert api.voice.heard == []


def test_stt_stops_reading_a_chunked_body_past_the_size_limit() -> None:
    boundary = "fieldmind-test"
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"audio\"; "
            f"filename=\"speech.wav\"\r\nContent-Type: audio/wav\r\n\r\n").encode()
    chunk = b"\x00" * (SETTINGS.max_audio_bytes // 4)
    sent: list[int] = []
    statuses: list[int] = []
    api = Api()

    async def receive() -> dict[str, Any]:
        body = chunk if sent else head
        sent.append(len(body))
        return {"type": "http.request", "body": body, "more_body": True}

    async def send(message: MutableMapping[str, Any]) -> None:
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    scope = asgi_scope("POST", "/api/stt", [
        (b"authorization", f"Bearer {TOKEN}".encode()),
        (b"content-type", f"multipart/form-data; boundary={boundary}".encode())])

    async def upload_forever() -> None:
        await api.client.app(scope, receive, send)

    asyncio.run(upload_forever())

    assert statuses == [413]
    assert sum(sent) < 2 * SETTINGS.max_audio_bytes
    assert api.voice.heard == []


def test_a_declared_body_over_the_limit_is_rejected_before_reading(api: Api) -> None:
    resp = api.client.post("/api/stt", content=b"", headers={
        **AUTH, "Content-Type": "multipart/form-data; boundary=x",
        "Content-Length": str(2 * SETTINGS.max_audio_bytes)})

    assert resp.status_code == 413


@pytest.mark.parametrize(("path", "body", "server"), [
    ("/api/classify", CLASSIFY, "problem"),
    ("/api/ask", ASK, "answer"),
])
def test_an_unreachable_model_server_is_named_in_a_503(path: str, body: dict[str, Any],
                                                       server: str) -> None:
    api = Api(FakeLlm(ModelUnavailableError(server)))

    resp = api.client.post(path, headers=AUTH, json=body)

    assert resp.status_code == 503
    assert resp.json() == {"detail": f"{server} model server is not reachable"}
    assert api.store.inserted == []


@pytest.mark.parametrize(("path", "body"), [
    ("/api/classify", CLASSIFY),
    ("/api/ask", ASK),
    ("/api/entries", FIELD_ENTRY),
])
def test_a_model_server_error_is_a_502_without_its_reply(path: str, body: dict[str, Any]) -> None:
    api = Api(FakeLlm(ModelError("activity", f"returned HTTP 500: {SERVER_LEAK}")))

    resp = api.client.post(path, headers=AUTH, json=body)

    assert resp.status_code == 502
    assert resp.json() == {"detail": "the activity model server returned an error"}
    assert api.store.inserted == []


@pytest.mark.parametrize(("headers", "status_code"), [({}, 401), (AUTH, 404)])
def test_an_unknown_api_path_is_named_only_to_a_paired_phone(
        api: Api, headers: dict[str, str], status_code: int) -> None:
    assert api.client.get("/api/missing", headers=headers).status_code == status_code


@pytest.mark.parametrize("path", ["/api/wellbores", "/api/stats", "/api/ondevice",
                                  "/api/health"])
def test_a_read_only_api_route_refuses_a_post(api: Api, path: str) -> None:
    assert api.client.post(path, headers=AUTH).status_code == 405


# A GET that matches no API route falls through to the app files, which have no such file.
@pytest.mark.parametrize("path", ["/api/classify", "/api/entries", "/api/ask", "/api/tts",
                                  "/api/stt"])
def test_a_get_on_a_post_only_api_route_is_not_found(api: Api, path: str) -> None:
    assert api.client.get(path, headers=AUTH).status_code == 404
    assert api.llm.calls == 0
    assert api.voice.heard == []


@pytest.mark.parametrize(("path", "body"), [
    ("/api/tts", {"json": TTS}),
    ("/api/stt", {"files": upload()}),
])
def test_a_voice_failure_is_a_503_without_its_cause(path: str, body: dict[str, Any]) -> None:
    api = Api(voice=FakeVoice(VoiceError(f"ptts exited with 1: {SERVER_LEAK}")))

    resp = api.client.post(path, headers=AUTH, **body)

    assert resp.status_code == 503
    assert resp.json() == {"detail": "the speech service failed"}


def test_a_recording_without_speech_asks_the_user_to_record_again() -> None:
    api = Api(voice=FakeVoice(UnusableRecordingError("no speech was heard in the recording",
                                                SERVER_LEAK)))

    resp = api.client.post("/api/stt", headers=AUTH, files=upload())

    assert resp.status_code == 422
    assert resp.json() == {"detail": "no speech was heard in the recording"}


def test_an_unsupported_upload_is_refused_without_echoing_its_name(api: Api) -> None:
    resp = api.client.post("/api/stt", headers=AUTH,
                           files=upload("speech.secret-name", "application/octet-stream"))

    assert resp.status_code == 422
    assert "secret-name" not in resp.text


def test_ask_numbers_the_sources_oldest_first(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    dated = [replace(ENTRIES[0], id=f"D_{day}#{n}", date=day)
             for day, n in [("2003-07-09", 2), ("1997-11-16", 12), ("1997-11-15", 10),
                            ("1997-11-15", 3)]]
    monkeypatch.setattr(api.retriever, "ask", lambda *_args: [(entry, 1.0) for entry in dated])

    body = api.client.post("/api/ask", headers=AUTH, json=ASK).json()

    expected = ["D_1997-11-15#3", "D_1997-11-15#10", "D_1997-11-16#12", "D_2003-07-09#2"]
    assert [source["id"] for source in body["sources"]] == expected
    by_id = {entry.id: entry for entry in dated}
    assert [source.entry for source in api.llm.sources] == [by_id[i] for i in expected]


GGUF = {"activity": b"GGUF activity weights", "problem": b"GGUF problem weights"}


@pytest.fixture
def model_api(tmp_path: Path) -> Api:
    paths = {task: tmp_path / f"fm-{task}-q8_0.gguf" for task in GGUF}
    for task, path in paths.items():
        path.write_bytes(GGUF[task])
    (tmp_path / "other.gguf").write_bytes(b"not for the phone")
    labels = {"labels": ["drilling_drill", "drilling_trip", "other"]}
    (tmp_path / "labels.json").write_text(json.dumps(labels))
    return Api(settings=replace(SETTINGS, models_dir=tmp_path, activity_model=paths["activity"],
                                problem_model=paths["problem"], data_dir=tmp_path))


@pytest.mark.parametrize("task", GGUF)
def test_the_classifier_files_are_served_without_a_token(model_api: Api, task: str) -> None:
    resp = model_api.client.get(f"/models/{task}.gguf")
    head = model_api.client.head(f"/models/{task}.gguf")

    assert resp.status_code == 200
    assert resp.content == GGUF[task]
    assert resp.headers["accept-ranges"] == "bytes"
    assert head.status_code == 200
    assert head.headers["content-length"] == str(len(GGUF[task]))


def test_the_phone_gets_its_smaller_copy_when_it_was_built(tmp_path: Path) -> None:
    laptop = {task: tmp_path / f"fm-{task}-q8_0.gguf" for task in GGUF}
    for task, weights in GGUF.items():
        laptop[task].write_bytes(weights)
    (tmp_path / "fm-activity-phone-q4_k_m.gguf").write_bytes(b"GGUF activity 4-bit")
    (tmp_path / "labels.json").write_text(json.dumps({"labels": ["other"]}))
    api = Api(settings=replace(SETTINGS, models_dir=tmp_path, data_dir=tmp_path,
                               activity_model=laptop["activity"], problem_model=laptop["problem"]))

    assert api.client.get("/models/activity.gguf").content == b"GGUF activity 4-bit"
    assert api.client.get("/models/problem.gguf").content == GGUF["problem"]


def test_a_range_request_gets_only_those_bytes(model_api: Api) -> None:
    resp = model_api.client.get("/models/problem.gguf", headers={"Range": "bytes=5-11"})

    assert resp.status_code == 206
    assert resp.content == GGUF["problem"][5:12]
    assert resp.headers["content-range"] == f"bytes 5-11/{len(GGUF['problem'])}"


@pytest.mark.parametrize("path", [
    "/models/", "/models", "/models/other.gguf", "/models/fm-problem-q8_0.gguf",
    "/models/labels.json", "/models/../models/other.gguf", "/models/%2e%2e/README.md",
    "/models/..%2fother.gguf", "/models/activity.gguf/x", "/models/ACTIVITY.gguf"])
def test_no_other_file_is_reachable_under_models(model_api: Api, path: str) -> None:
    assert model_api.client.get(path).status_code == 404, path


def test_a_file_that_is_not_served_is_not_named_in_the_404(model_api: Api) -> None:
    resp = model_api.client.get("/models/other.gguf")

    assert resp.json() == {"detail": "not served"}


def test_a_model_file_takes_only_get_and_head(model_api: Api) -> None:
    assert model_api.client.post("/models/problem.gguf").status_code == 405


@pytest.mark.parametrize("change", ["removed", "rewritten"])
def test_ondevice_is_a_logged_503_when_a_classifier_file_changed_after_start(
        model_api: Api, tmp_path: Path, caplog: pytest.LogCaptureFixture, change: str) -> None:
    model = tmp_path / "fm-problem-q8_0.gguf"
    if change == "removed":
        model.unlink()
    else:
        model.write_bytes(GGUF["problem"] + b" retrained")

    with caplog.at_level(logging.WARNING, logger="server.modelfiles"):
        resp = model_api.client.get("/api/ondevice", headers=AUTH)

    assert resp.status_code == 503
    assert resp.json() == {"detail": "the model file is unavailable; restart the server"}
    assert "fm-problem-q8_0.gguf" in caplog.text


def test_an_unknown_app_file_is_404_with_the_security_headers(api: Api) -> None:
    resp = api.client.get("/missing.js")

    assert resp.status_code == 404
    assert resp.headers["x-content-type-options"] == "nosniff"


def test_the_app_shell_refuses_a_write(api: Api) -> None:
    assert api.client.post("/").status_code == 405


@pytest.mark.parametrize("path", ["/../server/settings.py", "/js/../../server/settings.py",
                                  "/../.env"])
def test_a_raw_dot_dot_path_outside_the_app_folder_is_not_found(api: Api, path: str) -> None:
    statuses: list[int] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    async def fetch() -> None:
        await api.client.app(asgi_scope("GET", path, []), receive, send)

    asyncio.run(fetch())

    assert statuses == [404]


@pytest.mark.parametrize("path", ["/models/../models/other.gguf", "/models/../README.md",
                                  "/models/./../server/settings.py"])
def test_a_raw_dot_dot_path_under_models_is_not_found(model_api: Api, path: str) -> None:
    statuses: list[int] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    async def fetch() -> None:
        await model_api.client.app(asgi_scope("GET", path, []), receive, send)

    asyncio.run(fetch())

    assert statuses == [404]


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong-token"}])
def test_ondevice_needs_the_pairing_token(model_api: Api, headers: dict[str, str]) -> None:
    resp = model_api.client.get("/api/ondevice", headers=headers)

    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"


def test_ondevice_names_the_model_files_with_the_prompts_and_labels_the_laptop_uses(
        model_api: Api, tmp_path: Path) -> None:
    prompts = load_prompts(tmp_path)

    body = model_api.client.get("/api/ondevice", headers=AUTH).json()

    assert body["problem"]["url"].startswith("/models/problem.gguf?v=")
    assert body["activity"]["url"].startswith("/models/activity.gguf?v=")
    alert = body.pop("alert")
    assert {task: {k: v for k, v in model.items() if k != "url"}
            for task, model in body.items()} == {
        "problem": {"system": prompts.problem_system, "labels": ["problem", "ok"]},
        "activity": {"system": prompts.activity_system,
                     "labels": ["drilling_drill", "drilling_trip", "other"]}}
    for model in body.values():
        assert model_api.client.get(model["url"]).status_code == 200
    assert alert == {"threshold": load_threshold(),
                     "safety_terms": json.loads(SAFETY_TERMS_FILE.read_text())}


def test_a_replaced_model_file_gets_a_new_url_served_after_a_restart(
        model_api: Api, tmp_path: Path) -> None:
    # The phone caches a model by its URL, so new weights must not reuse the old one. The laptop's
    # model servers load the file once at start, so the phone gets it only after a restart too.
    before = model_api.client.get("/api/ondevice", headers=AUTH).json()["problem"]["url"]
    (tmp_path / "fm-problem-q8_0.gguf").write_bytes(GGUF["problem"] + b" retrained")

    restarted = Api(settings=model_api.settings)
    after = restarted.client.get("/api/ondevice", headers=AUTH).json()["problem"]["url"]

    assert after != before
    assert model_api.client.get(before).status_code == 503
    assert restarted.client.get(after).content == GGUF["problem"] + b" retrained"


def test_a_model_file_outside_the_models_folder_is_refused_at_start(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    outside = tmp_path / "secret.gguf"
    outside.write_bytes(b"GGUF")
    settings = replace(SETTINGS, models_dir=tmp_path / "models", activity_model=outside,
                       problem_model=outside, data_dir=tmp_path)
    with pytest.raises(ValueError, match="outside"):
        Api(settings=settings)


def test_a_model_file_other_accounts_can_change_is_refused_at_start(tmp_path: Path) -> None:
    model = tmp_path / "fm-activity-q8_0.gguf"
    model.write_bytes(GGUF["activity"])
    model.chmod(model.stat().st_mode | stat.S_IWGRP)
    settings = replace(SETTINGS, models_dir=tmp_path, activity_model=model,
                       problem_model=tmp_path / "fm-problem-q8_0.gguf", data_dir=tmp_path)

    with pytest.raises(PermissionError, match="writable by other accounts"):
        Api(settings=settings)


def test_a_missing_model_file_in_a_folder_others_can_write_is_refused_at_start(
        tmp_path: Path) -> None:
    models = tmp_path / "models"
    models.mkdir()
    models.chmod(models.stat().st_mode | stat.S_IWGRP)
    settings = replace(SETTINGS, models_dir=models, activity_model=models / "activity.gguf",
                       problem_model=models / "problem.gguf", data_dir=tmp_path)

    with pytest.raises(PermissionError, match="writable by other accounts"):
        Api(settings=settings)


def test_a_phone_entry_is_labelled_by_the_laptop_and_stored_on_the_day_it_was_logged(
        api: Api) -> None:
    when = logged(timedelta(days=2, hours=3))

    body = api.client.post("/api/entries", headers=AUTH,
                           json={**FIELD_ENTRY, "logged_at": when.isoformat()}).json()

    stored = Entry(f"field-{CLIENT_ID}#1", WELLBORES[0], when.date().isoformat(), 0.0,
                   FIELD_ENTRY["text"], "drilling_trip", problem=True, problem_type="")
    assert body == {"entry": entry_json(stored), "recorded": True,
                    "similar": [entry_json(entry) for entry in ENTRIES[:3]]}
    assert api.store.inserted == api.retriever.added == [stored]
    assert api.retriever.searches == [(FIELD_ENTRY["text"], 3, WELLBORES[0])]


def test_the_day_logged_is_the_phones_own_calendar_day() -> None:
    api = Api()
    early_utc = datetime.now(UTC).replace(hour=2, minute=30, second=0, microsecond=0)
    when = (early_utc - timedelta(days=1)).astimezone(timezone(timedelta(hours=-5)))

    body = api.client.post("/api/entries", headers=AUTH,
                           json={**FIELD_ENTRY, "logged_at": when.isoformat()}).json()

    assert body["entry"]["date"] == when.date().isoformat()
    assert when.date() != when.astimezone(UTC).date()


def test_a_resent_phone_entry_is_recorded_once_and_not_labelled_again(api: Api) -> None:
    first = api.client.post("/api/entries", headers=AUTH, json=FIELD_ENTRY).json()
    calls = api.llm.calls

    again = api.client.post("/api/entries", headers=AUTH, json=FIELD_ENTRY).json()

    assert (first["recorded"], again["recorded"]) == (True, False)
    assert again["entry"] == first["entry"]
    assert api.llm.calls == calls
    assert len(api.store.inserted) == len(api.retriever.added) == 1


def test_two_sends_of_one_entry_racing_past_the_first_check_record_it_once(
        api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api.store, "entry", lambda _entry_id: None)

    sent = [api.client.post("/api/entries", headers=AUTH, json=FIELD_ENTRY).json()
            for _ in range(2)]

    assert [body["recorded"] for body in sent] == [True, False]
    assert sent[0]["entry"] == sent[1]["entry"]
    assert len(api.store.inserted) == len(api.retriever.added) == 1


def test_phone_entries_with_different_ids_are_both_recorded(api: Api) -> None:
    for client_id in (CLIENT_ID, "f" * len(CLIENT_ID)):
        api.client.post("/api/entries", headers=AUTH, json={**FIELD_ENTRY, "id": client_id})

    assert [entry.id for entry in api.store.inserted] == [
        f"field-{CLIENT_ID}#1", f"field-{'f' * len(CLIENT_ID)}#1"]


@pytest.mark.parametrize("change", [
    {"id": CLIENT_ID.upper()},
    {"id": CLIENT_ID[:-1]},
    {"id": f"{CLIENT_ID}#2"},
    {"id": None},
    {"wellbore": "NO 9/9-Z"},
    {"wellbore": None},
    {"text": "x" * (SETTINGS.max_entry_chars + 1)},
    {"text": "  "},
    {"earlier": ["one", "two", "three"]},
    {"earlier": ["x" * (SETTINGS.max_entry_chars + 1)]},
    {"logged_at": logged(timedelta(hours=1)).replace(tzinfo=None).isoformat()},
    {"logged_at": logged(-timedelta(hours=1)).isoformat()},
    {"logged_at": logged(timedelta(days=31)).isoformat()},
    {"logged_at": "yesterday"},
])
def test_an_invalid_phone_entry_is_rejected_before_anything_runs(
        api: Api, change: dict[str, Any]) -> None:
    resp = api.client.post("/api/entries", headers=AUTH, json={**FIELD_ENTRY, **change})

    assert resp.status_code == 422
    assert api.llm.calls == 0
    assert api.retriever.searches == []
    assert api.store.inserted == []


@pytest.mark.parametrize(("ago", "detail"), [
    (-timedelta(hours=1), "the entry's time is in the future"),
    (timedelta(days=31), "the entry was logged more than 30 days ago"),
])
def test_a_logged_time_out_of_range_is_named_in_the_error(api: Api, ago: timedelta,
                                                          detail: str) -> None:
    resp = api.client.post("/api/entries", headers=AUTH,
                           json={**FIELD_ENTRY, "logged_at": logged(ago).isoformat()})

    assert resp.json() == {"detail": detail}


@pytest.mark.parametrize("ago", [timedelta(days=29), -timedelta(minutes=1)])
def test_a_logged_time_inside_the_window_and_the_clock_tolerance_is_accepted(
        api: Api, ago: timedelta) -> None:
    resp = api.client.post("/api/entries", headers=AUTH,
                           json={**FIELD_ENTRY, "logged_at": logged(ago).isoformat()})

    assert resp.status_code == 200


def test_a_phone_entry_at_the_text_limits_fits_the_request_size_limit(api: Api) -> None:
    longest = "\u00e5" * SETTINGS.max_entry_chars

    resp = api.client.post("/api/entries", headers=AUTH,
                           json={**FIELD_ENTRY, "text": longest, "earlier": [longest, longest]})

    assert resp.status_code == 200


def test_a_full_field_log_refuses_a_new_phone_entry_before_any_model_runs(api: Api) -> None:
    api.store.full = True

    resp = api.client.post("/api/entries", headers=AUTH, json=FIELD_ENTRY)

    assert resp.status_code == 507
    assert api.llm.calls == 0
    assert api.store.inserted == []
    assert api.retriever.added == []


def test_a_resent_phone_entry_is_answered_even_when_the_field_log_is_full(api: Api) -> None:
    first = api.client.post("/api/entries", headers=AUTH, json=FIELD_ENTRY).json()
    api.store.full = True

    again = api.client.post("/api/entries", headers=AUTH, json=FIELD_ENTRY)

    assert again.status_code == 200
    assert again.json()["entry"] == first["entry"]
    assert len(api.store.inserted) == 1


def test_a_phone_entry_is_kept_for_later_when_a_model_server_is_down() -> None:
    api = Api(FakeLlm(ModelUnavailableError("activity")))

    resp = api.client.post("/api/entries", headers=AUTH, json=FIELD_ENTRY)

    assert resp.status_code == 503
    assert api.store.inserted == []
    assert api.retriever.added == []


def test_every_route_is_in_the_api_reference() -> None:
    reference = (Path(__file__).parents[2] / "docs" / "TECHNICAL_DESIGN.md").read_text()
    # FastAPI keeps each included router whole; its routes carry their full paths.
    routers = [getattr(included, "original_router", None)
               for included in build_app(SETTINGS).routes]
    routes = [route for router in routers if isinstance(router, APIRouter)
              for route in router.routes if isinstance(route, APIRoute)]
    assert routes
    for route in routes:
        methods = set(route.methods or ()) - {"HEAD"}
        documented = (route.path.split("{")[0] if "{" in route.path
                      else f"{min(methods)} {route.path}")
        assert documented in reference, f"{route.path} is missing from the API table"
