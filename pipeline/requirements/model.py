"""The data shapes every check shares: a requirement, the result of its check, and the context."""

import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from pipeline.config import METRICS_FILE, ROOT

COMMAND_TIMEOUT_S = 60.0
COMMAND_NOT_FOUND = 127
E2E_RESULT_FILE = Path("logs") / "e2e-offline.json"
README = Path("README.md")
EVALUATE_HINT = "run make evaluate"


class Status(StrEnum):
    """Each status is written as its own name, in capitals."""

    @staticmethod
    def _generate_next_value_(name: str, _start: int, _count: int, _last_values: list[str]) -> str:
        return name

    PASS = auto()
    FAIL = auto()
    MANUAL = auto()
    SKIP = auto()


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
    return Context(root=root, run=run_command, metrics=root / METRICS_FILE.relative_to(ROOT),
                   e2e_result=e2e_result or root / E2E_RESULT_FILE)


def skip_missing(missing: Sequence[str]) -> Result:
    """SKIP is only for local inputs that are git-ignored and absent, for example in CI."""
    return Result(Status.SKIP, "local input not present: " + ", ".join(missing), tuple(missing))


def shown(ctx: Context, path: Path) -> str:
    """A path as evidence: relative to the repository, or only its file name when it is outside,
    so the generated table never names a folder on one machine."""
    return str(path.relative_to(ctx.root)) if path.is_relative_to(ctx.root) else path.name
