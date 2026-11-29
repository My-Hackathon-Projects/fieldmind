import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pipeline.config import ROOT
from pipeline.requirements import rules
from pipeline.requirements.model import CommandResult, Context, Runner, Status, run_command

MakeContext = Callable[..., Context]
URL = "https://github.com/example/fieldmind"
SETUP = "# App\n\n## Run it yourself\n\n```bash\nmake install\nmake serve\n```\n"


def answering(stdout: str, returncode: int = 0, stderr: str = "") -> Runner:
    def run(command: object) -> CommandResult:
        return CommandResult(returncode, stdout, stderr)

    return run


@pytest.mark.parametrize(("visibility", "status"), [("PUBLIC", Status.PASS),
                                                    ("PRIVATE", Status.FAIL)])
def test_repository_must_be_public(tmp_path: Path, make_ctx: MakeContext, visibility: str,
                                   status: Status) -> None:
    view = json.dumps({"visibility": visibility, "url": URL})

    result = rules.public_repository(make_ctx(tmp_path, run=answering(view)))

    assert result.status is status
    assert visibility in result.how
    assert URL in result.evidence


def test_repository_check_fails_when_gh_cannot_answer(tmp_path: Path,
                                                     make_ctx: MakeContext) -> None:
    run = answering("", returncode=1, stderr="gh: not logged in")

    result = rules.public_repository(make_ctx(tmp_path, run=run))

    assert result.status is Status.FAIL
    assert "not logged in" in result.how


def test_readme_needs_a_setup_section_with_make_install(tmp_path: Path,
                                                       make_ctx: MakeContext) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(SETUP)
    assert rules.readme_setup(make_ctx(tmp_path)).status is Status.PASS

    readme.write_text("# App\n\n## Run it yourself\n\nAsk the team.\n")
    assert rules.readme_setup(make_ctx(tmp_path)).status is Status.FAIL


def test_dependency_names_drop_extras_comments_and_constraints() -> None:
    text = "-c requirements.txt\nfastapi\nuvicorn[standard]  # server\n\n# note\n"

    assert rules.dependency_names(text) == ["fastapi", "uvicorn"]


def _docs_root(root: Path, readme: str) -> None:
    (root / "requirements.in").write_text("fastapi\npython-dotenv\n")
    (root / "requirements-build.in").write_text("-c requirements.txt\ndatasets\n")
    (root / "docs").mkdir()
    (root / "README.md").write_text(readme)


TOOLS = ("llama.cpp, mkcert, Homebrew, the distil CLI, Tavily, Gradium, Aikido, Hugging Face. ")


def test_every_tool_must_be_named(tmp_path: Path, make_ctx: MakeContext) -> None:
    _docs_root(tmp_path, TOOLS + "FastAPI, dotenv and Hugging Face datasets.")

    result = rules.every_tool_documented(make_ctx(tmp_path))

    assert result.status is Status.PASS, result.how


def test_missing_tools_are_listed(tmp_path: Path, make_ctx: MakeContext) -> None:
    _docs_root(tmp_path, "FastAPI. We use many datasets.")
    (tmp_path / rules.GENERATED_DOC).write_text(TOOLS + "python-dotenv `datasets`")

    result = rules.every_tool_documented(make_ctx(tmp_path))

    assert result.status is Status.FAIL
    assert "datasets" in result.how
    assert "python-dotenv" in result.how
    assert "mkcert" in result.how
    assert "fastapi" not in result.how


def test_the_video_is_manual(tmp_path: Path, make_ctx: MakeContext) -> None:
    assert rules.video(make_ctx(tmp_path)).status is Status.MANUAL


def test_the_aikido_report_is_a_screenshot_shown_in_the_readme(tmp_path: Path,
                                                              make_ctx: MakeContext) -> None:
    (tmp_path / "README.md").write_text("# App\n\n![Aikido report](figures/aikido.png)\n")
    assert rules.aikido_report(make_ctx(tmp_path)).status is Status.FAIL

    (tmp_path / "figures").mkdir()
    (tmp_path / "figures" / "aikido.png").write_bytes(b"png")
    result = rules.aikido_report(make_ctx(tmp_path))
    assert result.status is Status.PASS
    assert "figures/aikido.png" in result.evidence


ATTRIBUTION = ("Volve data (c) Equinor and the Volve licence partners, under the Equinor Open\n"
               "Data Licence.")


@pytest.mark.parametrize(("readme", "notice", "status"), [
    (ATTRIBUTION, ATTRIBUTION, Status.PASS),
    (ATTRIBUTION.replace("(c)", "\u00a9"), ATTRIBUTION, Status.PASS),
    ("Volve data from Equinor.", ATTRIBUTION, Status.FAIL),
    (ATTRIBUTION, ATTRIBUTION.replace("Equinor Open\nData Licence", "CC BY 4.0"), Status.FAIL),
    (ATTRIBUTION, None, Status.FAIL),
])
def test_volve_data_is_attributed_in_readme_and_notice(
        tmp_path: Path, make_ctx: MakeContext, readme: str, notice: str | None,
        status: Status) -> None:
    (tmp_path / "README.md").write_text(readme)
    if notice is not None:
        (tmp_path / "NOTICE").write_text(notice)

    result = rules.volve_attributed(make_ctx(tmp_path))

    assert result.status is status, result.how
    assert result.evidence == ("README.md", "NOTICE")


@pytest.mark.parametrize(("authors", "status"), [(2, Status.PASS), (6, Status.FAIL),
                                                 (0, Status.FAIL)])
def test_team_size(tmp_path: Path, make_ctx: MakeContext, authors: int, status: Status) -> None:
    people = "".join(f"- Person {n}\n" for n in range(authors))
    (tmp_path / "README.md").write_text(
        f"# App\n\n{rules.AUTHORS_HEADING}\n\n{people}\n## Next\n\n- not one\n")

    assert rules.team_size(make_ctx(tmp_path)).status is status


@pytest.mark.parametrize(("first_commits", "status"), [
    ("2026-11-28T12:10:14+01:00\n", Status.PASS),
    ("2026-11-28T00:00:00+01:00\n", Status.PASS),
    ("2026-11-27T23:30:00Z\n", Status.PASS),
    ("2026-11-27T23:59:59+01:00\n", Status.FAIL),
    ("2026-11-29T09:00:00+01:00\n2026-11-20T09:00:00+01:00\n", Status.FAIL),
    ("", Status.FAIL),
    ("yesterday\n", Status.FAIL),
])
def test_the_first_commit_must_be_on_or_after_the_hackathon_start(
        tmp_path: Path, make_ctx: MakeContext, first_commits: str, status: Status) -> None:
    result = rules.built_at_hackathon(make_ctx(tmp_path, run=answering(first_commits)))

    assert result.status is status, result.how


def test_the_first_commit_check_fails_outside_a_repository(tmp_path: Path,
                                                          make_ctx: MakeContext) -> None:
    result = rules.built_at_hackathon(make_ctx(tmp_path, run=answering("", 128, "not a repo")))

    assert result.status is Status.FAIL
    assert "not a repo" in result.how


def test_this_repository_was_started_during_the_hackathon(make_ctx: MakeContext) -> None:
    result = rules.built_at_hackathon(make_ctx(ROOT, run=run_command))

    assert result.status is Status.PASS, result.how
