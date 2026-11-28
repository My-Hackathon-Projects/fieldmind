import subprocess
from pathlib import Path

import httpx
import pytest

from pipeline.inference import llama_server
from pipeline.inference.llama_server import (
    api_key_file,
    running_server,
    server_command,
    wait_healthy,
)


def test_server_binds_to_localhost_with_jinja_and_a_key_file() -> None:
    cmd = server_command(Path("m.gguf"), 8082, Path("key.txt"))
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1"
    assert "--jinja" in cmd and cmd[cmd.index("--api-key-file") + 1] == "key.txt"
    assert "--api-key" not in cmd


def test_the_key_file_is_private_and_removed_afterwards() -> None:
    with api_key_file("secret-for-test") as path:
        assert path.read_text() == "secret-for-test\n"
        assert path.stat().st_mode & 0o777 == 0o600
    assert not path.exists()


def test_wait_returns_once_health_is_ok() -> None:
    answers: list[httpx.Response | Exception] = [
        httpx.TransportError("starting"), httpx.Response(503), httpx.Response(200)]

    def get(_url: str) -> httpx.Response:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    wait_healthy("http://x", lambda: True, timeout_s=5, get=get)


def test_wait_fails_fast_when_the_process_dies() -> None:
    with pytest.raises(RuntimeError, match="exited before"):
        wait_healthy("http://x", lambda: False, timeout_s=5, get=lambda _u: httpx.Response(503))


def test_wait_times_out() -> None:
    with pytest.raises(TimeoutError, match="not healthy"):
        wait_healthy("http://x", lambda: True, timeout_s=0.01,
                     get=lambda _u: httpx.Response(503))


def test_a_timeout_keeps_the_last_connection_error() -> None:
    def refuse(_url: str) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(TimeoutError) as raised:
        wait_healthy("http://x", lambda: True, timeout_s=0.01, get=refuse)
    assert isinstance(raised.value.__cause__, httpx.ConnectError)


class StubbornProcess:
    def __init__(self) -> None:
        self.killed = False

    def poll(self) -> None:
        return None

    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        self.killed = True

    def wait(self, timeout: float) -> int:
        if not self.killed:
            raise subprocess.TimeoutExpired("llama-server", timeout)
        return 0


def test_a_server_that_ignores_terminate_is_killed(tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    process = StubbornProcess()
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: process)
    monkeypatch.setattr(llama_server, "wait_healthy", lambda *_a, **_k: None)
    with pytest.raises(ValueError, match="evaluation failed"):
        with running_server(Path("model.gguf"), 8099, "key", tmp_path / "server.log"):
            raise ValueError("evaluation failed")
    assert process.killed
