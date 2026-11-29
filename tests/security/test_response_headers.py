"""Every response carries the whole Content Security Policy and Permissions Policy, written out here
in full so that any loosening of either shows up as a failing test."""

import pytest
from fastapi.testclient import TestClient

from server.app import build_app
from server.settings import load_settings

TOKEN = "response-header-test-token-0123456789abcdef"
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self' blob:; "
    "media-src 'self' blob:; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
PERMISSIONS_POLICY = "microphone=(self), camera=(), geolocation=()"
# The app shell, a refused API call (no token) and a path that does not exist.
PATHS = ("/", "/api/wellbores", "/no-such-file")


@pytest.fixture
def client() -> TestClient:
    return TestClient(build_app(load_settings({"FM_TOKEN": TOKEN})))


@pytest.mark.parametrize("path", PATHS)
def test_every_response_carries_the_whole_content_security_policy(client: TestClient,
                                                                  path: str) -> None:
    assert client.get(path).headers["content-security-policy"] == CONTENT_SECURITY_POLICY


@pytest.mark.parametrize("path", PATHS)
def test_every_response_carries_the_whole_permissions_policy(client: TestClient,
                                                             path: str) -> None:
    assert client.get(path).headers["permissions-policy"] == PERMISSIONS_POLICY
