import ipaddress
import os
import re
import subprocess
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from pipeline.inference.llama_server import ServerSpec, running_servers
from server import serve
from server.settings import Settings, load_settings

ALL_INTERFACES = ipaddress.IPv4Address(0).compressed


class FakeProcess:
    def __init__(self, exit_code: int | None = None) -> None:
        self.exit_code = exit_code
        self.stopped = False

    def poll(self) -> int | None:
        return 0 if self.stopped else self.exit_code

    def terminate(self) -> None:
        self.stopped = True

    def kill(self) -> None:
        self.stopped = True

    def wait(self, timeout: float) -> int:
        return 0


class FakePopen:
    """Hands out fake processes in order; an exception in the list is raised instead."""

    def __init__(self, outcomes: list[FakeProcess | Exception]) -> None:
        self.outcomes = outcomes
        self.started: list[FakeProcess] = []

    def __call__(self, *_args: object, **_kwargs: object) -> FakeProcess:
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        self.started.append(outcome)
        return outcome


def specs(tmp_path: Path, count: int) -> list[ServerSpec]:
    return [ServerSpec(Path(f"m{i}.gguf"), 9100 + i, tmp_path / f"{i}.log") for i in range(count)]


def install(monkeypatch: pytest.MonkeyPatch, outcomes: list[FakeProcess | Exception]) -> FakePopen:
    popen = FakePopen(outcomes)
    monkeypatch.setattr(subprocess, "Popen", popen)
    return popen


def healthy(_url: str) -> httpx.Response:
    return httpx.Response(httpx.codes.OK)


def complete_settings(tmp_path: Path) -> Settings:
    models = tmp_path / "models"
    certs = tmp_path / "certs"
    models.mkdir()
    certs.mkdir()
    config = replace(load_settings({}), certs_dir=certs, logs_dir=tmp_path / "logs",
                     activity_model=models / "a.gguf", problem_model=models / "p.gguf",
                     answer_model=models / "q.gguf", base_model=models / "b.gguf")
    for path in (config.activity_model, config.problem_model, config.answer_model,
                 config.base_model, certs / serve.KEY_FILE, certs / serve.CERT_FILE):
        path.touch()
    return config


def test_a_missing_model_names_the_file_and_how_to_build_it(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = replace(complete_settings(tmp_path), problem_model=tmp_path / "fm-problem.gguf")
    popen = install(monkeypatch, [])
    with pytest.raises(SystemExit) as raised:
        serve.serve(config, with_base=False, host="127.0.0.1")
    message = str(raised.value.code)
    assert str(tmp_path / "fm-problem.gguf") in message
    assert "make gguf TASK=problem" in message
    assert not popen.started


def test_the_base_model_is_only_needed_for_evaluation(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = replace(complete_settings(tmp_path), base_model=tmp_path / "base.gguf")
    install(monkeypatch, [])
    with pytest.raises(SystemExit, match=re.escape("hf download ggml-org/Qwen3-0.6B-GGUF")):
        serve.serve(config, with_base=True, host="127.0.0.1")


def test_readiness_times_out_and_stops_every_server(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    popen = install(monkeypatch, [FakeProcess(), FakeProcess()])
    with (pytest.raises(TimeoutError, match="not healthy"),
          running_servers(specs(tmp_path, 2), "key", timeout_s=0.01,
                          get=lambda _u: httpx.Response(httpx.codes.SERVICE_UNAVAILABLE))):
        pytest.fail("servers reported healthy")
    assert [p.stopped for p in popen.started] == [True, True]


def test_a_server_that_fails_to_start_stops_the_ones_already_started(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    popen = install(monkeypatch, [FakeProcess(), FileNotFoundError("llama-server")])
    with (pytest.raises(FileNotFoundError, match="llama-server"),
          running_servers(specs(tmp_path, 3), "key", get=healthy)):
        pytest.fail("servers reported healthy")
    assert len(popen.started) == 1
    assert popen.started[0].stopped


def test_a_server_that_exits_during_startup_stops_all(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    popen = install(monkeypatch, [FakeProcess(), FakeProcess(exit_code=1), FakeProcess()])
    with (pytest.raises(RuntimeError, match="exited before"),
          running_servers(specs(tmp_path, 3), "key", get=healthy)):
        pytest.fail("servers reported healthy")
    assert all(p.stopped for p in popen.started)
    assert len(popen.started) == 3


def test_servers_and_api_share_the_keys_and_stop_after_the_api(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FM_TOKEN", raising=False)
    monkeypatch.delenv("FM_LLM_KEY", raising=False)
    config = complete_settings(tmp_path)
    events: list[str] = []

    @contextmanager
    def fake_servers(started: Sequence[ServerSpec], api_key: str) -> Iterator[list[str]]:
        events.append(f"start {[s.port for s in started]} {api_key}")
        yield []
        events.append("stop")

    def fake_api(api_config: Settings, host: str) -> None:
        events.append(f"api {host} {os.environ['FM_LLM_KEY']} {os.environ['FM_TOKEN']}")

    monkeypatch.setattr(serve, "running_servers", fake_servers)
    monkeypatch.setattr(serve, "run_api", fake_api)
    serve.serve(config, with_base=True, host=ALL_INTERFACES)
    assert events == [f"start [8081, 8082, 8083, 8084] {config.llm_key}",
                      f"api {ALL_INTERFACES} {config.llm_key} {config.token}", "stop"]


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_a_loopback_address_warns_that_no_phone_can_pair(host: str) -> None:
    warning = serve.loopback_warning(host)
    assert warning is not None
    assert "FM_HOST_IP" in warning


@pytest.mark.parametrize("host", ["192.168.8.10", ALL_INTERFACES, "laptop.lan"])
def test_a_lan_address_gives_no_warning(host: str) -> None:
    assert serve.loopback_warning(host) is None
