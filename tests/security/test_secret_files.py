"""Secrets and certificates stay out of git: the files that hold them are ignored and none is
tracked."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SECRET_PATHS = (".env", "certs/cert.pem", "certs/key.pem", "rootCA-key.pem", ".config/distil")
SECRET_SUFFIXES = (".pem", ".key", ".p12")
SECRET_NAMES = (".env",)


def git(*args: str) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("git")
    if executable is None:
        pytest.fail("git is not on PATH; these checks list files with git")
    return subprocess.run([executable, *args], capture_output=True, text=True, cwd=ROOT,
                          check=False)


@pytest.mark.parametrize("path", SECRET_PATHS)
def test_a_secret_file_is_ignored_by_git(path: str) -> None:
    assert git("check-ignore", "--quiet", "--no-index", path).returncode == 0, path


def test_no_secret_file_is_tracked() -> None:
    tracked = git("ls-files").stdout.split()
    secrets = [name for name in tracked
               if name.endswith(SECRET_SUFFIXES) or Path(name).name in SECRET_NAMES]
    assert secrets == []
