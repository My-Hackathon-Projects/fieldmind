"""What CI runs and installs: actions pinned by commit, no stored git credentials, a secret scan
over the whole history, and every Python dependency pinned to a version and its hashes."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
LOCKFILES = ("requirements.txt", "requirements-dev.txt", "requirements-build.txt")
MAKEFILE = ROOT / "Makefile"
INSTALL_TARGETS = ("install", "install-build")
PINNED_ACTION = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
CHECKOUT = "actions/checkout@"
READ_ONLY = {"contents": "read"}
SECRET_SCAN = "gitleaks git"
AUDITS = ("pip_audit", "npm audit")
NPM_AUDIT = "npm audit"
FULL_HISTORY = 0
REQUIREMENT = re.compile(r"^(?P<name>[A-Za-z0-9][\w.-]*)==(?P<version>\S+)")
HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}")
CONTINUATION = "\\"


def steps() -> list[dict[str, Any]]:
    found = []
    for workflow in WORKFLOWS:
        jobs = yaml.safe_load(workflow.read_text())["jobs"]
        found += [step for job in jobs.values() for step in job.get("steps", [])]
    return found


def requirement_blocks(text: str) -> list[str]:
    """Each requirement with its continuation lines (the hashes) joined into one string."""
    blocks: list[str] = []
    joined = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        joined += " " + stripped.removesuffix(CONTINUATION).strip()
        if not stripped.endswith(CONTINUATION):
            blocks.append(joined.strip())
            joined = ""
    return blocks


def make_recipe(target: str) -> str:
    match = re.search(rf"^{re.escape(target)}:\n((?:\t.*\n)+)", MAKEFILE.read_text(), re.MULTILINE)
    assert match, f"Makefile has no {target} target"
    return match.group(1)


def test_there_is_a_workflow_to_check() -> None:
    assert WORKFLOWS


def test_workflows_may_only_read_the_repository() -> None:
    grants = [yaml.safe_load(workflow.read_text()).get("permissions") for workflow in WORKFLOWS]
    assert grants == [READ_ONLY] * len(WORKFLOWS)


def test_every_action_is_pinned_to_a_full_commit() -> None:
    unpinned = [step["uses"] for step in steps()
                if "uses" in step and not PINNED_ACTION.match(step["uses"])]
    assert unpinned == []


def test_every_checkout_leaves_no_git_credentials_behind() -> None:
    checkouts = [step for step in steps() if step.get("uses", "").startswith(CHECKOUT)]
    assert checkouts
    assert [step.get("with", {}).get("persist-credentials") for step in checkouts] == [
        False] * len(checkouts)


def test_secrets_are_scanned_over_the_full_history() -> None:
    all_steps = steps()
    scans = [step for step in all_steps if SECRET_SCAN in step.get("run", "")]
    full_checkouts = [step for step in all_steps if step.get("uses", "").startswith(CHECKOUT)
                      and step.get("with", {}).get("fetch-depth") == FULL_HISTORY]
    assert scans
    assert full_checkouts


@pytest.mark.parametrize("lockfile", LOCKFILES)
def test_every_dependency_is_pinned_with_its_hashes(lockfile: str) -> None:
    blocks = requirement_blocks((ROOT / lockfile).read_text())
    loose = [block for block in blocks if not (REQUIREMENT.match(block) and HASH.search(block))]
    assert blocks
    assert loose == []


@pytest.mark.parametrize("target", INSTALL_TARGETS)
def test_installs_refuse_a_package_whose_hash_is_not_locked(target: str) -> None:
    assert "--require-hashes" in make_recipe(target)


def test_make_scan_audits_the_python_and_the_phone_app_dependencies() -> None:
    recipe = make_recipe("scan")
    assert [audit for audit in AUDITS if audit not in recipe] == []


def test_ci_audits_the_phone_app_dependencies() -> None:
    assert any(step.get("run", "").strip() == NPM_AUDIT for step in steps())


def test_a_requirement_without_a_hash_is_found() -> None:
    blocks = requirement_blocks("fastapi==1.0 \\\n    --hash=sha256:" + "a" * 64 + "\n"
                                "    # via something\nhttpx==2.0\n")
    assert blocks == ["fastapi==1.0 --hash=sha256:" + "a" * 64, "httpx==2.0"]
