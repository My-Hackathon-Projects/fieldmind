from fastapi.testclient import TestClient

from server.main import app

client = TestClient(app)


def test_health_reports_ok():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_responses_carry_security_headers():
    headers = client.get("/api/health").headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert "media-src 'self' blob:" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert "microphone=(self)" in headers["permissions-policy"]


def test_api_docs_are_disabled():
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path


def test_mic_test_page_is_served():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "/mic-test.js" in resp.text
