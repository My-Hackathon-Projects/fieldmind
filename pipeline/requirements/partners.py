"""Partner technologies: where each one is used in the code, and whether that code is there."""

import ast
from dataclasses import dataclass
from pathlib import Path

from pipeline.requirements.model import Check, Context, Result, Status

BUILD_TIME = "build time"
RUN_TIME = "run time"
MAKEFILE = Path("Makefile")
SCAN_TARGET = "scan:"
AIKIDO_GUIDE = "docs/architecture.md section 14.2"
MIN_PARTNERS = 4


@dataclass(frozen=True)
class CodePath:
    """A function or class that uses the partner, found by name, with a text it must contain."""

    file: Path
    symbol: str
    uses: str
    when: str


@dataclass(frozen=True)
class Partner:
    name: str
    role: str
    paths: tuple[CodePath, ...]


DISTIL = Partner("distil labs", "trains both classifiers; the app serves the trainings", (
    CodePath(Path("pipeline/data/distil_export.py"), "export_task", "jsonl", BUILD_TIME),
    CodePath(Path("pipeline/inference/merge_lora.py"), "merge", "model-adapter", BUILD_TIME),
    CodePath(Path("server/settings.py"), "load_settings", "fm-activity-q8_0.gguf", RUN_TIME),
))
GRADIUM = Partner("Gradium", "Phonon text to speech on the laptop; optional Gradium cloud voice", (
    CodePath(Path("server/voice/local.py"), "PhononTTS", "ptts.TTS", RUN_TIME),
    CodePath(Path("server/voice/gradium.py"), "GradiumClient", "API_URL", RUN_TIME),
))
CLICKHOUSE = Partner("ClickHouse (chDB)", "in-process store of every entry and the dashboard", (
    CodePath(Path("server/store.py"), "Store", "Session", RUN_TIME),
    CodePath(Path("pipeline/data/load_chdb.py"), "load", "Session", BUILD_TIME),
))
TAVILY = Partner("Tavily", "searches public definitions for the drilling glossary", (
    CodePath(Path("pipeline/data/glossary.py"), "main", "TavilyClient", BUILD_TIME),
))
PARTNERS = (DISTIL, GRADIUM, CLICKHOUSE, TAVILY)


def symbol_source(path: Path, symbol: str) -> str | None:
    """The source of a top-level function or class, or None when the file does not define it."""
    if not path.is_file():
        return None
    source = path.read_text()
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef | ast.ClassDef) and node.name == symbol:
            return ast.get_source_segment(source, node)
    return None


def check_partner(partner: Partner, ctx: Context) -> Result:
    found, absent = [], []
    for path in partner.paths:
        source = symbol_source(ctx.root / path.file, path.symbol)
        where = f"{path.file}:{path.symbol}"
        if source is not None and path.uses in source:
            found.append(f"{where} ({path.when})")
        else:
            absent.append(f"{where} using {path.uses}")
    evidence = tuple(f"{p.file}:{p.symbol}" for p in partner.paths)
    if absent:
        return Result(Status.FAIL, f"code path missing: {', '.join(absent)}", evidence)
    return Result(Status.PASS, f"{partner.role}: {', '.join(found)}", evidence)


def partner_check(partner: Partner) -> Check:
    def check(ctx: Context) -> Result:
        return check_partner(partner, ctx)

    return check


def aikido(ctx: Context) -> Result:
    evidence = (f"{MAKEFILE} target scan (pip-audit, bandit, gitleaks)", AIKIDO_GUIDE,
                "Aikido dashboard security report (screenshot)")
    if not any(line.startswith(SCAN_TARGET)
               for line in (ctx.root / MAKEFILE).read_text().splitlines()):
        return Result(Status.FAIL, f"{MAKEFILE} has no scan target", evidence)
    return Result(Status.MANUAL, "build time: Aikido scans the repository from its dashboard; "
                                 "make scan runs the local checks before each push; the "
                                 "dashboard report is checked by hand", evidence)


def at_least_four(ctx: Context) -> Result:
    passing = [p.name for p in PARTNERS if check_partner(p, ctx).status is Status.PASS]
    evidence = tuple(str(p.paths[0].file) for p in PARTNERS)
    how = (f"{len(passing)} partner technologies with their code present: {', '.join(passing)}; "
           "Aikido is used at build time as well")
    return Result(Status.PASS if len(passing) >= MIN_PARTNERS else Status.FAIL, how, evidence)
