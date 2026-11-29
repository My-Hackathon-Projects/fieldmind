from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.routing import APIRoute, APIRouter

from pipeline.requirements import offline
from pipeline.requirements.model import (
    CommandResult,
    Context,
    Entry,
    Requirement,
    Runner,
    Status,
)
from pipeline.requirements.report import evaluate, markdown
from pipeline.requirements.rules import GENERATED_DOC
from server.app import build_app
from server.settings import load_settings

MakeContext = Callable[..., Context]

COMMIT = "a" * 40
RUN = offline.OfflineRun(
    date="2026-11-29T00:30:00", commit=COMMIT, dirty=False, command=offline.E2E_COMMAND,
    profile="(deny network-outbound)",
    probes=(offline.Probe(offline.LOOPBACK, connected=True, detail="connected"),
            offline.Probe("1.1.1.1:443", connected=False, detail="Operation not permitted")),
    features=tuple(offline.Feature(name, ok=True, detail="200") for name in offline.FEATURES))

TABLE = GENERATED_DOC.as_posix()


def at_head(commit: str = COMMIT) -> Runner:
    def run(command: object) -> CommandResult:
        return CommandResult(0, commit + "\n", "")

    return run


def test_run_round_trips_through_the_file(tmp_path: Path) -> None:
    path = tmp_path / "logs" / "e2e.json"

    offline.write_run(RUN, path)

    assert offline.read_run(path) == RUN
    assert '"passed": true' in path.read_text()


def test_offline_passes_from_a_recorded_run(tmp_path: Path, make_ctx: MakeContext) -> None:
    offline.write_run(RUN, tmp_path / "e2e.json")

    result = offline.runs_offline(make_ctx(tmp_path, run=at_head()))

    assert result.status is Status.PASS
    assert "1.1.1.1:443 refused" in result.how
    assert offline.runs_on_own_hardware(make_ctx(tmp_path, run=at_head())).status is Status.PASS


def test_offline_is_manual_until_a_run_is_recorded(tmp_path: Path,
                                                  make_ctx: MakeContext) -> None:
    for check in (offline.runs_offline, offline.runs_on_own_hardware):
        result = check(make_ctx(tmp_path, run=at_head()))
        assert result.status is Status.MANUAL
        assert offline.E2E_COMMAND in result.how


def test_offline_fails_when_the_sandbox_leaks(tmp_path: Path, make_ctx: MakeContext) -> None:
    leak = offline.Probe("8.8.8.8:53", connected=True, detail="connected")
    leaked = replace(RUN, probes=(*RUN.probes, leak))
    offline.write_run(leaked, tmp_path / "e2e.json")

    assert offline.runs_offline(make_ctx(tmp_path, run=at_head())).status is Status.FAIL
    assert offline.runs_on_own_hardware(make_ctx(tmp_path, run=at_head())).status is Status.FAIL


def test_offline_fails_when_loopback_was_blocked(tmp_path: Path, make_ctx: MakeContext) -> None:
    refused = offline.Probe(offline.LOOPBACK, connected=False, detail="refused")
    blocked = replace(RUN, probes=(refused, RUN.probes[1]))
    offline.write_run(blocked, tmp_path / "e2e.json")

    assert offline.runs_offline(make_ctx(tmp_path, run=at_head())).status is Status.FAIL


def test_offline_fails_on_a_failed_feature(tmp_path: Path, make_ctx: MakeContext) -> None:
    broken = replace(RUN, features=tuple(
        offline.Feature(f.name, ok=False, detail="503") if f.name == "/api/ask" else f
        for f in RUN.features[:-1]))
    offline.write_run(broken, tmp_path / "e2e.json")

    result = offline.runs_offline(make_ctx(tmp_path, run=at_head()))

    assert result.status is Status.FAIL
    assert "/api/ask" in result.how
    assert "/api/stt" in result.how


def test_a_malformed_result_file_fails(tmp_path: Path, make_ctx: MakeContext) -> None:
    (tmp_path / "e2e.json").write_text('{"date": "x"}')

    result = offline.runs_offline(make_ctx(tmp_path, run=at_head()))

    assert result.status is Status.FAIL
    assert "not an offline run result" in result.how


def test_a_result_outside_the_repository_is_shown_by_file_name(tmp_path: Path,
                                                              make_ctx: MakeContext) -> None:
    outside = tmp_path / "machine-local" / "scratch" / "e2e-offline.json"
    offline.write_run(RUN, outside)
    repo = tmp_path / "repo"
    repo.mkdir()
    entries = [Entry(Requirement("OFF-1", "claim", "offline"), offline.runs_offline)]

    document = markdown(evaluate(entries, make_ctx(repo, run=at_head(), e2e_result=outside)))

    assert "e2e-offline.json" in document
    assert "machine-local" not in document
    assert str(tmp_path) not in document


def test_a_run_at_another_commit_must_be_repeated(tmp_path: Path, make_ctx: MakeContext) -> None:
    offline.write_run(RUN, tmp_path / "e2e.json")

    for check in (offline.runs_offline, offline.runs_on_own_hardware):
        result = check(make_ctx(tmp_path, run=at_head("b" * 40)))
        assert result.status is Status.MANUAL
        assert "re-run make e2e" in result.how
        assert "aaaaaaaaaaaa" in result.how


def test_a_run_on_a_dirty_tree_must_be_repeated(tmp_path: Path, make_ctx: MakeContext) -> None:
    offline.write_run(replace(RUN, dirty=True), tmp_path / "e2e.json")

    result = offline.runs_offline(make_ctx(tmp_path, run=at_head()))

    assert result.status is Status.MANUAL
    assert "uncommitted changes" in result.how


def test_a_result_without_a_commit_counts_as_stale(tmp_path: Path, make_ctx: MakeContext) -> None:
    offline.write_run(RUN, tmp_path / "e2e.json")
    old = (tmp_path / "e2e.json").read_text().replace(f'"commit": "{COMMIT}",', "")
    (tmp_path / "e2e.json").write_text(old)

    assert offline.runs_offline(make_ctx(tmp_path, run=at_head())).status is Status.MANUAL


def git_history(head: str, *, ancestor: bool, changed: str) -> Runner:
    """HEAD, whether the recorded commit is its ancestor, and the files changed since it."""
    def run(command: Sequence[str]) -> CommandResult:
        if command[1] == "merge-base":
            return CommandResult(0 if ancestor else 1, "", "")
        if command[1] == "diff":
            return CommandResult(0, changed, "")
        return CommandResult(0, head + "\n", "")

    return run


@pytest.mark.parametrize(("ancestor", "changed", "status"), [
    (True, f"{TABLE}\n", Status.PASS),
    (True, f"{TABLE}\nserver/api.py\n", Status.MANUAL),
    (False, f"{TABLE}\n", Status.MANUAL),
])
def test_only_a_regenerated_table_may_follow_the_run(tmp_path: Path, make_ctx: MakeContext,
                                                     *, ancestor: bool, changed: str,
                                                     status: Status) -> None:
    offline.write_run(RUN, tmp_path / "e2e.json")

    result = offline.runs_offline(make_ctx(tmp_path, run=git_history("b" * 40, ancestor=ancestor,
                                                                     changed=changed)))

    assert result.status is status


def test_the_offline_run_records_every_api_route() -> None:
    # FastAPI keeps each included router whole; its routes carry their full paths.
    routers = [getattr(included, "original_router", None)
               for included in build_app(load_settings({"FM_TOKEN": "t" * 32})).routes]
    paths = {route.path for router in routers if isinstance(router, APIRouter)
             for route in router.routes if isinstance(route, APIRoute)
             and route.path.startswith("/api/")}
    assert paths
    assert paths <= set(offline.FEATURES)
