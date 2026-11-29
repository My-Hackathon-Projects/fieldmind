"""The whole stack on 127.0.0.1 inside a macOS sandbox that refuses outbound network but loopback.

Starts the activity, problem and answer llama-servers and the app, each under sandbox-exec, on a
copy of the store with a random token and model server key. The app can be stopped and started
again on the same port and data, as a laptop that goes away and comes back.
"""

import os
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx

from pipeline.inference.llama_server import api_key_file, server_command, stop_server, wait_healthy

ROOT = Path(__file__).resolve().parents[2]
SANDBOX_EXEC = Path("/usr/bin/sandbox-exec")
PORT_ENV = "FM_E2E_PORT"
DEFAULT_PORT = 8600
HOST = "127.0.0.1"
MODELS = {"activity": ROOT / "models" / "fm-activity-q8_0.gguf",
          "problem": ROOT / "models" / "fm-problem-q8_0.gguf",
          "answer": ROOT / "models" / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"}
STORE = "fieldmind.chdb"
HF_HOME = ROOT / ".cache" / "huggingface"
# Outbound is refused for everything but loopback; the resolver's socket is refused too, so a
# name lookup fails instead of leaking the name to the network.
PROFILE = """(version 1)
(allow default)
(deny network-outbound)
(allow network-outbound (remote ip "localhost:*"))
(allow network-outbound (remote unix-socket))
(deny network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))
"""
APP_READY_TIMEOUT_S = 180.0
POLL_INTERVAL_S = 1.0
RATE_LIMIT = "1000"
# 32 random bytes are 43 URL-safe characters, above the app's 32-character minimum.
SECRET_BYTES = 32
SECRET_CHARS = 43


@dataclass(frozen=True)
class Ports:
    app: int
    activity: int
    problem: int
    answer: int

    @classmethod
    def from_base(cls, base: int) -> "Ports":
        return cls(app=base, activity=base + 1, problem=base + 2, answer=base + 3)

    def model(self, name: str) -> int:
        return {"activity": self.activity, "problem": self.problem, "answer": self.answer}[name]


def base_port() -> int:
    return int(os.environ.get(PORT_ENV, str(DEFAULT_PORT)))


def missing_inputs(data_files: Sequence[str]) -> list[str]:
    needed = [*MODELS.values(), ROOT / "data" / STORE,
              *(ROOT / "data" / name for name in data_files), HF_HOME]
    missing = [str(path) for path in needed if not path.exists()]
    if not SANDBOX_EXEC.is_file():
        missing.append(str(SANDBOX_EXEC))
    return missing


def sandboxed(profile: Path, command: list[str]) -> list[str]:
    return [str(SANDBOX_EXEC), "-f", str(profile), *command]


def start(command: list[str], log: Path, env: dict[str, str] | None = None
          ) -> subprocess.Popen[bytes]:
    with log.open("w") as out:
        return subprocess.Popen(command, stdout=out, stderr=subprocess.STDOUT, cwd=ROOT, env=env)


def stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        stop_server(process)


def running(process: subprocess.Popen[bytes]) -> Callable[[], bool]:
    return lambda: process.poll() is None


def copy_data(data_files: Sequence[str], data_dir: Path) -> None:
    data_dir.mkdir()
    for name in data_files:
        shutil.copy(ROOT / "data" / name, data_dir)
    # chDB links metadata/fm to its store with a relative symlink, which must stay a link.
    shutil.copytree(ROOT / "data" / STORE, data_dir / STORE, symlinks=True)


def app_env(data_dir: Path, ports: Ports, token: str, llm_key: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("FM_")}
    env.pop("GRADIUM_API_KEY", None)
    return {**env, "FM_TOKEN": token, "FM_LLM_KEY": llm_key, "FM_DATA_DIR": str(data_dir),
            "FM_ACTIVITY_PORT": str(ports.activity), "FM_PROBLEM_PORT": str(ports.problem),
            "FM_ANSWER_PORT": str(ports.answer), "FM_VOICE_BACKEND": "local",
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


class App:
    """The sandboxed uvicorn process; each start writes its own log next to the others."""

    def __init__(self, profile: Path, port: int, env: dict[str, str], logs: Path) -> None:
        self._profile = profile
        self._port = port
        self._env = env
        self._logs = logs
        self._starts = 0
        self._process: subprocess.Popen[bytes] | None = None
        self.url = f"http://{HOST}:{port}"

    def start(self) -> None:
        if self._process is not None and self._process.poll() is None:
            raise RuntimeError(f"the app at {self.url} is already running")
        self._starts += 1
        command = [sys.executable, "-m", "uvicorn", "server.app:app", "--host", HOST,
                   "--port", str(self._port), "--workers", "1"]
        self._process = start(sandboxed(self._profile, command),
                              self._logs / f"app-{self._starts}.log", self._env)
        wait_for_app(self.url, self._process)

    def stop(self) -> None:
        if self._process is not None:
            stop(self._process)


@dataclass(frozen=True)
class Stack:
    app: App
    token: str
    profile: Path
    data_dir: Path


@contextmanager
def running_stack(work: Path, ports: Ports, data_files: Sequence[str]) -> Iterator[Stack]:
    """The model servers and the app, all stopped on exit; work holds the logs and data copy."""
    missing = missing_inputs(data_files)
    if missing:
        raise FileNotFoundError(f"needs the local models, data and sandbox-exec: missing "
                                f"{missing}")
    profile = work / "offline.sb"
    profile.write_text(PROFILE)
    data_dir = work / "data"
    copy_data(data_files, data_dir)
    token, llm_key = secrets.token_urlsafe(SECRET_BYTES), secrets.token_urlsafe(SECRET_BYTES)
    if not len(token) == len(llm_key) == SECRET_CHARS:
        raise ValueError(f"the secrets must be {SECRET_CHARS} characters long")
    with ExitStack() as cleanup:
        key_file = cleanup.enter_context(api_key_file(llm_key))
        servers = []
        for name, model in MODELS.items():
            process = start(sandboxed(profile, server_command(model, ports.model(name),
                                                              key_file)),
                            work / f"{name}.log")
            cleanup.callback(stop, process)
            servers.append((f"http://{HOST}:{ports.model(name)}", process))
        for url, process in servers:
            wait_healthy(url, running(process))
        app = App(profile, ports.app, app_env(data_dir, ports, token, llm_key), work)
        cleanup.callback(app.stop)
        app.start()
        yield Stack(app=app, token=token, profile=profile, data_dir=data_dir)
