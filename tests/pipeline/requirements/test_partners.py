from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from pipeline.config import ROOT
from pipeline.requirements import partners
from pipeline.requirements.model import Context, Status

MakeContext = Callable[..., Context]
TOOL = partners.Partner("Tool", "does a thing", (
    partners.CodePath(Path("app/tool.py"), "Client", "tool.connect", partners.RUN_TIME),
))


def write(root: Path, path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text)


def test_partner_passes_when_its_code_path_is_there(tmp_path: Path,
                                                   make_ctx: MakeContext) -> None:
    write(tmp_path, "app/tool.py", "class Client:\n    def go(self):\n        tool.connect()\n")

    result = partners.check_partner(TOOL, make_ctx(tmp_path))

    assert result.status is Status.PASS
    assert "app/tool.py:Client (run time)" in result.how


@pytest.mark.parametrize("source", [
    "class Other:\n    x = 'tool.connect'\n",
    "class Client:\n    pass\n",
    "def helper():\n    class Client:\n        y = 'tool.connect'\n",
])
def test_partner_fails_without_the_symbol_or_its_use(tmp_path: Path, make_ctx: MakeContext,
                                                    source: str) -> None:
    write(tmp_path, "app/tool.py", source)

    result = partners.check_partner(TOOL, make_ctx(tmp_path))

    assert result.status is Status.FAIL
    assert "app/tool.py:Client using tool.connect" in result.how


def test_partner_fails_when_the_file_is_gone(tmp_path: Path, make_ctx: MakeContext) -> None:
    assert partners.check_partner(TOOL, make_ctx(tmp_path)).status is Status.FAIL


@pytest.mark.parametrize("partner", partners.PARTNERS, ids=lambda p: p.name)
def test_every_partner_code_path_exists_in_this_repository(partner: partners.Partner,
                                                           make_ctx: MakeContext) -> None:
    result = partners.check_partner(partner, make_ctx(ROOT))

    assert result.status is Status.PASS, result.how


AIKIDO_README = ("# App\n\n| Partner | What it does |\n| --- | --- |\n"
                 "| Aikido | Scans the code |\n\n![Aikido repository page](shots/aikido.png)\n")


def aikido_root(root: Path, *, makefile: str = "lint:\n\truff\nscan:\n\tbandit\n",
                readme: str = AIKIDO_README, screenshot: bool = True) -> Path:
    write(root, "Makefile", makefile)
    write(root, "README.md", readme)
    if screenshot:
        write(root, "shots/aikido.png", "png")
    return root


def test_aikido_passes_with_make_scan_its_partner_row_and_its_screenshot(
        tmp_path: Path, make_ctx: MakeContext) -> None:
    result = partners.aikido(make_ctx(aikido_root(tmp_path)))

    assert result.status is Status.PASS, result.how
    assert "shots/aikido.png" in result.evidence


@pytest.mark.parametrize("broken", [
    {"makefile": "lint:\n\truff\n"},
    {"readme": AIKIDO_README.replace("| Aikido | Scans the code |\n", "")},
    {"screenshot": False},
])
def test_aikido_fails_without_any_of_its_evidence(tmp_path: Path, make_ctx: MakeContext,
                                                  broken: dict[str, Any]) -> None:
    result = partners.aikido(make_ctx(aikido_root(tmp_path, **broken)))

    assert result.status is Status.FAIL


def test_aikido_fails_in_an_empty_folder(tmp_path: Path, make_ctx: MakeContext) -> None:
    assert partners.aikido(make_ctx(tmp_path)).status is Status.FAIL


def test_at_least_four_counts_partners_with_evidence(make_ctx: MakeContext,
                                                     tmp_path: Path) -> None:
    passing = partners.at_least_four(make_ctx(ROOT))
    assert passing.status is Status.PASS
    assert passing.how.startswith("5 partner technologies")
    assert "Aikido" in passing.how

    assert partners.at_least_four(make_ctx(tmp_path)).status is Status.FAIL
