"""The data shapes every check shares: a requirement, the result of its check, and the context."""

import hashlib
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pipeline.config import ROOT

COMMAND_TIMEOUT_S = 60.0
HASH_CHUNK_BYTES = 1 << 20
COMMAND_NOT_FOUND = 127
METRICS_FILE = Path("results") / "metrics.json"
E2E_RESULT_FILE = Path("logs") / "e2e-offline.json"
EVALUATE_HINT = "run make evaluate"


class Status(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    MANUAL = "MANUAL"
    SKIP = "SKIP"


@dataclass(frozen=True)
class Requirement:
    id: str
    source: str
    text: str


@dataclass(frozen=True)
class Result:
    """How the requirement is met; evidence items are file paths, commands or URLs."""

    status: Status
    how: str
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str]], CommandResult]


@dataclass(frozen=True)
class Context:
    root: Path
    run: Runner
    metrics: Path
    e2e_result: Path


Check = Callable[[Context], Result]


@dataclass(frozen=True)
class Entry:
    requirement: Requirement
    check: Check


@dataclass(frozen=True)
class Row:
    requirement: Requirement
    result: Result


def run_command(command: Sequence[str]) -> CommandResult:
    """Run a command from the repository root; a missing program is reported, not raised."""
    try:
        done = subprocess.run(list(command), capture_output=True, text=True, cwd=ROOT,
                              timeout=COMMAND_TIMEOUT_S, check=False)
    except FileNotFoundError as err:
        return CommandResult(COMMAND_NOT_FOUND, "", f"{command[0]} not found: {err}")
    return CommandResult(done.returncode, done.stdout, done.stderr)


def default_context(root: Path = ROOT, e2e_result: Path | None = None) -> Context:
    return Context(root=root, run=run_command, metrics=root / METRICS_FILE,
                   e2e_result=e2e_result or root / E2E_RESULT_FILE)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def missing_inputs(root: Path, paths: Sequence[Path]) -> list[str]:
    return [str(path) for path in paths if not (root / path).exists()]


def skip_missing(missing: Sequence[str]) -> Result:
    """SKIP is only for local inputs that are git-ignored and absent, for example in CI."""
    return Result(Status.SKIP, "local input not present: " + ", ".join(missing), tuple(missing))


def shown(ctx: Context, path: Path) -> str:
    """A path as evidence: relative to the repository when it is inside it."""
    return str(path.relative_to(ctx.root)) if path.is_relative_to(ctx.root) else str(path)
