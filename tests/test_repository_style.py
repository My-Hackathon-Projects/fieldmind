import re
import shutil
import subprocess
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
# Third-party files are kept byte for byte as their authors published them.
VENDORED = ("web/vendor/",)
BINARY_SUFFIXES = (".png", ".gguf", ".wasm")
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]")
DASHES = re.compile("[\u2013\u2014]")
GIT = shutil.which("git")


def tracked_text_files() -> list[Path]:
    """Tracked files plus new ones not yet added, so a check sees what the next commit holds."""
    if GIT is None:
        pytest.fail("git is not on PATH; the style checks list files with git ls-files")
    names = subprocess.run([GIT, "ls-files", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, text=True, cwd=ROOT, check=True).stdout.split()
    return [ROOT / name for name in names
            if not name.startswith(VENDORED) and not name.endswith(BINARY_SUFFIXES)]


def offending_lines(pattern: re.Pattern[str], paths: list[Path], root: Path = ROOT) -> list[str]:
    found = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            warnings.warn(f"{path.relative_to(root)} skipped: not UTF-8 text", stacklevel=2)
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if pattern.search(line):
                found.append(f"{path.relative_to(root)}:{number}: {line.strip()[:80]}")
    return found


def test_no_emojis_in_tracked_files() -> None:
    found = offending_lines(EMOJI, tracked_text_files())
    assert not found, "Write the word instead of the emoji:\n" + "\n".join(found)


def test_no_em_or_en_dashes_in_tracked_files() -> None:
    found = offending_lines(DASHES, tracked_text_files())
    assert not found, "Use a comma, a period, parentheses or 'to' for ranges:\n" + "\n".join(found)


def test_a_file_that_is_not_utf8_text_is_skipped_and_text_is_still_checked(
        tmp_path: Path) -> None:
    binary = tmp_path / "lib.so"
    binary.write_bytes(b"\xff\xfe\x00binary")
    text = tmp_path / "notes.md"
    text.write_text("pages 1\u20132\n", encoding="utf-8")
    with pytest.warns(UserWarning, match="lib.so skipped: not UTF-8 text"):
        found = offending_lines(DASHES, [binary, text], tmp_path)
    assert found == ["notes.md:1: pages 1\u20132"]
