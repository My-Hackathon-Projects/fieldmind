import hashlib
import io
import tarfile
from pathlib import Path

import pytest

from pipeline.inference.unpack import unpack

ADAPTER_CONFIG = "model-adapter/adapter_config.json"


def add_file(archive: tarfile.TarFile, name: str, data: bytes = b"{}") -> None:
    member = tarfile.TarInfo(name)
    member.size = len(data)
    archive.addfile(member, io.BytesIO(data))


def add_link(archive: tarfile.TarFile, name: str, kind: bytes, target: str) -> None:
    member = tarfile.TarInfo(name)
    member.type = kind
    member.linkname = target
    archive.addfile(member)


@pytest.fixture
def models(tmp_path: Path) -> Path:
    folder = tmp_path / "models"
    (folder / "activity").mkdir(parents=True)
    return folder


def archive_path(models: Path) -> Path:
    return models / "activity" / "model.tar"


def assert_untouched(models: Path) -> None:
    assert sorted(p.name for p in models.iterdir()) == ["activity"]
    assert sorted(p.name for p in (models / "activity").iterdir()) == ["model.tar"]


def good_archive(models: Path) -> Path:
    path = archive_path(models)
    with tarfile.open(path, "w") as archive:
        add_file(archive, ADAPTER_CONFIG, b'{"r": 64}')
        add_file(archive, "README.md", b"readme")
    return path


def test_a_good_archive_is_extracted_and_its_digest_recorded(models: Path) -> None:
    archive = good_archive(models)
    dest = models / "activity"
    unpack(archive, dest, models)
    assert (dest / ADAPTER_CONFIG).read_bytes() == b'{"r": 64}'
    assert (dest / "README.md").read_bytes() == b"readme"
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert (dest / "model.tar.sha256").read_text().split()[0] == digest
    assert sorted(p.name for p in models.iterdir()) == ["activity"]


def test_an_earlier_extraction_is_replaced(models: Path) -> None:
    dest = models / "activity"
    (dest / "model-adapter").mkdir()
    (dest / "model-adapter" / "stale.bin").write_bytes(b"old")
    unpack(good_archive(models), dest, models)
    assert not (dest / "model-adapter" / "stale.bin").exists()
    assert (dest / ADAPTER_CONFIG).exists()


@pytest.mark.parametrize(("name", "kind", "target"), [
    ("model-adapter/link.json", tarfile.SYMTYPE, "adapter_config.json"),
    ("model-adapter/hard.json", tarfile.LNKTYPE, ADAPTER_CONFIG),
    ("model-adapter/fifo", tarfile.FIFOTYPE, ""),
])
def test_members_that_are_not_files_or_folders_are_refused(
        models: Path, name: str, kind: bytes, target: str) -> None:
    path = archive_path(models)
    with tarfile.open(path, "w") as archive:
        add_file(archive, ADAPTER_CONFIG)
        add_link(archive, name, kind, target)
    with pytest.raises(ValueError, match="not a regular file or folder"):
        unpack(path, models / "activity", models)
    assert_untouched(models)


@pytest.mark.parametrize("name", ["../escaped.json", "/tmp/absolute.json",
                                  "model-adapter/../../escaped.json"])
def test_names_that_leave_the_folder_are_refused(models: Path, name: str) -> None:
    path = archive_path(models)
    with tarfile.open(path, "w") as archive:
        add_file(archive, ADAPTER_CONFIG)
        add_file(archive, name)
    with pytest.raises(ValueError, match="leaves the folder"):
        unpack(path, models / "activity", models)
    assert_untouched(models)
    assert not (models / "escaped.json").exists()


def test_an_archive_without_the_adapter_config_is_refused(models: Path) -> None:
    path = archive_path(models)
    with tarfile.open(path, "w") as archive:
        add_file(archive, "model-adapter/adapter_model.safetensors")
    with pytest.raises(ValueError, match="adapter_config.json"):
        unpack(path, models / "activity", models)
    assert_untouched(models)


def test_a_destination_outside_models_is_refused(models: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    with pytest.raises(ValueError, match="outside"):
        unpack(good_archive(models), elsewhere, models)


def test_a_destination_others_can_write_is_refused(models: Path) -> None:
    dest = models / "activity"
    archive = good_archive(models)
    dest.chmod(0o777)
    with pytest.raises(PermissionError, match="writable by other accounts"):
        unpack(archive, dest, models)
    assert_untouched(models)
