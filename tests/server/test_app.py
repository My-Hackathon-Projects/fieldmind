from dataclasses import replace

from fastapi.testclient import TestClient

from server.app import app
from server.pairing import pairing_banner, pairing_url, startup_banner
from server.settings import load_settings

FAKE_TOKEN = "fake-pairing-token-0123456789abcdef"
client = TestClient(app)


def test_responses_carry_security_headers_even_when_refused() -> None:
    resp = client.get("/api/wellbores")
    assert resp.status_code == 401
    headers = resp.headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert "media-src 'self' blob:" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert "microphone=(self)" in headers["permissions-policy"]


def test_shell_is_cross_origin_isolated_and_may_run_wasm_workers() -> None:
    headers = client.get("/").headers
    assert headers["cross-origin-opener-policy"] == "same-origin"
    assert headers["cross-origin-embedder-policy"] == "require-corp"
    assert "script-src 'self' 'wasm-unsafe-eval';" in headers["content-security-policy"]
    assert "worker-src 'self' blob:;" in headers["content-security-policy"]


def test_api_docs_are_disabled() -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path


def test_the_app_shell_is_served() -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert '<script type="module" src="/js/main.js">' in resp.text


def test_the_pairing_banner_shows_the_address_with_the_token_and_a_qr_code() -> None:
    settings = load_settings({"FM_TOKEN": f"{FAKE_TOKEN}+1", "FM_HOST_IP": "192.168.8.10",
                              "FM_PORT": "8443"})

    banner = pairing_banner(settings)

    assert f"https://192.168.8.10:8443/#token={FAKE_TOKEN}%2B1\n" in banner
    assert "\u2588" in banner


def test_a_terminal_gets_the_pairing_banner_with_the_token() -> None:
    settings = load_settings({"FM_TOKEN": FAKE_TOKEN, "FM_HOST_IP": "192.168.8.10"})

    assert startup_banner(settings, terminal=True) == pairing_banner(settings)


def test_output_that_is_not_a_terminal_gets_the_address_without_the_token() -> None:
    settings = load_settings({"FM_TOKEN": FAKE_TOKEN, "FM_HOST_IP": "192.168.8.10",
                              "FM_PORT": "8443"})

    banner = startup_banner(settings, terminal=False)

    assert FAKE_TOKEN not in banner
    assert "https://192.168.8.10:8443/\n" in banner
    assert "run the server in a terminal to see the pairing code" in banner.lower()


def test_the_banner_uses_the_lan_address_when_no_host_is_set() -> None:
    settings = replace(load_settings({"FM_TOKEN": FAKE_TOKEN}), host_ip="")
    assert pairing_url(settings, find_address=lambda: "10.0.0.7").startswith("https://10.0.0.7:8443/")


def test_an_explicit_host_wins_over_the_lan_address() -> None:
    settings = load_settings({"FM_TOKEN": FAKE_TOKEN, "FM_HOST_IP": "192.168.8.10"})
    assert pairing_url(settings, find_address=lambda: "10.0.0.7").startswith("https://192.168.8.10:")


def test_app_files_are_checked_with_the_laptop_before_a_cached_copy_is_used() -> None:
    for path in ("/", "/js/main.js", "/style.css"):
        resp = client.get(path)
        assert resp.headers["cache-control"] == "no-cache", path
        assert resp.headers.get("etag"), path
