import logging
import os
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.modelfiles import UNAVAILABLE, ModelFiles, model_router

WEIGHTS = b"GGUF problem weights, version 1"
NAME = "problem.gguf"
URL = f"/models/{NAME}"


def client(folder: Path, model: Path) -> TestClient:
    app = FastAPI()
    app.include_router(model_router("/models", ModelFiles(folder, {NAME: model})))
    return TestClient(app)


@pytest.fixture
def models(tmp_path: Path) -> Path:
    folder = tmp_path / "models"
    folder.mkdir(mode=0o700)
    (folder / "fm-problem.gguf").write_bytes(WEIGHTS)
    return folder


def open_descriptors() -> int:
    return len(list(Path("/dev/fd").iterdir()))


def assert_refused(response_status: int, body: object, caplog: pytest.LogCaptureFixture,
                   reason: str) -> None:
    assert response_status == 503
    assert body == {"detail": UNAVAILABLE}
    assert any(reason in record.getMessage() for record in caplog.records), caplog.text


def test_the_file_is_served_with_its_length_and_a_strong_etag(models: Path) -> None:
    api = client(models, models / "fm-problem.gguf")

    resp = api.get(URL)
    head = api.head(URL)

    assert resp.status_code == 200
    assert resp.content == WEIGHTS
    assert resp.headers["content-length"] == str(len(WEIGHTS))
    assert resp.headers["content-type"] == "application/octet-stream"
    assert resp.headers["accept-ranges"] == "bytes"
    assert resp.headers["etag"].startswith('"')
    assert head.status_code == 200
    assert head.content == b""
    assert head.headers["content-length"] == str(len(WEIGHTS))
    assert head.headers["etag"] == resp.headers["etag"]


@pytest.mark.parametrize(("value", "start", "end"), [
    ("bytes=5-11", 5, 12), ("bytes=5-", 5, len(WEIGHTS)), ("bytes=-4", len(WEIGHTS) - 4,
                                                          len(WEIGHTS)),
    ("bytes=0-999999", 0, len(WEIGHTS))])
def test_a_single_range_gets_only_those_bytes(models: Path, value: str, start: int,
                                              end: int) -> None:
    resp = client(models, models / "fm-problem.gguf").get(URL, headers={"Range": value})

    assert resp.status_code == 206
    assert resp.content == WEIGHTS[start:end]
    assert resp.headers["content-range"] == f"bytes {start}-{end - 1}/{len(WEIGHTS)}"
    assert resp.headers["content-length"] == str(end - start)


def test_a_range_past_the_end_is_416(models: Path) -> None:
    resp = client(models, models / "fm-problem.gguf").get(URL, headers={"Range": "bytes=999-"})

    assert resp.status_code == 416
    assert resp.headers["content-range"] == f"bytes */{len(WEIGHTS)}"


@pytest.mark.parametrize("value", ["bytes=0-1,4-5", "items=0-1", "bytes=7-3", "bytes=-"])
def test_a_range_that_is_not_one_valid_byte_range_gets_the_whole_file(models: Path,
                                                                      value: str) -> None:
    resp = client(models, models / "fm-problem.gguf").get(URL, headers={"Range": value})

    assert resp.status_code == 200
    assert resp.content == WEIGHTS


def test_a_range_is_only_honoured_for_the_current_etag(models: Path) -> None:
    api = client(models, models / "fm-problem.gguf")
    etag = api.head(URL).headers["etag"]

    same = api.get(URL, headers={"Range": "bytes=5-11", "If-Range": etag})
    other = api.get(URL, headers={"Range": "bytes=5-11", "If-Range": '"another"'})

    assert same.status_code == 206
    assert other.status_code == 200
    assert other.content == WEIGHTS


def test_a_name_that_is_not_served_is_404(models: Path) -> None:
    resp = client(models, models / "fm-problem.gguf").get("/models/fm-problem.gguf")

    assert resp.status_code == 404
    assert resp.json() == {"detail": "not served"}


def test_a_symlink_swapped_in_after_start_is_refused(
        models: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    api = client(models, models / "fm-problem.gguf")
    secret = tmp_path / "secret.txt"
    secret.write_bytes(b"SECRET")
    (models / "fm-problem.gguf").unlink()
    (models / "fm-problem.gguf").symlink_to(secret)

    resp = api.get(URL)

    assert_refused(resp.status_code, resp.json(), caplog, "could not be opened")
    assert b"SECRET" not in resp.content


def test_a_hard_link_to_another_file_swapped_in_after_start_is_refused(
        models: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    api = client(models, models / "fm-problem.gguf")
    secret = tmp_path / "secret.txt"
    secret.write_bytes(b"SECRET")
    (models / "fm-problem.gguf").unlink()
    os.link(secret, models / "fm-problem.gguf")

    resp = api.get(URL)
    head = api.head(URL)

    assert_refused(resp.status_code, resp.json(), caplog, "changed since start-up")
    assert head.status_code == 503


def test_a_file_rewritten_in_place_after_start_is_refused(
        models: Path, caplog: pytest.LogCaptureFixture) -> None:
    api = client(models, models / "fm-problem.gguf")
    (models / "fm-problem.gguf").write_bytes(WEIGHTS + b" retrained")

    resp = api.get(URL)

    assert_refused(resp.status_code, resp.json(), caplog, "changed since start-up")


def test_a_symlinked_folder_in_the_path_is_refused_even_to_the_same_file(
        models: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    (models / "task").mkdir(mode=0o700)
    model = models / "task" / "fm-problem.gguf"
    model.write_bytes(WEIGHTS)
    api = client(models, model)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.link(model, elsewhere / "fm-problem.gguf")
    (models / "task").rename(tmp_path / "moved")
    (models / "task").symlink_to(elsewhere)

    resp = api.get(URL)

    assert_refused(resp.status_code, resp.json(), caplog, "could not be opened")


def test_a_models_folder_replaced_after_start_does_not_change_what_is_served(
        models: Path, tmp_path: Path) -> None:
    api = client(models, models / "fm-problem.gguf")
    models.rename(tmp_path / "old-models")
    models.mkdir(mode=0o700)
    (models / "fm-problem.gguf").write_bytes(b"SECRET")

    resp = api.get(URL)

    assert resp.status_code == 200
    assert resp.content == WEIGHTS


def test_a_fifo_swapped_in_after_start_is_refused_without_waiting(
        models: Path, caplog: pytest.LogCaptureFixture) -> None:
    api = client(models, models / "fm-problem.gguf")
    (models / "fm-problem.gguf").unlink()
    os.mkfifo(models / "fm-problem.gguf")

    resp = api.get(URL)

    assert resp.status_code == 503
    assert resp.json() == {"detail": UNAVAILABLE}


def test_a_file_missing_at_start_is_refused_even_once_it_appears(
        models: Path, caplog: pytest.LogCaptureFixture) -> None:
    api = client(models, models / "fm-activity.gguf")
    (models / "fm-activity.gguf").write_bytes(WEIGHTS)

    resp = api.get(URL)

    assert_refused(resp.status_code, resp.json(), caplog, "missing at start-up")


def test_a_folder_in_place_of_the_file_at_start_up_is_refused(models: Path) -> None:
    (models / "task.gguf").mkdir()
    with pytest.raises(ValueError, match=re.escape(
            "task.gguf in the models folder is not a regular file")):
        ModelFiles(models, {NAME: models / "task.gguf"})


def test_a_file_that_cannot_be_opened_at_start_up_is_refused(models: Path) -> None:
    model = models / "fm-problem.gguf"
    model.chmod(0)
    with pytest.raises(PermissionError, match=re.escape(
            "fm-problem.gguf in the models folder could not be opened at start-up")):
        ModelFiles(models, {NAME: model})


def test_a_missing_models_folder_serves_nothing(tmp_path: Path,
                                                caplog: pytest.LogCaptureFixture) -> None:
    resp = client(tmp_path / "models", tmp_path / "models" / "fm-problem.gguf").get(URL)

    assert_refused(resp.status_code, resp.json(), caplog, "missing at start-up")


def test_every_answer_closes_the_file_it_opened(models: Path, tmp_path: Path) -> None:
    api = client(models, models / "fm-problem.gguf")
    api.get(URL)
    before = open_descriptors()

    api.get(URL)
    api.head(URL)
    api.get(URL, headers={"Range": "bytes=5-11"})
    api.get(URL, headers={"Range": "bytes=999-"})
    (models / "fm-problem.gguf").write_bytes(WEIGHTS + b" retrained")
    api.get(URL)

    assert open_descriptors() == before


def test_a_refusal_is_logged_as_a_warning_with_the_file(
        models: Path, caplog: pytest.LogCaptureFixture) -> None:
    api = client(models, models / "fm-problem.gguf")
    (models / "fm-problem.gguf").write_bytes(WEIGHTS + b" retrained")

    with caplog.at_level(logging.WARNING, logger="server.modelfiles"):
        api.get(URL)

    [record] = [r for r in caplog.records if r.name == "server.modelfiles"]
    assert record.levelno == logging.WARNING
    assert "fm-problem.gguf" in record.getMessage()
