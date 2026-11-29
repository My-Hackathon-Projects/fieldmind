import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pipeline.requirements import rules
from pipeline.requirements.model import CommandResult, Context, Runner, Status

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
    (tmp_path / "docs" / "requirements.md").write_text(TOOLS + "python-dotenv `datasets`")

    result = rules.every_tool_documented(make_ctx(tmp_path))

    assert result.status is Status.FAIL
    assert "datasets" in result.how
    assert "python-dotenv" in result.how
    assert "mkcert" in result.how
    assert "fastapi" not in result.how


def test_video_and_aikido_report_are_manual(tmp_path: Path, make_ctx: MakeContext) -> None:
    assert rules.video(make_ctx(tmp_path)).status is Status.MANUAL
    assert rules.aikido_report(make_ctx(tmp_path)).status is Status.MANUAL


@pytest.mark.parametrize(("authors", "status"), [(2, Status.PASS), (6, Status.FAIL),
                                                 (0, Status.FAIL)])
def test_team_size(tmp_path: Path, make_ctx: MakeContext, authors: int, status: Status) -> None:
    people = "".join(f"- Person {n}\n" for n in range(authors))
    (tmp_path / "README.md").write_text(f"# App\n\n## Authors\n\n{people}\n## Next\n\n- not one\n")

    assert rules.team_size(make_ctx(tmp_path)).status is status


def test_first_commit_is_shown_for_a_person_to_judge(tmp_path: Path,
                                                    make_ctx: MakeContext) -> None:
    run = answering("2026-11-28T10:02:00+01:00\n")

    result = rules.built_at_hackathon(make_ctx(tmp_path, run=run))

    assert result.status is Status.MANUAL
    assert "2026-11-28T10:02:00+01:00" in result.how
    assert rules.built_at_hackathon(
        make_ctx(tmp_path, run=answering("", 128, "not a repo"))).status is Status.FAIL
