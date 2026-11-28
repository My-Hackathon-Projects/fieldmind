"""The offline claim: the recorded result of the last sandboxed end-to-end run.

tests/e2e/test_offline.py writes the result file; FM_E2E_RESULT moves it (default
logs/e2e-offline.json, git-ignored).
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pipeline.requirements.model import Context, Result, Status, shown

E2E_COMMAND = "pytest -m e2e tests/e2e/test_offline.py"
RESULT_ENV = "FM_E2E_RESULT"
FEATURES = ("/api/health", "/api/wellbores", "/api/stats", "/api/ondevice",
            "/models/activity.gguf", "/models/problem.gguf", "/api/classify",
            "/api/classify with wellbore", "/api/ask", "/api/tts", "/api/stt")
LOOPBACK = "loopback"


@dataclass(frozen=True)
class Probe:
    """One connection tried from inside the sandbox, and whether it got through."""

    target: str
    connected: bool
    detail: str


@dataclass(frozen=True)
class Feature:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class OfflineRun:
    date: str
    command: str
    profile: str
    probes: tuple[Probe, ...]
    features: tuple[Feature, ...]

    @property
    def sandbox_holds(self) -> bool:
        """Loopback connects and every outside target is refused."""
        loopback = [p for p in self.probes if p.target == LOOPBACK]
        outside = [p for p in self.probes if p.target != LOOPBACK]
        return (bool(loopback) and all(p.connected for p in loopback) and bool(outside)
                and not any(p.connected for p in outside))

    @property
    def failed_features(self) -> list[str]:
        done = {f.name for f in self.features if f.ok}
        return [name for name in FEATURES if name not in done]

    @property
    def passed(self) -> bool:
        return self.sandbox_holds and not self.failed_features


def write_run(run: OfflineRun, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**asdict(run), "passed": run.passed}, indent=2) + "\n")


def read_run(path: Path) -> OfflineRun:
    data: Any = json.loads(path.read_text())
    try:
        return OfflineRun(
            date=str(data["date"]), command=str(data["command"]), profile=str(data["profile"]),
            probes=tuple(Probe(str(p["target"]), bool(p["connected"]), str(p["detail"]))
                         for p in data["probes"]),
            features=tuple(Feature(str(f["name"]), bool(f["ok"]), str(f["detail"]))
                           for f in data["features"]))
    except (KeyError, TypeError) as err:
        raise ValueError(f"{path} is not an offline run result: missing {err}") from err


def _recorded(ctx: Context) -> OfflineRun | Result:
    if not ctx.e2e_result.is_file():
        return Result(Status.MANUAL, f"no recorded run; run {E2E_COMMAND} on the laptop with the "
                                     "models present", (E2E_COMMAND,))
    try:
        return read_run(ctx.e2e_result)
    except ValueError as err:
        return Result(Status.FAIL, str(err), (shown(ctx, ctx.e2e_result),))


def runs_offline(ctx: Context) -> Result:
    run = _recorded(ctx)
    if isinstance(run, Result):
        return run
    evidence = (shown(ctx, ctx.e2e_result), E2E_COMMAND, "tests/e2e/test_offline.py")
    refused = ", ".join(p.target for p in run.probes if p.target != LOOPBACK and not p.connected)
    if not run.sandbox_holds:
        return Result(Status.FAIL, f"run of {run.date}: the sandbox let an outside connection "
                                   "through or blocked loopback", evidence)
    if run.failed_features:
        return Result(Status.FAIL, f"run of {run.date} with outbound network denied: failed "
                                   f"{', '.join(run.failed_features)}", evidence)
    return Result(Status.PASS, f"run of {run.date} under sandbox-exec with outbound network "
                               f"denied except loopback ({refused} refused inside the sandbox): "
                               f"all {len(FEATURES)} features answered", evidence)


def runs_on_own_hardware(ctx: Context) -> Result:
    run = _recorded(ctx)
    if isinstance(run, Result):
        return run
    evidence = (shown(ctx, ctx.e2e_result), E2E_COMMAND)
    if not run.passed:
        return Result(Status.FAIL, f"the recorded run of {run.date} did not pass", evidence)
    return Result(Status.PASS, f"run of {run.date}: the activity, problem and answer models ran "
                               "in llama-server on this laptop (127.0.0.1) and answered every "
                               "feature", evidence)
