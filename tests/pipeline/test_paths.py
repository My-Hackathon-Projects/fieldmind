import os
from pathlib import Path

import pytest

from pipeline.paths import inside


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
    os.symlink(tmp_path / "secret.txt", tmp_path / "models" / "link.gguf")
    with pytest.raises(ValueError, match="outside"):
        inside(tmp_path / "models" / "link.gguf", tmp_path / "models")
