import os
from pathlib import Path

import pytest

from pipeline.paths import inside, owner_only, replace_atomically


def test_a_file_inside_the_folder_is_returned_resolved(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    target = tmp_path / "models" / "fm.gguf"
    target.write_bytes(b"GGUF")
    assert inside(tmp_path / "models" / "." / "fm.gguf", tmp_path / "models") == target.resolve()


@pytest.mark.parametrize("escape", ["../secret.txt", "../models-other/fm.gguf"])
def test_a_path_that_climbs_out_is_refused(tmp_path: Path, escape: str) -> None:
    (tmp_path / "models").mkdir()
    with pytest.raises(ValueError, match="outside"):
        inside(tmp_path / "models" / escape, tmp_path / "models")


def test_a_symlink_that_points_out_is_refused(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "secret.txt").write_text("x")
    (tmp_path / "models" / "link.gguf").symlink_to(tmp_path / "secret.txt")
    with pytest.raises(ValueError, match="outside"):
        inside(tmp_path / "models" / "link.gguf", tmp_path / "models")


def test_a_file_only_its_owner_can_change_is_trusted(tmp_path: Path) -> None:
    target = tmp_path / "fm.gguf"
    target.write_bytes(b"GGUF")
    target.chmod(0o644)
    assert owner_only(target) == target.resolve()


def test_a_file_others_can_write_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "fm.gguf"
    target.write_bytes(b"GGUF")
    target.chmod(0o666)
    with pytest.raises(PermissionError, match="writable by other accounts"):
        owner_only(target)


def test_a_folder_others_can_write_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "models"
    folder.mkdir()
    (folder / "fm.gguf").write_bytes(b"GGUF")
    folder.chmod(0o777)
    with pytest.raises(PermissionError, match="models is writable"):
        owner_only(folder / "fm.gguf")


def test_a_file_in_a_sticky_shared_folder_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "shared"
    folder.mkdir()
    (folder / "fm.gguf").write_bytes(b"GGUF")
    folder.chmod(0o1777)
    with pytest.raises(PermissionError, match="shared is writable by other accounts"):
        owner_only(folder / "fm.gguf")


def test_a_sticky_shared_folder_itself_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "shared"
    folder.mkdir()
    folder.chmod(0o1777)
    with pytest.raises(PermissionError, match="shared is writable by other accounts"):
        owner_only(folder)


def test_a_private_folder_inside_a_sticky_shared_folder_is_trusted(tmp_path: Path) -> None:
    mine = tmp_path / "shared" / "mine"
    mine.mkdir(parents=True)
    (mine / "fm.gguf").write_bytes(b"GGUF")
    mine.chmod(0o700)
    (tmp_path / "shared").chmod(0o1777)
    assert owner_only(mine / "fm.gguf") == (mine / "fm.gguf").resolve()


def test_a_folder_others_can_open_inside_a_sticky_shared_folder_is_refused(
        tmp_path: Path) -> None:
    readable = tmp_path / "shared" / "readable"
    readable.mkdir(parents=True)
    (readable / "fm.gguf").write_bytes(b"GGUF")
    readable.chmod(0o755)
    (tmp_path / "shared").chmod(0o1777)
    with pytest.raises(PermissionError, match="shared is writable by other accounts"):
        owner_only(readable / "fm.gguf")


def test_a_file_of_another_account_is_refused(tmp_path: Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "fm.gguf"
    target.write_bytes(b"GGUF")
    monkeypatch.setattr(os, "getuid", lambda: target.stat().st_uid + 1)
    with pytest.raises(PermissionError, match="another account"):
        owner_only(target)


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        owner_only(tmp_path / "missing.gguf")


def test_a_file_is_replaced_only_once_it_is_whole(tmp_path: Path) -> None:
    target = tmp_path / "flags.parquet"
    target.write_text("old")

    def fails(partial: Path) -> None:
        partial.write_text("half")
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        replace_atomically(target, fails)
    replace_atomically(tmp_path / "new.json", lambda partial: partial.write_text("whole"))

    assert target.read_text() == "old"
    assert (tmp_path / "new.json").read_text() == "whole"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["flags.parquet", "new.json"]
