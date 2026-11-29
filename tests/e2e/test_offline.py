"""Every feature of the app with outbound network denied, under macOS sandbox-exec.

Starts the stack in tests/e2e/stack.py, proves the sandbox holds with probes from inside it, then
calls every endpoint. The result is written to logs/e2e-offline.json (or the path in
FM_E2E_RESULT), which `make check-requirements` reads. Ports: FM_E2E_PORT (default 8600) and the
next three, plus FM_E2E_PORT + PROBE_OFFSET for the loopback probe.
"""

import io
import json
import os
import secrets
import subprocess
import sys
import wave
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pytest

from pipeline.requirements.model import E2E_RESULT_FILE
from pipeline.requirements.offline import (
    DIRTY_TREE,
    E2E_COMMAND,
    HEAD_COMMIT,
    LOOPBACK,
    Feature,
    OfflineRun,
    Probe,
    write_run,
)
from tests.e2e.stack import PROFILE, ROOT, Ports, base_port, running_stack, sandboxed

E2E_MARKER = "e2e"
pytestmark = pytest.mark.e2e

PROBE_OFFSET = 19
DATA_FILES = ("labels.json", "activities.parquet", "flags.parquet")
RESULT_ENV = "FM_E2E_RESULT"
OUTSIDE_TCP = ("1.1.1.1:443", "140.82.112.3:443")
OUTSIDE_UDP = "8.8.8.8:53"
OUTSIDE_NAME = "example.com"
PROBE_TIMEOUT_S = 5
PROBE = f"""
import json, socket, sys
port = int(sys.argv[1])
def tcp(host, port):
    try:
        socket.create_connection((host, port), timeout={PROBE_TIMEOUT_S}).close()
        return True, "connected"
    except OSError as err:
        return False, repr(err)
results = []
server = socket.socket()
server.bind(("127.0.0.1", port))
server.listen(1)
results.append(("{LOOPBACK}",) + tcp("127.0.0.1", port))
server.close()
for target in {OUTSIDE_TCP}:
    host, target_port = target.rsplit(":", 1)
    results.append((target,) + tcp(host, int(target_port)))
host, udp_port = "{OUTSIDE_UDP}".rsplit(":", 1)
try:
    socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", (host, int(udp_port)))
    results.append(("udp {OUTSIDE_UDP}", True, "sent"))
except OSError as err:
    results.append(("udp {OUTSIDE_UDP}", False, repr(err)))
try:
    address = socket.getaddrinfo("{OUTSIDE_NAME}", 443)[0][4]
    results.append(("dns {OUTSIDE_NAME}", True, str(address)))
except OSError as err:
    results.append(("dns {OUTSIDE_NAME}", False, repr(err)))
print(json.dumps(results))
"""
REQUEST_TIMEOUT_S = 120.0
# The demo entry: its safety terms (overpull, worked pipe free) always raise the problem alert.
ENTRY = "Pulled out of hole, overpull 25 tonnes at 2840 metres, worked pipe free."
QUESTION = "When did we lose circulation before, and what fixed it?"
SPOKEN = "Pulled out of hole and circulated bottoms up."
HEARD_WORD = "hole"
# The phone names an entry with 16 random bytes, 32 hex characters.
CLIENT_ID_BYTES = 16
GGUF_MAGIC = b"GGUF"
WAV_MAGIC = b"RIFF"


def git_state() -> tuple[str, bool]:
    """The commit under test, and whether the tree has changes the commit does not hold."""
    head = subprocess.run(HEAD_COMMIT, capture_output=True, text=True, check=True, cwd=ROOT)
    status = subprocess.run(DIRTY_TREE, capture_output=True, text=True, check=True, cwd=ROOT)
    return head.stdout.strip(), bool(status.stdout.strip())


def run_probes(profile: Path, port: int) -> tuple[Probe, ...]:
    done = subprocess.run(sandboxed(profile, [sys.executable, "-I", "-c", PROBE, str(port)]),
                          capture_output=True, text=True, check=True,
                          timeout=PROBE_TIMEOUT_S * (len(OUTSIDE_TCP) + 2))
    return tuple(Probe(target, connected, detail)
                 for target, connected, detail in json.loads(done.stdout))


def silent_wav() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(bytes(2))
    return buffer.getvalue()


class Features:
    """Calls each endpoint once and records what came back."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client
        self.results: list[Feature] = []
        self.speech = silent_wav()

    def record(self, name: str, call: Callable[[], str]) -> None:
        try:
            self.results.append(Feature(name, ok=True, detail=call()))
        except (AssertionError, httpx.HTTPError, KeyError, ValueError) as err:
            self.results.append(Feature(name, ok=False, detail=f"{type(err).__name__}: {err}"))

    def get(self, path: str) -> Any:
        response = self._client.get(path)
        assert response.status_code == httpx.codes.OK, f"{path}: {response.status_code}"
        return response.json()

    def post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        response = self._client.post(path, json=body)
        assert response.status_code == httpx.codes.OK, (
            f"{path}: {response.status_code} {response.text[:200]}")
        return response

    def health(self) -> str:
        health = self.get("/api/health")
        assert health["ok"], health
        assert all(health["servers"].values()), health
        return f"ok, servers {health['servers']}, voice {health['voice']}"

    def model_file(self, url: str) -> str:
        with self._client.stream("GET", url) as response:
            assert response.status_code == httpx.codes.OK, f"{url}: {response.status_code}"
            first = next(response.iter_bytes())
        assert first.startswith(GGUF_MAGIC), first[:4]
        return f"{url} starts with GGUF"

    def classify(self, wellbore: str | None) -> str:
        before = self.entries(wellbore)
        result = self.post("/api/classify", {"text": ENTRY, "wellbore": wellbore}).json()
        assert result["problem"] is True, result
        assert result["activity"], result
        after = self.entries(wellbore)
        if wellbore is not None:
            assert after == before + 1, f"stats entries for {wellbore}: {before} then {after}"
        return (f"activity {result['activity']}, problem {result['problem']} "
                f"({', '.join(result['problem_reasons'])}), {result['ms']:.0f} ms"
                + (f"; stored, {wellbore} entries {before} to {after}" if wellbore else ""))

    def entries(self, wellbore: str | None) -> int:
        rows = self.get("/api/stats")["rows"]
        return sum(int(row["entries"]) for row in rows if row["wellbore"] == wellbore)

    def field_entry(self, wellbore: str) -> str:
        """An entry the phone logged offline, sent twice as a phone resending after a drop."""
        before = self.entries(wellbore)
        body = {"id": secrets.token_hex(CLIENT_ID_BYTES), "wellbore": wellbore, "text": ENTRY,
                "logged_at": datetime.now(UTC).isoformat()}
        first = self.post("/api/entries", body).json()
        assert first["recorded"] is True, first
        again = self.post("/api/entries", body).json()
        assert again["recorded"] is False, again
        after = self.entries(wellbore)
        assert after == before + 1, f"stats entries for {wellbore}: {before} then {after}"
        return (f"recorded, then not recorded again on resend; activity "
                f"{first['entry']['activity']}; {wellbore} entries {before} to {after}")

    def incidents(self) -> str:
        result = self.post("/api/incidents", {"text": ENTRY}).json()
        assert result["incidents"], result
        assert all(incident["happened"] for incident in result["incidents"]), result
        return f"{len(result['incidents'])} past incidents, {result['summary']!r}"

    def hidden(self) -> str:
        result = self.get("/api/hidden")
        assert result["ready"], result
        assert result["groups"], result
        return (f"{result['total_entries']} hidden problems on {result['total_groups']} report "
                f"days in {len(result['wellbores'])} wellbores")

    def brief(self, wellbore: str) -> str:
        result = self.get(f"/api/brief?wellbore={quote(wellbore)}")
        assert result["flags_ready"], result
        assert result["entries"], result
        assert result["spoken"], result
        return (f"{len(result['entries'])} entries over {result['hours']} hours, "
                f"{len(result['flagged'])} flagged, {len(result['hidden'])} hidden")

    def ask(self) -> str:
        result = self.post("/api/ask", {"question": QUESTION}).json()
        assert result["answer"], result
        assert result["sources"], result
        return f"{len(result['sources'])} sources, answer {result['answer'][:120]!r}"

    def tts(self) -> str:
        response = self.post("/api/tts", {"text": SPOKEN})
        assert response.content.startswith(WAV_MAGIC), response.content[:4]
        self.speech = response.content
        return f"{len(response.content)} bytes of WAV"

    def stt(self) -> str:
        response = self._client.post("/api/stt", files={
            "audio": ("speech.wav", self.speech, "audio/wav")})
        assert response.status_code == httpx.codes.OK, f"{response.status_code} {response.text}"
        text = response.json()["text"]
        assert HEARD_WORD in text.lower(), text
        return f"heard {text!r} from the spoken WAV"

    def run_all(self) -> list[Feature]:
        self.record("/api/health", self.health)
        wellbores: list[str] = self.get("/api/wellbores")["wellbores"]
        self.record("/api/wellbores", lambda: f"{len(wellbores)} wellbores")
        self.record("/api/stats", lambda: f"{len(self.get('/api/stats')['rows'])} rows")
        ondevice = self.get("/api/ondevice")
        self.record("/api/ondevice", lambda: f"{len(ondevice['activity']['labels'])} labels")
        self.record("/models/activity.gguf", lambda: self.model_file(ondevice["activity"]["url"]))
        self.record("/models/problem.gguf", lambda: self.model_file(ondevice["problem"]["url"]))
        self.record("/api/classify", lambda: self.classify(None))
        self.record("/api/classify with wellbore", lambda: self.classify(wellbores[0]))
        self.record("/api/entries", lambda: self.field_entry(wellbores[0]))
        self.record("/api/incidents", self.incidents)
        self.record("/api/hidden", self.hidden)
        self.record("/api/brief", lambda: self.brief(wellbores[0]))
        self.record("/api/ask", self.ask)
        self.record("/api/tts", self.tts)
        self.record("/api/stt", self.stt)
        return self.results


def result_path() -> Path:
    return Path(os.environ.get(RESULT_ENV, str(ROOT / E2E_RESULT_FILE)))


@pytest.fixture
def stack(request: pytest.FixtureRequest,
          tmp_path: Path) -> Iterator[tuple[httpx.Client, Path, int]]:
    if request.config.getoption("markexpr") != E2E_MARKER:
        pytest.skip("starts the whole stack; run it on its own with make e2e")
    # An earlier passing result must not outlive a run that fails or cannot start.
    result_path().unlink(missing_ok=True)
    base = base_port()
    with (running_stack(tmp_path, Ports.from_base(base), DATA_FILES) as running,
          httpx.Client(base_url=running.app.url,
                       headers={"Authorization": f"Bearer {running.token}"},
                       timeout=REQUEST_TIMEOUT_S) as client):
        yield client, running.profile, base + PROBE_OFFSET


def test_every_feature_works_with_outbound_network_denied(
        stack: tuple[httpx.Client, Path, int]) -> None:
    client, profile, probe_port = stack
    probes = run_probes(profile, probe_port)
    features = Features(client).run_all()
    commit, dirty = git_state()
    run = OfflineRun(date=datetime.now().astimezone().isoformat(timespec="seconds"),
                     commit=commit, dirty=dirty, command=E2E_COMMAND, profile=PROFILE,
                     probes=probes,
                     features=tuple(features))
    write_run(run, result_path())

    assert run.sandbox_holds, probes
    assert not run.failed_features, [f for f in features if not f.ok]
