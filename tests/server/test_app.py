from fastapi.testclient import TestClient

from server.app import app
from server.pairing import pairing_banner
from server.settings import load_settings

client = TestClient(app)


def test_health_reports_ok() -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_responses_carry_security_headers() -> None:
    headers = client.get("/api/health").headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert "media-src 'self' blob:" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert "microphone=(self)" in headers["permissions-policy"]


def test_api_docs_are_disabled() -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path


def test_the_app_shell_is_served() -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert '<script type="module" src="/js/main.js">' in resp.text


def test_the_pairing_banner_shows_the_address_with_the_token_and_a_qr_code() -> None:
    settings = load_settings({"FM_TOKEN": "fake-token+1", "FM_HOST_IP": "192.168.8.10",
                              "FM_PORT": "8443"})

    banner = pairing_banner(settings)

    assert "https://192.168.8.10:8443/#token=fake-token%2B1\n" in banner
    assert "\u2588" in banner
