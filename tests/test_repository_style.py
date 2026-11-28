import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Third-party files are kept byte for byte as their authors published them.
VENDORED = ("web/vendor/",)
BINARY_SUFFIXES = (".png", ".gguf", ".wasm")
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]")
DASHES = re.compile("[\u2013\u2014]")


def tracked_text_files() -> list[Path]:
    """Tracked files plus new ones not yet added, so a check sees what the next commit holds."""
    names = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, text=True, cwd=ROOT, check=True).stdout.split()
    return [ROOT / name for name in names
            if not name.startswith(VENDORED) and not name.endswith(BINARY_SUFFIXES)]


def offending_lines(pattern: re.Pattern[str]) -> list[str]:
    found = []
    for path in tracked_text_files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if pattern.search(line):
                found.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()[:80]}")
    return found


def test_no_emojis_in_tracked_files() -> None:
    found = offending_lines(EMOJI)
    assert not found, "Write the word instead of the emoji:\n" + "\n".join(found)


def test_no_em_or_en_dashes_in_tracked_files() -> None:
    found = offending_lines(DASHES)
    assert not found, "Use a comma, a period, parentheses or 'to' for ranges:\n" + "\n".join(found)
