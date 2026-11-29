import asyncio
import json
import tracemalloc
from collections.abc import Awaitable, Callable, MutableMapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.api import Services
from server.app import create_app
from server.prompts import Source
from server.question import Question
from server.settings import Settings, load_settings
from server.store import Entry
from server.voice.base import Transcript

TOKEN = "test-pairing-token-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SETTINGS = load_settings({"FM_TOKEN": TOKEN})
WELLBORE = "NO 1/1-A"
ENTRY = Entry("A_2001_01_02#1", WELLBORE, "2001-01-02", 1.0, "Lost circulation", "drilling_drill",
              problem=True, problem_type="circulation loss")
CLASSIFY = {"text": "Lost circulation at 1200 m", "earlier": [], "wellbore": WELLBORE}
ASK = {"question": "When did we lose circulation before?", "wellbore": None}
WAV = b"RIFF\x00\x00\x00\x00WAVEfmt "
MEBIBYTE = 1024 * 1024
# The size the verification sent without a token, which raised the app's memory by 521 MB.
FLOOD_BYTES = 100 * MEBIBYTE
# Roughly what one network read hands the app.
CHUNK_BYTES = 64 * 1024
# A streamed body that was buffered would show up as at least FLOOD_BYTES here.
MEMORY_BUDGET_BYTES = 4 * MEBIBYTE
# Under the JSON cap but far over the 2,000-character entry limit.
LONG_ENTRY_CHARS = 60 * 1024
ECHO_BUDGET_BYTES = 512
WAIT_S = 5.0
BODY_DEADLINE_S = 0.1
OTHER_CLIENT = ("10.0.0.2", 50000)


class FakeStore:
    def __init__(self) -> None:
        self.inserted: list[Entry] = []

    def wellbores(self) -> list[str]:
        return [WELLBORE]

    def require_wellbore(self, wellbore: str) -> str:
        return wellbore

    def stats(self) -> list[dict[str, Any]]:
        return []

    def require_room(self) -> None:
        pass

    def insert(self, entry: Entry) -> None:
        self.inserted.append(entry)

    def following(self, entry_id: str, count: int) -> list[Entry]:
        return []

    def wellbore_entries(self, wellbore: str) -> list[Entry]:
        return []

    def entry(self, entry_id: str) -> Entry | None:
        return None

    def add_once(self, entry: Entry) -> tuple[Entry, bool]:
        self.inserted.append(entry)
        return entry, True


class FakeRetriever:
    def similar(self, text: str, k: int,
                wellbore: str | None = None) -> list[tuple[Entry, float]]:
        return [(ENTRY, 1.0)]

    def ask(self, question: Question, k: int,
            wellbore: str | None = None) -> list[tuple[Entry, float]]:
        return [(ENTRY, 1.0)]

    def add(self, entry: Entry) -> None:
        pass


class FakeLlm:
    def __init__(self) -> None:
        self.calls = 0
        self.answering = 0
        self.release = asyncio.Event()
        self.release.set()

    async def classify_activity(self, text: str, earlier: Sequence[str]) -> str:
        self.calls += 1
        return "drilling_drill"

    async def problem_probability(self, text: str, earlier: Sequence[str]) -> float:
        self.calls += 1
        return 1.0

    async def answer(self, question: str, entries: Sequence[Source]) -> str:
        self.calls += 1
        self.answering += 1
        await self.release.wait()
        return "Circulation was lost [1]."

    async def health(self) -> dict[str, bool]:
        return {"activity": True, "problem": True, "answer": True}


class FakeVoice:
    def __init__(self) -> None:
        self.heard = 0

    def transcribe(self, audio: bytes, suffix: str) -> Transcript:
        self.heard += 1
        return Transcript("pulled out of hole", 1.0)

    def speak(self, text: str) -> bytes:
        return WAV


class Api:
    def __init__(self, settings: Settings = SETTINGS) -> None:
        self.store = FakeStore()
        self.llm = FakeLlm()
        self.voice = FakeVoice()
        self.app: FastAPI = create_app(Services(settings, self.store, FakeRetriever(),
                                                self.llm, self.voice, self.voice))
        self.client = TestClient(self.app)


@dataclass
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes
    receive_calls: int
    bytes_read: int


def scope(method: str, path: str, headers: dict[str, str],
          client: tuple[str, int] = ("testclient", 50000)) -> dict[str, Any]:
    raw = [(name.lower().encode(), value.encode()) for name, value in headers.items()]
    return {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
            "root_path": "", "query_string": b"", "server": ("testserver", 80),
            "client": client, "headers": raw}


def streamed(total_bytes: int, head: bytes = b"") -> Callable[[], Awaitable[dict[str, Any]]]:
    """A body sent in network-sized pieces, made only when the app asks for the next one."""
    sent = 0

    async def receive() -> dict[str, Any]:
        nonlocal sent
        body = head if sent == 0 and head else bytes(min(CHUNK_BYTES, total_bytes - sent))
        sent += len(body)
        return {"type": "http.request", "body": body, "more_body": sent < total_bytes}

    return receive


async def call(app: FastAPI, request_scope: dict[str, Any],
               receive: Callable[[], Awaitable[dict[str, Any]]]) -> Reply:
    reply = Reply(0, {}, b"", 0, 0)

    async def counted() -> dict[str, Any]:
        message = await receive()
        reply.receive_calls += 1
        reply.bytes_read += len(message.get("body", b""))
        return message

    async def send(message: MutableMapping[str, Any]) -> None:
        if message["type"] == "http.response.start":
            reply.status = message["status"]
            reply.headers = {k.decode(): v.decode() for k, v in message["headers"]}
        elif message["type"] == "http.response.body":
            reply.body += message.get("body", b"")

    await app(request_scope, counted, send)
    return reply


def stalled(head: bytes) -> Callable[[], Awaitable[dict[str, Any]]]:
    """The first piece of a body, then nothing more for as long as the app waits."""
    sent = False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": head, "more_body": True}
        await asyncio.Event().wait()
        return {"type": "http.disconnect"}

    return receive


def json_body(payload: dict[str, Any]) -> Callable[[], Awaitable[dict[str, Any]]]:
    body = json.dumps(payload).encode()

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": body, "more_body": False}

    return receive


def with_peak_memory(app: FastAPI, request_scope: dict[str, Any],
                     receive: Callable[[], Awaitable[dict[str, Any]]]) -> tuple[Reply, int]:
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        reply = asyncio.run(call(app, request_scope, receive))
        return reply, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("path", ["/api/classify", "/api/ask", "/api/tts", "/api/stt"])
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong-token"}])
def test_a_flood_without_the_token_is_refused_before_any_of_it_is_read(
        path: str, headers: dict[str, str]) -> None:
    api = Api()

    reply, peak = with_peak_memory(api.app, scope("POST", path, headers), streamed(FLOOD_BYTES))

    assert reply.status == 401
    assert reply.receive_calls == 0
    assert peak < MEMORY_BUDGET_BYTES
    assert reply.headers["www-authenticate"] == "Bearer"
    assert json.loads(reply.body) == {"detail": "missing or wrong pairing token"}


def test_a_flood_with_the_token_stops_at_the_json_cap() -> None:
    api = Api()
    head = b'{"text": "Lost circulation", "padding": "'

    reply, peak = with_peak_memory(
        api.app, scope("POST", "/api/classify", {**AUTH, "content-type": "application/json"}),
        streamed(FLOOD_BYTES, head))

    assert reply.status == 413
    assert reply.bytes_read <= SETTINGS.max_json_bytes + CHUNK_BYTES
    assert peak < MEMORY_BUDGET_BYTES
    assert api.llm.calls == 0


def test_a_chunked_recording_stops_at_the_audio_cap() -> None:
    api = Api()
    boundary = "fieldmind-test"
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"audio\"; "
            f"filename=\"speech.wav\"\r\nContent-Type: audio/wav\r\n\r\n").encode()
    headers = {**AUTH, "content-type": f"multipart/form-data; boundary={boundary}"}

    reply = asyncio.run(call(api.app, scope("POST", "/api/stt", headers),
                             streamed(4 * SETTINGS.max_audio_bytes, head)))

    assert reply.status == 413
    assert reply.bytes_read < SETTINGS.max_audio_bytes + 2 * CHUNK_BYTES
    assert api.voice.heard == 0


def test_json_over_the_cap_is_413_before_it_is_parsed() -> None:
    api = Api()
    body = json.dumps({**CLASSIFY, "padding": "a" * SETTINGS.max_json_bytes}).encode()

    resp = api.client.post("/api/classify", headers={**AUTH, "Content-Type": "application/json"},
                           content=body)

    assert resp.status_code == 413
    assert len(resp.content) < ECHO_BUDGET_BYTES
    assert api.llm.calls == 0


def test_a_declared_length_over_the_cap_is_refused_without_reading() -> None:
    api = Api()
    headers = {**AUTH, "content-type": "application/json",
               "content-length": str(FLOOD_BYTES)}

    reply = asyncio.run(call(api.app, scope("POST", "/api/ask", headers), streamed(FLOOD_BYTES)))

    assert reply.status == 413
    assert reply.receive_calls == 0


def test_audio_over_the_recording_limit_is_413() -> None:
    api = Api()

    resp = api.client.post("/api/stt", headers=AUTH, files={
        "audio": ("speech.wav", bytes(SETTINGS.max_audio_bytes + 1), "audio/wav")})

    assert resp.status_code == 413
    assert api.voice.heard == 0


def test_invalid_json_without_the_token_is_401_not_422() -> None:
    resp = Api().client.post("/api/classify", content=b"{not json",
                             headers={"Content-Type": "application/json"})

    assert resp.status_code == 401


def test_a_422_names_the_field_and_the_rule_but_never_echoes_the_input() -> None:
    api = Api()

    resp = api.client.post("/api/classify", headers=AUTH,
                           json={**CLASSIFY, "text": "a" * LONG_ENTRY_CHARS})

    assert resp.status_code == 422
    assert len(resp.content) < ECHO_BUDGET_BYTES
    assert resp.json() == {"detail": [{"type": "string_too_long", "loc": ["body", "text"],
                                       "msg": "String should have at most 2000 characters"}]}


def test_a_10_mb_entry_is_refused_by_size_with_a_short_reply() -> None:
    api = Api()

    resp = api.client.post("/api/classify", headers=AUTH,
                           json={**CLASSIFY, "text": "a" * 10 * MEBIBYTE})

    assert resp.status_code == 413
    assert len(resp.content) < ECHO_BUDGET_BYTES


def test_invalid_json_with_the_token_is_a_422_without_the_document() -> None:
    resp = Api().client.post("/api/classify", content=b'{"text": "secret entry"',
                             headers={**AUTH, "Content-Type": "application/json"})

    assert resp.status_code == 422
    assert "secret entry" not in resp.text
    assert [error["type"] for error in resp.json()["detail"]] == ["json_invalid"]


def test_requests_past_the_rate_limit_get_429_with_retry_after() -> None:
    limited = replace(SETTINGS, rate_limit_requests=3, rate_limit_window_s=3600.0)
    api = Api(limited)

    statuses = [api.client.get("/api/wellbores", headers=AUTH).status_code for _ in range(4)]
    refused = api.client.get("/api/wellbores", headers=AUTH)

    assert statuses == [200, 200, 200, 429]
    assert refused.headers["retry-after"] == "1200"
    assert TestClient(api.app, client=OTHER_CLIENT).get(
        "/api/wellbores", headers=AUTH).status_code == 200


def test_a_flood_without_the_token_does_not_use_up_the_paired_budget() -> None:
    limited = replace(SETTINGS, rate_limit_requests=3, rate_limit_window_s=3600.0)
    api = Api(limited)
    wrong = {"Authorization": "Bearer wrong-token"}

    flood = [api.client.get("/api/wellbores", headers=headers).status_code
             for headers in (wrong, {}, wrong, wrong)]
    health = api.client.get("/api/health")
    paired = api.client.get("/api/wellbores", headers=AUTH)

    assert flood == [401, 401, 401, 429]
    assert health.status_code == 429
    assert paired.status_code == 200


def test_a_paired_health_check_is_charged_to_the_paired_budget() -> None:
    limited = replace(SETTINGS, rate_limit_requests=3, rate_limit_window_s=3600.0)
    api = Api(limited)
    wrong = {"Authorization": "Bearer wrong-token"}

    flood = [api.client.get("/api/health").status_code for _ in range(4)]
    guess = api.client.get("/api/health", headers=wrong)
    paired = api.client.get("/api/health", headers=AUTH)

    assert flood == [200, 200, 200, 429]
    assert guess.status_code == 429
    assert paired.status_code == 200


def test_only_two_slow_requests_per_client_run_at_once() -> None:
    api = Api()
    api.llm.release.clear()
    headers = {**AUTH, "content-type": "application/json"}

    def ask(client: tuple[str, int] = ("testclient", 50000)) -> Awaitable[Reply]:
        return asyncio.wait_for(
            call(api.app, scope("POST", "/api/ask", headers, client), json_body(ASK)), WAIT_S)

    async def answering(count: int) -> None:
        while api.llm.answering < count:
            await asyncio.sleep(0)

    async def scenario() -> tuple[list[int], Reply, int]:
        running = [asyncio.ensure_future(ask()) for _ in range(2)]
        await asyncio.wait_for(answering(2), WAIT_S)
        busy = await ask()
        running.append(asyncio.ensure_future(ask(OTHER_CLIENT)))
        await asyncio.wait_for(answering(3), WAIT_S)
        api.llm.release.set()
        done = await asyncio.gather(*running)
        after = await ask()
        return [reply.status for reply in done], busy, after.status

    done, busy, after = asyncio.run(scenario())

    assert done == [200, 200, 200]
    assert busy.status == 429
    assert busy.headers["retry-after"] == "1"
    assert after == 200


def test_speech_counts_as_a_slow_request() -> None:
    api = Api()
    api.llm.release.clear()
    headers = {**AUTH, "content-type": "application/json"}

    async def scenario() -> Reply:
        running = [asyncio.ensure_future(call(api.app, scope("POST", "/api/ask", headers),
                                              json_body(ASK)))
                   for _ in range(SETTINGS.max_slow_requests)]
        while api.llm.answering < SETTINGS.max_slow_requests:
            await asyncio.sleep(0)
        speech = await call(api.app, scope("POST", "/api/tts", headers),
                            json_body({"text": "Circulated bottoms up."}))
        api.llm.release.set()
        await asyncio.gather(*running)
        return speech

    speech = asyncio.run(asyncio.wait_for(scenario(), WAIT_S))

    assert speech.status == 429


@pytest.mark.parametrize(("path", "content_type", "head", "complete"), [
    ("/api/ask", "application/json", b'{"question": "When', {"json": ASK}),
    ("/api/stt", "multipart/form-data; boundary=fieldmind-test",
     b'--fieldmind-test\r\nContent-Disposition: form-data; name="audio"; '
     b'filename="speech.wav"\r\nContent-Type: audio/wav\r\n\r\nRIFF',
     {"files": {"audio": ("speech.wav", WAV, "audio/wav")}}),
])
def test_a_body_that_stops_arriving_gets_408_and_frees_its_slow_slot(
        path: str, content_type: str, head: bytes, complete: dict[str, Any]) -> None:
    api = Api(replace(SETTINGS, body_read_s=BODY_DEADLINE_S, max_slow_requests=1))
    headers = {**AUTH, "content-type": content_type}

    reply = asyncio.run(asyncio.wait_for(
        call(api.app, scope("POST", path, headers), stalled(head)), WAIT_S))
    after = api.client.post(path, headers=AUTH, **complete)

    assert reply.status == 408
    assert json.loads(reply.body) == {"detail": "the request body did not arrive in time"}
    assert after.status_code == 200


def test_health_stays_public() -> None:
    assert Api().client.get("/api/health").status_code == 200


def test_the_apps_normal_calls_pass_every_limit() -> None:
    api = Api()
    calls: list[tuple[str, str, dict[str, Any]]] = [
        ("GET", "/api/health", {}),
        ("GET", "/api/wellbores", {"headers": AUTH}),
        ("GET", "/api/stats", {"headers": AUTH}),
        ("POST", "/api/classify", {"headers": AUTH, "json": {
            **CLASSIFY, "text": "a" * SETTINGS.max_entry_chars,
            "earlier": ["b" * SETTINGS.max_entry_chars] * 2}}),
        ("POST", "/api/stt", {"headers": AUTH, "files": {
            "audio": ("speech.wav", bytes(SETTINGS.max_audio_bytes), "audio/wav")}}),
        ("POST", "/api/ask", {"headers": AUTH, "json": ASK}),
        ("POST", "/api/tts", {"headers": AUTH, "json": {"text": "a" * SETTINGS.max_tts_chars}}),
        ("GET", "/", {}),
    ]

    statuses = [api.client.request(method, path, **kwargs).status_code
                for method, path, kwargs in calls]

    assert statuses == [200] * len(calls)
