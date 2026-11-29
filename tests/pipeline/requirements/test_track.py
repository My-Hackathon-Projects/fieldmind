import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pipeline.requirements import track
from pipeline.requirements.model import Context, Result, Status

MakeContext = Callable[..., Context]

CHAT = '''
def chat_body(system, user, temperature, max_tokens):
    return {"messages": [], "chat_template_kwargs": {"enable_thinking": False}}

def request_body(system, user, labels):
    return {**chat_body(system, user, 0.0, 1), "grammar": ""}

def scored_request_body(system, user, labels):
    return {**request_body(system, user, labels), "logprobs": True}
'''
SERVER = '''
from pipeline.inference.chat import chat_body, request_body

async def answer(self):
    body = chat_body("s", "u", 0.0, 1)
    return await self._post(body)
'''
ONDEVICE = "const body = { chat_template_kwargs: { enable_thinking: false } };\n"
CONFIG = "base:\n  teacher_model_name: zai.glm-5.3-low-thinking\n"
ROW = {"messages": [{"role": "user", "content": "entry"}, {"role": "assistant", "content": "ok"}]}
CLIENT = 'extra_body={"chat_template_kwargs": {"enable_thinking": False}}\n'


@pytest.fixture
def code_root(tmp_path: Path) -> Path:
    files = {track.CHAT: CHAT, track.SERVER_LLM: SERVER, track.ONDEVICE: ONDEVICE,
             Path("distil/activity/config.yaml"): CONFIG,
             Path("distil/problem/config.yaml"): CONFIG,
             Path("models/activity/model_client.py"): CLIENT,
             Path("models/problem/model_client.py"): CLIENT,
             Path("distil/activity/train.jsonl"): json.dumps(ROW) + "\n",
             Path("distil/problem/train.jsonl"): json.dumps(ROW) + "\n"}
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    return tmp_path


def test_thinking_passes_when_every_path_turns_it_off(code_root: Path,
                                                     make_ctx: MakeContext) -> None:
    result = track.thinking_consistent(make_ctx(code_root))

    assert result.status is Status.PASS, result.how
    assert "not checked" not in result.how


@pytest.mark.parametrize(("path", "text", "reason"), [
    (track.CHAT, CHAT.replace("False", "True"), "chat_body"),
    (track.CHAT, CHAT.replace("**chat_body(system, user, 0.0, 1)", "**{}"), "chat_body"),
    (track.SERVER_LLM, SERVER + 'BODY = {"messages": []}\n', "server/llm.py"),
    (track.ONDEVICE, "const body = {};\n", "ondevice.js"),
    (track.ONDEVICE, ONDEVICE + "x = { enable_thinking: true };\n", "ondevice.js"),
    (Path("distil/problem/config.yaml"), CONFIG + "tuning:\n  enable_thinking: true\n",
     "sets a thinking key"),
    (Path("models/problem/model_client.py"), "extra_body={}\n", "distil's own client"),
    (Path("distil/activity/train.jsonl"),
     json.dumps({"messages": [{"role": "assistant", "content": "<think>x</think>ok"}]}) + "\n",
     "<think>"),
])
def test_thinking_fails_on_any_path_that_thinks(code_root: Path, make_ctx: MakeContext,
                                               path: Path, text: str, reason: str) -> None:
    (code_root / path).write_text(text)

    result = track.thinking_consistent(make_ctx(code_root))

    assert result.status is Status.FAIL
    assert reason in result.how


def test_thinking_names_local_files_it_could_not_read(code_root: Path,
                                                     make_ctx: MakeContext) -> None:
    (code_root / "distil/problem/train.jsonl").unlink()

    result = track.thinking_consistent(make_ctx(code_root))

    assert result.status is Status.PASS
    assert "not checked: distil/problem/train.jsonl" in result.how


def test_hardware_needs_chip_ram_and_phone(tmp_path: Path, make_ctx: MakeContext) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("Tested on an Apple M5 Pro laptop with 24 GB\nRAM and an iPhone 17.")
    assert track.hardware_stated(make_ctx(tmp_path)).status is Status.PASS

    readme.write_text("Tested on an Apple M5 Pro laptop.")
    result = track.hardware_stated(make_ctx(tmp_path))
    assert result.status is Status.FAIL
    assert "24 GB RAM" in result.how
    assert "iPhone 17" in result.how


METRIC_CHECKS = (track.compared_on_same_data, track.lift_reported, track.quantisation_measured,
                 track.parity_measured, track.teacher_errors_measured,
                 track.student_against_teacher)


@pytest.mark.parametrize("check", METRIC_CHECKS)
def test_metric_rows_fail_without_metrics(tmp_path: Path, make_ctx: MakeContext,
                                          check: Callable[[Context], Result]) -> None:
    result = check(make_ctx(tmp_path))

    assert result.status is Status.FAIL
    assert "metrics.json not found; run make evaluate" in result.how


def test_comparison_lists_teacher_base_and_student(tmp_path: Path, metrics_file: Path,
                                                  make_ctx: MakeContext) -> None:
    result = track.compared_on_same_data(make_ctx(tmp_path, metrics=metrics_file))

    assert result.status is Status.PASS
    assert result.how.startswith(
        "base and student scored on the same 2,638 held-out test-well entries that informed no "
        "choice (sha256 000000000000): activity accuracy base 0.330, student 0.610; problem MCC "
        "base 0.010, student 0.400; ")
    assert ("activity accuracy on 400 rows (sha256 000000000000): teacher 0.500, base 0.300, "
            "student 0.600") in result.how


def _edit_lift(metrics_file: Path, task: str, **values: object) -> None:
    data = json.loads(metrics_file.read_text())
    for key, value in values.items():
        if value is None:
            del data["lift"][task][key]
        else:
            data["lift"][task][key] = value
    metrics_file.write_text(json.dumps(data))


@pytest.mark.parametrize(("values", "reason"), [
    ({"rows": None}, "no lift.problem.rows; run make evaluate"),
    ({"rows_sha256": None}, "no lift.problem.rows_sha256"),
    ({"rows": {"teacher": 400, "base": 399, "student": 400}}, "different rows"),
    ({"rows_sha256": {"teacher": "a" * 64, "base": "b" * 64, "student": "a" * 64}},
     "different rows"),
    ({"rows": {"teacher": 400, "student": 400}}, "rows for base"),
    ({"rows": 0}, "positive whole number"),
    ({"rows_sha256": "not a digest"}, "sha256 hex digest"),
])
def test_comparison_fails_unless_every_contestant_used_the_same_rows(
        tmp_path: Path, metrics_file: Path, make_ctx: MakeContext,
        values: dict[str, object], reason: str) -> None:
    _edit_lift(metrics_file, "problem", **values)

    result = track.compared_on_same_data(make_ctx(tmp_path, metrics=metrics_file))

    assert result.status is Status.FAIL
    assert reason in result.how


def test_comparison_accepts_the_same_rows_given_per_contestant(
        tmp_path: Path, metrics_file: Path, make_ctx: MakeContext) -> None:
    _edit_lift(metrics_file, "problem", rows={"teacher": 400, "base": 400, "student": 400})

    result = track.compared_on_same_data(make_ctx(tmp_path, metrics=metrics_file))

    assert result.status is Status.PASS


def test_lift_shows_the_gain_and_its_interval(tmp_path: Path, metrics_file: Path,
                                             make_ctx: MakeContext) -> None:
    result = track.lift_reported(make_ctx(tmp_path, metrics=metrics_file))

    assert result.status is Status.PASS
    assert result.how.startswith(
        "lift over the base model on the 2,638 held-out test-well entries that informed no "
        "choice: activity accuracy 0.330 to 0.610 (+0.280) [95% interval 0.250 to 0.300]; "
        "problem MCC 0.010 to 0.400 (+0.390) [95% interval 0.320 to 0.450]; ")
    assert ("on the 400 test-well rows the platform scored and the choices followed, so "
            "optimistic: activity accuracy 0.300 to 0.600 (+0.300) [95% interval 0.250 to "
            "0.350]") in result.how
    assert result.how.endswith("problem accuracy 0.200 to 0.800 (+0.600)")


@pytest.mark.parametrize("check", [track.compared_on_same_data, track.lift_reported])
def test_lift_needs_the_clean_holdout(tmp_path: Path, metrics_file: Path, make_ctx: MakeContext,
                                      check: Callable[[Context], Result]) -> None:
    data = json.loads(metrics_file.read_text())
    data["clean_holdout"]["problem"]["methods"]["base"]["n"] = 2637
    metrics_file.write_text(json.dumps(data))

    result = check(make_ctx(tmp_path, metrics=metrics_file))

    assert result.status is Status.FAIL
    assert "clean_holdout.problem: base was scored on 2637 of 2638 rows" in result.how


def test_lift_fails_when_the_student_is_not_better_on_the_clean_holdout(
        tmp_path: Path, metrics_file: Path, make_ctx: MakeContext) -> None:
    data = json.loads(metrics_file.read_text())
    data["clean_holdout"]["activity"]["lift"]["student"] = 0.3
    metrics_file.write_text(json.dumps(data))

    assert track.lift_reported(make_ctx(tmp_path, metrics=metrics_file)).status is Status.FAIL


def test_lift_fails_when_the_student_is_not_better(tmp_path: Path, metrics_file: Path,
                                                  make_ctx: MakeContext) -> None:
    data = json.loads(metrics_file.read_text())
    data["lift"]["activity"]["student"] = 0.2
    metrics_file.write_text(json.dumps(data))

    assert track.lift_reported(make_ctx(tmp_path, metrics=metrics_file)).status is Status.FAIL


def test_lift_fails_on_a_missing_value(tmp_path: Path, metrics_file: Path,
                                       make_ctx: MakeContext) -> None:
    data = json.loads(metrics_file.read_text())
    del data["lift"]["problem"]["teacher"]
    metrics_file.write_text(json.dumps(data))

    result = track.lift_reported(make_ctx(tmp_path, metrics=metrics_file))

    assert result.status is Status.FAIL
    assert "lift.problem.teacher" in result.how


def test_quantisation_parity_and_teacher_errors(tmp_path: Path, metrics_file: Path,
                                               make_ctx: MakeContext) -> None:
    ctx = make_ctx(tmp_path, metrics=metrics_file)

    assert "activity f16 0.610, Q8_0 0.600 (-0.010)" in track.quantisation_measured(ctx).how
    assert ("activity 360 of 400 (90.0%); problem 395 of 400 (98.8%)"
            in track.parity_measured(ctx).how)
    errors = track.teacher_errors_measured(ctx)
    assert errors.status is Status.PASS
    assert ("activity: of 141 rows the teacher gets wrong, the student repeats the teacher's "
            "label on 54 (38.3%) and matches the crew on 60 (42.6%)") in errors.how


def test_student_against_teacher_needs_the_demo_script(tmp_path: Path, metrics_file: Path,
                                                      make_ctx: MakeContext) -> None:
    demo = tmp_path / track.DEMO
    demo.parent.mkdir()
    demo.write_text("Show the student's score next to the teacher's.")
    ctx = make_ctx(tmp_path, metrics=metrics_file)
    failed = track.student_against_teacher(ctx)
    assert failed.status is Status.FAIL
    assert track.STAGE_TABLE_HEADER in failed.how

    demo.write_text(f"## On stage\n\n{track.STAGE_TABLE_HEADER}\n| --- | --- | --- |\n"
                    "| Activity accuracy | 0.50 | 0.60 |\n")
    assert track.student_against_teacher(ctx).status is Status.PASS


def _ledger(rows: str) -> str:
    return ("## Ledger\n\n| Iteration | Hypothesis | Change | SLM |\n|---|---|---|---|\n" + rows)


def test_one_change_per_iteration(tmp_path: Path, make_ctx: MakeContext) -> None:
    for task in ("activity", "problem"):
        log = tmp_path / "distil" / "runs" / task / "log.md"
        log.parent.mkdir(parents=True)
        log.write_text(_ledger("| 1 | caps hurt | remove the cap | slm-1 |\n"))
    assert track.one_change_per_iteration(make_ctx(tmp_path)).status is Status.PASS

    log.write_text(_ledger("| 2 | | remove the cap | slm-2 |\n"))
    failed = track.one_change_per_iteration(make_ctx(tmp_path))
    assert failed.status is Status.FAIL
    assert "slm-2" in failed.how

    log.unlink()
    assert track.one_change_per_iteration(make_ctx(tmp_path)).status is Status.SKIP
