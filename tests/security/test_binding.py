"""The HTTPS API listens on the loopback address unless the laptop's address is given, so a fresh
start is not reachable from the network by accident."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LOOPBACK = "127.0.0.1"
LAN_ADDRESS = "192.168.8.10"
START_TARGETS = ("serve", "run")
HOST_FLAG = re.compile(r"--host (\S+)")


def bind_address(target: str, host_ip: str = "", host: str | None = None) -> str:
    """The address `make -n <target>` would bind, with FM_HOST_IP and the HOST make variable."""
    env = {**os.environ, "FM_HOST_IP": host_ip}
    override = [] if host is None else [f"HOST={host}"]
    make = shutil.which("make")
    if make is None:
        pytest.fail("make is not on PATH; these checks read the make targets")
    done = subprocess.run([make, "-n", "-C", str(ROOT), target, f"PY={sys.executable}",
                           *override], capture_output=True, text=True, env=env, check=True)
    hosts = [match.group(1) for match in HOST_FLAG.finditer(done.stdout)]
    assert len(hosts) == 1, done.stdout
    return hosts[0]


@pytest.mark.parametrize("target", START_TARGETS)
def test_the_api_binds_to_loopback_by_default(target: str) -> None:
    assert bind_address(target) == LOOPBACK


@pytest.mark.parametrize("target", START_TARGETS)
def test_the_laptop_address_opens_the_api_to_the_network(target: str) -> None:
    assert bind_address(target, host_ip=LAN_ADDRESS) == LAN_ADDRESS
    assert bind_address(target, host=LAN_ADDRESS) == LAN_ADDRESS
