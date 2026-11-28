from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from pipeline.requirements import offline
from pipeline.requirements.model import Context, Entry, Requirement, Status
from pipeline.requirements.report import evaluate, markdown

MakeContext = Callable[..., Context]
RUN = offline.OfflineRun(
    date="2026-11-29T00:30:00", command=offline.E2E_COMMAND, profile="(deny network-outbound)",
    probes=(offline.Probe(offline.LOOPBACK, True, "connected"),
            offline.Probe("1.1.1.1:443", False, "Operation not permitted")),
    features=tuple(offline.Feature(name, True, "200") for name in offline.FEATURES))


def test_run_round_trips_through_the_file(tmp_path: Path) -> None:
    path = tmp_path / "logs" / "e2e.json"

    offline.write_run(RUN, path)

    assert offline.read_run(path) == RUN
    assert '"passed": true' in path.read_text()


def test_offline_passes_from_a_recorded_run(tmp_path: Path, make_ctx: MakeContext) -> None:
    offline.write_run(RUN, tmp_path / "e2e.json")

    result = offline.runs_offline(make_ctx(tmp_path))

    assert result.status is Status.PASS
    assert "1.1.1.1:443 refused" in result.how
    assert offline.runs_on_own_hardware(make_ctx(tmp_path)).status is Status.PASS


def test_offline_is_manual_until_a_run_is_recorded(tmp_path: Path,
                                                  make_ctx: MakeContext) -> None:
    for check in (offline.runs_offline, offline.runs_on_own_hardware):
        result = check(make_ctx(tmp_path))
        assert result.status is Status.MANUAL
        assert offline.E2E_COMMAND in result.how


def test_offline_fails_when_the_sandbox_leaks(tmp_path: Path, make_ctx: MakeContext) -> None:
    leaked = replace(RUN, probes=(*RUN.probes, offline.Probe("8.8.8.8:53", True, "connected")))
    offline.write_run(leaked, tmp_path / "e2e.json")

    assert offline.runs_offline(make_ctx(tmp_path)).status is Status.FAIL
    assert offline.runs_on_own_hardware(make_ctx(tmp_path)).status is Status.FAIL


def test_offline_fails_when_loopback_was_blocked(tmp_path: Path, make_ctx: MakeContext) -> None:
    blocked = replace(RUN, probes=(offline.Probe(offline.LOOPBACK, False, "refused"),
                                   RUN.probes[1]))
    offline.write_run(blocked, tmp_path / "e2e.json")

    assert offline.runs_offline(make_ctx(tmp_path)).status is Status.FAIL


def test_offline_fails_on_a_failed_feature(tmp_path: Path, make_ctx: MakeContext) -> None:
    broken = replace(RUN, features=tuple(
        offline.Feature(f.name, False, "503") if f.name == "/api/ask" else f
        for f in RUN.features[:-1]))
    offline.write_run(broken, tmp_path / "e2e.json")

    result = offline.runs_offline(make_ctx(tmp_path))

    assert result.status is Status.FAIL
    assert "/api/ask" in result.how and "/api/stt" in result.how


def test_a_malformed_result_file_fails(tmp_path: Path, make_ctx: MakeContext) -> None:
    (tmp_path / "e2e.json").write_text('{"date": "x"}')

    result = offline.runs_offline(make_ctx(tmp_path))

    assert result.status is Status.FAIL
    assert "not an offline run result" in result.how


def test_a_result_outside_the_repository_is_shown_by_file_name(tmp_path: Path,
                                                              make_ctx: MakeContext) -> None:
    outside = tmp_path / "machine-local" / "scratch" / "e2e-offline.json"
    offline.write_run(RUN, outside)
    repo = tmp_path / "repo"
    repo.mkdir()
    entries = [Entry(Requirement("OFF-1", "claim", "offline"), offline.runs_offline)]

    document = markdown(evaluate(entries, make_ctx(repo, e2e_result=outside)))

    assert "`e2e-offline.json`" in document
    assert "machine-local" not in document and str(tmp_path) not in document
