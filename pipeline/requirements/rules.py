"""Big Berlin Hack rules: public repository, README, documentation, video, team."""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pipeline.requirements.model import README, Context, Result, Status
from pipeline.requirements.partners import AIKIDO, aikido_screenshots

DOCS = Path("docs")
GENERATED_DOC = DOCS / "REQUIREMENTS.md"
REQUIREMENT_FILES = (Path("requirements.in"), Path("requirements-build.in"))
REPO_VIEW = ("gh", "repo", "view", "--json", "visibility,url")
VISIBILITY_EVIDENCE = "the repository visibility that GitHub reports"
PUBLIC = "PUBLIC"
FIRST_COMMIT = ("git", "log", "--max-parents=0", "--format=%cI")
FIRST_COMMIT_EVIDENCE = "the date of the first commit in the git history"
# Big Berlin Hack began on 28 November 2026 in Berlin, which is at UTC+1 in November.
HACKATHON_START = datetime(2026, 11, 28, tzinfo=timezone(timedelta(hours=1)))
NOTICE = Path("NOTICE")
VOLVE_COPYRIGHT = re.compile(r"Volve data (?:\(c\)|\u00a9) Equinor")
VOLVE_LICENCE = "Equinor Open Data Licence"
SETUP_HEADING = re.compile(r"^#+ .*(setup|install|run it yourself)", re.IGNORECASE | re.MULTILINE)
SETUP_BLOCK = re.compile(r"```(bash|sh)\n(?:(?!```).)*make install", re.DOTALL)
AUTHORS_HEADING = "## Team"
MAX_TEAM = 5
EXTRAS = re.compile(r"\[.*\]$")
# Package names that are also everyday words count only in code formatting or with their maker.
DOCUMENTED_AS = {
    "datasets": ("`datasets`", "hugging face datasets"),
    "accelerate": ("`accelerate`", "hugging face accelerate"),
    "python-dotenv": ("python-dotenv", "dotenv"),
    "scikit-learn": ("scikit-learn", "sklearn"),
    "tavily-python": ("tavily-python", "tavily python"),
    "huggingface_hub": ("huggingface_hub", "huggingface-hub", "hugging face hub"),
}
EXTERNAL_TOOLS = {
    "llama.cpp": ("llama.cpp",),
    "mkcert": ("mkcert",),
    "Homebrew": ("homebrew",),
    "distil CLI": ("distil cli", "distil slm"),
    "Tavily": ("tavily",),
    "Gradium": ("gradium",),
    "Aikido": ("aikido",),
    "Hugging Face": ("hugging face",),
}


def public_repository(ctx: Context) -> Result:
    done = ctx.run(REPO_VIEW)
    source = VISIBILITY_EVIDENCE
    if done.returncode != 0:
        return Result(Status.FAIL, f"could not read the repository visibility: "
                                   f"{done.stderr.strip()}", (source,))
    view = json.loads(done.stdout)
    visibility, url = view.get("visibility", "unknown"), view.get("url", "")
    if visibility != PUBLIC:
        return Result(Status.FAIL, f"the GitHub repository is {visibility}; the rules ask for a "
                                   "public repository (making it public is the team's decision)",
                      (source, url))
    return Result(Status.PASS, f"the GitHub repository is {visibility}", (source, url))


def readme_setup(ctx: Context) -> Result:
    readme = (ctx.root / README).read_text()
    heading = SETUP_HEADING.search(readme)
    if heading is None or not SETUP_BLOCK.search(readme):
        return Result(Status.FAIL, "README has no setup section with a shell block that runs "
                                   "make install", (str(README),))
    return Result(Status.PASS, f"README section \"{heading.group(0).lstrip('# ')}\" lists the "
                               "install, download and run commands", (str(README),))


def dependency_names(text: str) -> list[str]:
    lines = (line.split("#", 1)[0].strip() for line in text.splitlines())
    return [EXTRAS.sub("", line) for line in lines if line and not line.startswith("-")]


def _documents(root: Path) -> list[Path]:
    docs = sorted(p for p in (root / DOCS).glob("*.md") if p != root / GENERATED_DOC)
    return [root / README, *docs]


def every_tool_documented(ctx: Context) -> Result:
    files = _documents(ctx.root)
    text = "\n".join(path.read_text() for path in files).lower()
    names = {name: DOCUMENTED_AS.get(name, (name, name.replace("-", "_"), name.replace("_", "-")))
             for path in REQUIREMENT_FILES
             for name in dependency_names((ctx.root / path).read_text())}
    names.update(EXTERNAL_TOOLS)
    missing = sorted(name for name, forms in names.items()
                     if not any(form.lower() in text for form in forms))
    evidence = tuple(str(p.relative_to(ctx.root)) for p in files) + tuple(map(str,
                                                                              REQUIREMENT_FILES))
    if missing:
        return Result(Status.FAIL, f"{len(missing)} of {len(names)} dependencies and tools are "
                                   f"not named in README or docs: {', '.join(missing)}", evidence)
    return Result(Status.PASS, f"all {len(names)} runtime and build dependencies and external "
                               "tools are named in README or docs", evidence)


def video(_ctx: Context) -> Result:
    return Result(Status.MANUAL, "a 2-minute demo video is recorded and linked in the submission",
                  ("submission form: video link",))


def aikido_report(ctx: Context) -> Result:
    shots = aikido_screenshots(ctx.root)
    if not shots:
        return Result(Status.FAIL, f"{README} shows no screenshot of the {AIKIDO} report that is "
                                   "in the repository", (str(README),))
    return Result(Status.PASS, f"the {AIKIDO} report screenshot for the Most Secure Build "
                               f"challenge is committed and shown in {README}",
                  (str(README), *shots))


def volve_attributed(ctx: Context) -> Result:
    files = (README, NOTICE)
    problems = []
    for path in files:
        if not (ctx.root / path).is_file():
            problems.append(f"{path} is missing")
            continue
        text = " ".join((ctx.root / path).read_text().split())
        if not VOLVE_COPYRIGHT.search(text):
            problems.append(f"{path} does not say Volve data (c) Equinor")
        if VOLVE_LICENCE not in text:
            problems.append(f"{path} does not name the {VOLVE_LICENCE}")
    evidence = tuple(map(str, files))
    if problems:
        return Result(Status.FAIL, "; ".join(problems), evidence)
    return Result(Status.PASS, f"{' and '.join(evidence)} credit the Volve data to Equinor and "
                               f"the Volve licence partners under the {VOLVE_LICENCE}", evidence)


def team_size(ctx: Context) -> Result:
    readme = (ctx.root / README).read_text()
    if AUTHORS_HEADING not in readme:
        return Result(Status.FAIL, f"README has no {AUTHORS_HEADING} section", (str(README),))
    section = readme.split(AUTHORS_HEADING, 1)[1].split("\n#", 1)[0]
    authors = [line for line in section.splitlines() if line.startswith("- ")]
    status = Status.PASS if 0 < len(authors) <= MAX_TEAM else Status.FAIL
    return Result(status, f"{len(authors)} authors listed in the README (at most {MAX_TEAM})",
                  (str(README),))


def built_at_hackathon(ctx: Context) -> Result:
    done = ctx.run(FIRST_COMMIT)
    source = FIRST_COMMIT_EVIDENCE
    if done.returncode != 0:
        return Result(Status.FAIL, f"could not read the first commit: {done.stderr.strip()}",
                      (source,))
    try:
        first = min(datetime.fromisoformat(line) for line in done.stdout.split())
    except ValueError as err:
        return Result(Status.FAIL, f"could not read the first commit date from "
                                   f"{done.stdout.strip()!r}: {err}", (source,))
    start = f"{HACKATHON_START:%d %B %Y}"
    if first < HACKATHON_START:
        return Result(Status.FAIL, f"first commit {first.isoformat()} is before the hackathon "
                                   f"started on {start}", (source,))
    return Result(Status.PASS, f"first commit {first.isoformat()}, on or after the hackathon "
                               f"start on {start}", (source,))
