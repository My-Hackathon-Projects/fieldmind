"""Start a local llama-server for one model, wait until it is healthy, and always stop it."""

import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx

HOST = "127.0.0.1"
CONTEXT_TOKENS = 4096
STARTUP_TIMEOUT_S = 120.0
POLL_INTERVAL_S = 0.5
STOP_TIMEOUT_S = 30.0


def server_command(model: Path, port: int, api_key: str) -> list[str]:
    return ["llama-server", "-m", str(model), "--host", HOST, "--port", str(port),
            "-c", str(CONTEXT_TOKENS), "--jinja", "--api-key", api_key]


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


@contextmanager
def running_server(model: Path, port: int, api_key: str, log: Path) -> Iterator[str]:
    """Yield the base URL of a healthy server; the process is stopped on exit, even on errors."""
    url = f"http://{HOST}:{port}"
    with log.open("w") as out:
        process = subprocess.Popen(server_command(model, port, api_key), stdout=out,
                                   stderr=subprocess.STDOUT)
        try:
            wait_healthy(url, lambda: process.poll() is None)
            yield url
        finally:
            process.terminate()
            try:
                process.wait(timeout=STOP_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=STOP_TIMEOUT_S)
