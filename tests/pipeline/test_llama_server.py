from pathlib import Path

import httpx
import pytest

from pipeline.llama_server import server_command, wait_healthy


def test_server_binds_to_localhost_with_jinja_and_a_key() -> None:
    cmd = server_command(Path("m.gguf"), 8082, "k")
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1"
    assert "--jinja" in cmd and cmd[cmd.index("--api-key") + 1] == "k"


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
