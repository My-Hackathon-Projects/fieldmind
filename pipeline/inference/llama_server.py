"""Start local llama-servers, wait until they are healthy, and always stop them."""

import os
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

import httpx

from pipeline.paths import owner_only

HOST = "127.0.0.1"
QUANTIZE = "llama-quantize"
API_KEY_BYTES = 24
CONTEXT_TOKENS = 4096
STARTUP_TIMEOUT_S = 120.0
POLL_INTERVAL_S = 0.5
STOP_TIMEOUT_S = 30.0
LOG_FOLDER_MODE = 0o700
LOG_FILE_MODE = 0o600


@dataclass(frozen=True)
class ServerSpec:
    model: Path
    port: int
    log: Path


def new_api_key() -> str:
    """A fresh key for one run's servers, so no other local process can use them."""
    return secrets.token_urlsafe(API_KEY_BYTES)


def tool_path(name: str) -> str:
    """The absolute path of a llama.cpp tool on PATH, refused with a hint when it is missing."""
    found = shutil.which(name)
    if found is None:
        raise FileNotFoundError(f"{name} is not on PATH; install llama.cpp "
                                "(brew install llama.cpp)")
    return found


def server_command(model: Path, port: int, key_file: Path) -> list[str]:
    return ["llama-server", "-m", str(model), "--host", HOST, "--port", str(port),
            "-c", str(CONTEXT_TOKENS), "--jinja", "--api-key-file", str(key_file)]


@contextmanager
def api_key_file(api_key: str) -> Iterator[Path]:
    """The key in a file only the owner can read, so it never shows in the process list."""
    descriptor, name = tempfile.mkstemp(prefix="fieldmind-key-")
    path = Path(name)
    try:
        with os.fdopen(descriptor, "w") as out:
            out.write(f"{api_key}\n")
        yield path
    finally:
        path.unlink(missing_ok=True)


def wait_healthy(url: str, is_running: Callable[[], bool], timeout_s: float = STARTUP_TIMEOUT_S,
                 get: Callable[[str], httpx.Response] = httpx.get) -> None:
    deadline = time.monotonic() + timeout_s
    last_error: httpx.TransportError | None = None
    while time.monotonic() < deadline:
        if not is_running():
            raise RuntimeError(f"llama-server exited before {url} became healthy")
        try:
            if get(f"{url}/health").status_code == httpx.codes.OK:
                return
        except httpx.TransportError as error:
            last_error = error  # refused until the server listens
        time.sleep(POLL_INTERVAL_S)
    raise TimeoutError(f"llama-server at {url} not healthy after {timeout_s:.0f} s") from last_error


def open_log(path: Path) -> TextIO:
    """The log truncated for writing in an owner-only folder; a link at the path is refused.

    A folder others could write to is refused, as they may have planted files in it; one they can
    only read, such as a logs/ folder made before this check, is closed to them. O_NOFOLLOW stops
    a symbolic link but not a hard link, so the open file is checked before it is truncated, and
    O_NONBLOCK keeps a FIFO at the path from blocking the open.
    """
    path.parent.mkdir(mode=LOG_FOLDER_MODE, parents=True, exist_ok=True)
    owner_only(path.parent).chmod(LOG_FOLDER_MODE)
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    descriptor = os.open(path, flags, LOG_FILE_MODE)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise PermissionError(f"{path} is not a regular file, so it is not used as a log")
        if info.st_nlink != 1:
            raise PermissionError(f"{path} has {info.st_nlink} links, so truncating it would "
                                  "change another file; remove it and start again")
        os.set_blocking(descriptor, True)
        os.ftruncate(descriptor, 0)
    except OSError:
        os.close(descriptor)
        raise
    return os.fdopen(descriptor, "w")


def start_server(spec: ServerSpec, key_file: Path) -> subprocess.Popen[bytes]:
    with open_log(spec.log) as out:
        return subprocess.Popen(server_command(spec.model, spec.port, key_file), stdout=out,
                                stderr=subprocess.STDOUT)


def stop_server(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=STOP_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=STOP_TIMEOUT_S)


def _is_running(process: subprocess.Popen[bytes]) -> Callable[[], bool]:
    return lambda: process.poll() is None


@contextmanager
def running_servers(specs: Sequence[ServerSpec], api_key: str,
                    timeout_s: float = STARTUP_TIMEOUT_S,
                    get: Callable[[str], httpx.Response] = httpx.get) -> Iterator[list[str]]:
    """Start every server at once and yield their base URLs when all are healthy.

    Every process that started is stopped on exit, even when another failed to start.
    """
    with ExitStack() as stack:
        key_file = stack.enter_context(api_key_file(api_key))
        started: list[tuple[str, subprocess.Popen[bytes]]] = []
        for spec in specs:
            process = start_server(spec, key_file)
            stack.callback(stop_server, process)
            started.append((f"http://{HOST}:{spec.port}", process))
        for url, process in started:
            wait_healthy(url, _is_running(process), timeout_s, get)
        yield [url for url, _ in started]


@contextmanager
def running_server(model: Path, port: int, api_key: str, log: Path) -> Iterator[str]:
    """Yield the base URL of a healthy server; the process is stopped on exit, even on errors."""
    with running_servers([ServerSpec(model, port, log)], api_key) as urls:
        yield urls[0]
