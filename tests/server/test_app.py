import json
import logging
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from pipeline.data.load_chdb import load
from server.app import app, build_app, serving
from server.pairing import pairing_banner, pairing_url, startup_banner
from server.settings import load_settings
from server.store import Store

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




def test_start_up_serves_the_store_prints_the_address_and_closes_the_store_on_shut_down(
        store_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "labels.json").write_text(json.dumps({"labels": ["drilling_drill"]}))
    settings = replace(load_settings({"FM_TOKEN": FAKE_TOKEN, "FM_HOST_IP": "192.168.8.10"}),
                       chdb_path=store_path, data_dir=tmp_path)
    closed: list[Path] = []

    class RecordingStore(Store):
        def close(self) -> None:
            super().close()
            closed.append(store_path)

    monkeypatch.setattr("server.app.Store", RecordingStore)

    with TestClient(build_app(settings, serving(settings))) as served:
        wellbores = served.get("/api/wellbores",
                               headers={"Authorization": f"Bearer {FAKE_TOKEN}"}).json()

    assert wellbores == {"wellbores": ["NO 1/1-A", "NO 2/2-B"]}
    printed = capsys.readouterr().out
    assert "FieldMind is serving at https://192.168.8.10:8443/" in printed
    assert FAKE_TOKEN not in printed
    assert closed == [store_path]


def test_a_store_without_crew_flagged_training_events_starts_without_past_incidents(
        tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    columns = ["doc", "wellbore", "t_start", "t_end", "comment", "md_m", "hours", "date", "label",
               "problem", "state_detail", "split"]
    rows = [("R1", "NO 1/1-A", "2001-01-01T01:00:00+01:00", "2001-01-01T02:00:00+01:00",
             "Drilled ahead", 1000.0, 1.0, "2001-01-01", "drilling_drill", "ok", "success",
             "train")]
    pd.DataFrame(rows, columns=columns).to_parquet(tmp_path / "activities.parquet")
    load(tmp_path / "activities.parquet", tmp_path / "fieldmind.chdb")
    (tmp_path / "labels.json").write_text(json.dumps({"labels": ["drilling_drill"]}))
    settings = replace(load_settings({"FM_TOKEN": FAKE_TOKEN, "FM_HOST_IP": "192.168.8.10"}),
                       chdb_path=tmp_path / "fieldmind.chdb", data_dir=tmp_path)

    with caplog.at_level(logging.WARNING), \
            TestClient(build_app(settings, serving(settings))) as served:
        answer = served.post("/api/incidents", json={"text": "Pipe stuck"},
                             headers={"Authorization": f"Bearer {FAKE_TOKEN}"})

    assert answer.status_code == 503
    assert answer.json() == {"detail": "past incidents are not loaded on this server"}
    assert any("no crew-flagged event" in record.getMessage() for record in caplog.records)
