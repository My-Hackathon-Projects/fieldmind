import errno
import os
import shutil
import subprocess
from pathlib import Path
from typing import IO, Any

import httpx
import pytest

from pipeline.inference import llama_server
from pipeline.inference.llama_server import (
    QUANTIZE,
    ServerSpec,
    api_key_file,
    new_api_key,
    running_server,
    server_command,
    start_server,
    tool_path,
    wait_healthy,
)


def test_server_binds_to_localhost_with_jinja_and_a_key_file() -> None:
    cmd = server_command(Path("m.gguf"), 8082, Path("key.txt"))
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1"
    assert "--jinja" in cmd
    assert cmd[cmd.index("--api-key-file") + 1] == "key.txt"
    assert "--api-key" not in cmd


def test_a_missing_llama_cpp_tool_is_refused_with_how_to_install_it(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError,
                       match=r"llama-quantize is not on PATH; install llama\.cpp"):
        tool_path(QUANTIZE)


def test_a_tool_on_path_is_returned_with_its_absolute_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: f"/opt/llama/bin/{name}")
    assert tool_path(QUANTIZE) == "/opt/llama/bin/llama-quantize"


def test_every_api_key_is_new() -> None:
    assert new_api_key() != new_api_key()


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
    with (pytest.raises(ValueError, match="evaluation failed"),
          running_server(Path("model.gguf"), 8099, "key", tmp_path / "server.log")):
        raise ValueError("evaluation failed")
    assert process.killed


def fake_popen(_command: list[str], stdout: IO[str], **_kwargs: Any) -> StubbornProcess:
    stdout.write("listening\n")
    return StubbornProcess()


def test_the_log_is_written_in_a_new_private_folder(tmp_path: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    log = tmp_path / "logs" / "server.log"
    start_server(ServerSpec(Path("model.gguf"), 8099, log), Path("key.txt"))
    assert log.read_text() == "listening\n"
    assert log.parent.stat().st_mode & 0o777 == 0o700
    assert log.stat().st_mode & 0o777 == 0o600


def test_an_existing_log_folder_others_can_read_is_made_private(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    folder = tmp_path / "logs"
    folder.mkdir()
    folder.chmod(0o755)
    start_server(ServerSpec(Path("model.gguf"), 8099, folder / "server.log"), Path("key.txt"))
    assert folder.stat().st_mode & 0o777 == 0o700


def test_a_link_at_the_log_path_is_refused_and_its_target_kept(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    target = tmp_path / "precious.txt"
    target.write_text("keep me")
    log = tmp_path / "server.log"
    log.symlink_to(target)
    with pytest.raises(OSError, match=os.strerror(errno.ELOOP)):
        start_server(ServerSpec(Path("model.gguf"), 8099, log), Path("key.txt"))
    assert target.read_text() == "keep me"


def test_a_log_folder_others_can_write_is_refused(tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    with pytest.raises(PermissionError, match="writable by other accounts"):
        start_server(ServerSpec(Path("model.gguf"), 8099, shared / "server.log"),
                     Path("key.txt"))
    assert not (shared / "server.log").exists()


def test_a_hard_link_at_the_log_path_is_refused_and_its_target_kept(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    target = tmp_path / "precious.txt"
    target.write_text("keep me")
    folder = tmp_path / "logs"
    folder.mkdir(mode=0o700)
    os.link(target, folder / "server.log")
    with pytest.raises(PermissionError, match="2 links"):
        start_server(ServerSpec(Path("model.gguf"), 8099, folder / "server.log"),
                     Path("key.txt"))
    assert target.read_text() == "keep me"


def test_a_folder_at_the_log_path_is_refused(tmp_path: Path,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    folder = tmp_path / "logs"
    (folder / "server.log").mkdir(parents=True)
    folder.chmod(0o700)
    with pytest.raises(IsADirectoryError):
        start_server(ServerSpec(Path("model.gguf"), 8099, folder / "server.log"),
                     Path("key.txt"))


def test_a_fifo_at_the_log_path_is_refused_without_waiting_for_a_reader(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    folder = tmp_path / "logs"
    folder.mkdir(mode=0o700)
    os.mkfifo(folder / "server.log")
    with pytest.raises(OSError, match=os.strerror(errno.ENXIO)):
        start_server(ServerSpec(Path("model.gguf"), 8099, folder / "server.log"),
                     Path("key.txt"))


def test_an_old_log_is_truncated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    log = tmp_path / "logs" / "server.log"
    log.parent.mkdir(mode=0o700)
    log.write_text("an older and much longer run\n")
    start_server(ServerSpec(Path("model.gguf"), 8099, log), Path("key.txt"))
    assert log.read_text() == "listening\n"


def test_a_sticky_log_folder_others_can_write_is_refused(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    target = tmp_path / "precious.txt"
    target.write_text("keep me")
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o1777)
    os.link(target, shared / "server.log")
    with pytest.raises(PermissionError, match="writable by other accounts"):
        start_server(ServerSpec(Path("model.gguf"), 8099, shared / "server.log"),
                     Path("key.txt"))
    assert target.read_text() == "keep me"
