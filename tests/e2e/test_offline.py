"""Every feature of the app with outbound network denied, under macOS sandbox-exec.

Starts the activity, problem and answer llama-servers and the app on 127.0.0.1 inside a sandbox
that refuses every outbound connection except loopback, proves the sandbox holds with probes from
inside it, then calls every endpoint. The app runs on a copy of the store with its own random
token. The result is written to FM_E2E_RESULT (default logs/e2e-offline.json), which
`make check-requirements` reads. Ports: FM_E2E_PORT (default 8600) and the next three, plus
FM_E2E_PORT + PROBE_OFFSET for the loopback probe.
"""

import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import wave
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from pipeline.inference.llama_server import (
    api_key_file,
    server_command,
    stop_server,
    wait_healthy,
)
from pipeline.requirements.model import E2E_RESULT_FILE
from pipeline.requirements.offline import (
    DIRTY_TREE,
    E2E_COMMAND,
    HEAD_COMMIT,
    LOOPBACK,
    RESULT_ENV,
    Feature,
    OfflineRun,
    Probe,
    write_run,
)

E2E_MARKER = "e2e"
pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
SANDBOX_EXEC = Path("/usr/bin/sandbox-exec")
PORT_ENV = "FM_E2E_PORT"
DEFAULT_PORT = 8600
PROBE_OFFSET = 19
HOST = "127.0.0.1"
MODELS = {"activity": ROOT / "models" / "fm-activity-q8_0.gguf",
          "problem": ROOT / "models" / "fm-problem-q8_0.gguf",
          "answer": ROOT / "models" / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"}
DATA_FILES = ("labels.json", "fieldmind.chdb")
HF_HOME = ROOT / ".cache" / "huggingface"
DEFAULT_RESULT = ROOT / E2E_RESULT_FILE
# Outbound is refused for everything but loopback; the resolver's socket is refused too, so a
# name lookup fails instead of leaking the name to the network.
PROFILE = """(version 1)
(allow default)
(deny network-outbound)
(allow network-outbound (remote ip "localhost:*"))
(allow network-outbound (remote unix-socket))
(deny network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))
"""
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
APP_READY_TIMEOUT_S = 180.0
REQUEST_TIMEOUT_S = 120.0
POLL_INTERVAL_S = 1.0
STOP_TIMEOUT_S = 30.0
RATE_LIMIT = "1000"
# The demo entry: its safety terms (overpull, worked pipe free) always raise the problem alert.
ENTRY = "Pulled out of hole, overpull 25 tonnes at 2840 metres, worked pipe free."
QUESTION = "When did we lose circulation before, and what fixed it?"
SPOKEN = "Pulled out of hole and circulated bottoms up."
HEARD_WORD = "hole"
# 32 random bytes are 43 URL-safe characters, above the app's 32-character minimum.
SECRET_BYTES = 32
SECRET_CHARS = 43
# The phone names an entry with 16 random bytes, 32 hex characters.
CLIENT_ID_BYTES = 16
GGUF_MAGIC = b"GGUF"
WAV_MAGIC = b"RIFF"


def result_path() -> Path:
    return Path(os.environ.get(RESULT_ENV, str(DEFAULT_RESULT)))


def git_state() -> tuple[str, bool]:
    """The commit under test, and whether the tree has changes the commit does not hold."""
    head = subprocess.run(HEAD_COMMIT, capture_output=True, text=True, check=True, cwd=ROOT)
    status = subprocess.run(DIRTY_TREE, capture_output=True, text=True, check=True, cwd=ROOT)
    return head.stdout.strip(), bool(status.stdout.strip())


def missing_inputs() -> list[str]:
    needed = [*MODELS.values(), *(ROOT / "data" / name for name in DATA_FILES), HF_HOME]
    missing = [str(path) for path in needed if not path.exists()]
    if not SANDBOX_EXEC.is_file():
        missing.append(str(SANDBOX_EXEC))
    return missing


def sandboxed(profile: Path, command: list[str]) -> list[str]:
    return [str(SANDBOX_EXEC), "-f", str(profile), *command]


def run_probes(profile: Path, port: int) -> tuple[Probe, ...]:
    done = subprocess.run(sandboxed(profile, [sys.executable, "-I", "-c", PROBE, str(port)]),
                          capture_output=True, text=True, check=True,
                          timeout=PROBE_TIMEOUT_S * (len(OUTSIDE_TCP) + 2))
    return tuple(Probe(target, connected, detail)
                 for target, connected, detail in json.loads(done.stdout))


def start(command: list[str], log: Path, env: dict[str, str] | None = None
          ) -> subprocess.Popen[bytes]:
    with log.open("w") as out:
        return subprocess.Popen(command, stdout=out, stderr=subprocess.STDOUT, cwd=ROOT, env=env)


def app_env(data_dir: Path, ports: dict[str, int], token: str, llm_key: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("FM_")}
    env.pop("GRADIUM_API_KEY", None)
    return {**env, "FM_TOKEN": token, "FM_LLM_KEY": llm_key, "FM_DATA_DIR": str(data_dir),
            "FM_ACTIVITY_PORT": str(ports["activity"]), "FM_PROBLEM_PORT": str(ports["problem"]),
            "FM_ANSWER_PORT": str(ports["answer"]), "FM_VOICE_BACKEND": "local",
            "FM_RATE_LIMIT_REQUESTS": RATE_LIMIT, "HF_HUB_OFFLINE": "1",
            "HF_DATASETS_OFFLINE": "1", "HF_HOME": str(HF_HOME)}


def wait_for_app(url: str, process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + APP_READY_TIMEOUT_S
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"the app exited with {process.returncode} before it was ready")
        try:
            if httpx.get(f"{url}/api/health").status_code == httpx.codes.OK:
                return
        except httpx.TransportError:
            pass  # refused until uvicorn listens
        time.sleep(POLL_INTERVAL_S)
    raise TimeoutError(f"the app at {url} was not ready after {APP_READY_TIMEOUT_S:.0f} s")


def running(process: subprocess.Popen[bytes]) -> Callable[[], bool]:
    return lambda: process.poll() is None


def stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        stop_server(process)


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
        self.record("/api/ask", self.ask)
        self.record("/api/tts", self.tts)
        self.record("/api/stt", self.stt)
        return self.results


@pytest.fixture
def ports() -> dict[str, int]:
    base = int(os.environ.get(PORT_ENV, str(DEFAULT_PORT)))
    return {"app": base, "activity": base + 1, "problem": base + 2, "answer": base + 3,
            "probe": base + PROBE_OFFSET}


@pytest.fixture
def stack(request: pytest.FixtureRequest, tmp_path: Path,
          ports: dict[str, int]) -> Iterator[tuple[httpx.Client, Path]]:
    if request.config.getoption("markexpr") != E2E_MARKER:
        pytest.skip("starts the whole stack; run it on its own with make e2e")
    # An earlier passing result must not outlive a run that fails or cannot start.
    result_path().unlink(missing_ok=True)
    missing = missing_inputs()
    if missing:
        pytest.fail(f"needs the local models, data and sandbox-exec: missing {missing}")
    profile = tmp_path / "offline.sb"
    profile.write_text(PROFILE)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    shutil.copy(ROOT / "data" / "labels.json", data_dir)
    # chDB links metadata/fm to its store with a relative symlink, which must stay a link.
    shutil.copytree(ROOT / "data" / "fieldmind.chdb", data_dir / "fieldmind.chdb", symlinks=True)
    token, llm_key = secrets.token_urlsafe(SECRET_BYTES), secrets.token_urlsafe(SECRET_BYTES)
    assert len(token) == len(llm_key) == SECRET_CHARS
    with ExitStack() as stack:
        key_file = stack.enter_context(api_key_file(llm_key))
        servers = []
        for name, model in MODELS.items():
            process = start(sandboxed(profile, server_command(model, ports[name], key_file)),
                            tmp_path / f"{name}.log")
            stack.callback(stop, process)
            servers.append((f"http://{HOST}:{ports[name]}", process))
        for url, process in servers:
            wait_healthy(url, running(process))
        app = start(sandboxed(profile, [sys.executable, "-m", "uvicorn", "server.app:app",
                                        "--host", HOST, "--port", str(ports["app"]),
                                        "--workers", "1"]),
                    tmp_path / "app.log", app_env(data_dir, ports, token, llm_key))
        stack.callback(stop, app)
        url = f"http://{HOST}:{ports['app']}"
        wait_for_app(url, app)
        client = stack.enter_context(httpx.Client(
            base_url=url, headers={"Authorization": f"Bearer {token}"},
            timeout=REQUEST_TIMEOUT_S))
        yield client, profile


def test_every_feature_works_with_outbound_network_denied(
        stack: tuple[httpx.Client, Path], ports: dict[str, int]) -> None:
    client, profile = stack
    probes = run_probes(profile, ports["probe"])
    features = Features(client).run_all()
    commit, dirty = git_state()
    run = OfflineRun(date=datetime.now().astimezone().isoformat(timespec="seconds"),
                     commit=commit, dirty=dirty, command=E2E_COMMAND, profile=PROFILE,
                     probes=probes,
                     features=tuple(features))
    write_run(run, result_path())

    assert run.sandbox_holds, probes
    assert not run.failed_features, [f for f in features if not f.ok]
