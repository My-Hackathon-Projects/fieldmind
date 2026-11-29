"""Going Offline track requirements: lift, comparison, hardware, thinking, quantisation."""

import ast
import json
import re
from pathlib import Path
from typing import Any

from pipeline.config import TASKS
from pipeline.requirements import metrics
from pipeline.requirements.markdown import table_rows
from pipeline.requirements.model import (
    EVALUATE_HINT,
    README,
    Context,
    Result,
    Status,
    shown,
    skip_missing,
)
from pipeline.requirements.provenance import run_log

CHIP = "M5 Pro"
RAM = re.compile(r"\b24\s?GB RAM\b")
PHONE = "iPhone 17"
CHAT = Path("pipeline") / "inference" / "chat.py"
SERVER_LLM = Path("server") / "llm.py"
ONDEVICE = Path("web") / "js" / "ondevice.js"
CHAT_MODULE = "pipeline.inference.chat"
BODY_BUILDERS = {"chat_body", "request_body", "scored_request_body"}
ONDEVICE_THINKING_OFF = re.compile(r"chat_template_kwargs:\s*\{\s*enable_thinking:\s*false\s*\}")
THINKING_ON = re.compile(r"enable_thinking[\"']?\s*:\s*(true|True)")
# A YAML key (not a value such as the teacher's name) that would switch thinking on in training.
THINKING_KEY = re.compile(r"^\s*-?\s*[\w.]*(think|reason)[\w.]*\s*:", re.MULTILINE | re.IGNORECASE)
THINK_TAG = "<think>"
CLIENT_THINKING_OFF = '"enable_thinking": False'
DEMO = Path("docs") / "DATASET_AND_MODELS.md"
# The header row of the table the demo shows: the student's score next to the teacher's.
STAGE_TABLE_HEADER = "| | Teacher GLM-5.3 | FieldMind |"
SHORT_DIGEST = 12
ITERATIONS_DOC = f"{DEMO}, Training iterations"
LEDGER_COLUMNS = ("Hypothesis", "Change", "SLM")
QUANT_FIELDS = ("f16", "q8_0")
TEACHER_COUNTS = ("teacher_wrong_rows", "repeats_teacher", "matches_crew")


def _metrics_fail(ctx: Context, err: metrics.MetricsError) -> Result:
    return Result(Status.FAIL, f"{err}; {EVALUATE_HINT}", (shown(ctx, ctx.metrics),))


def _lifts(data: dict[str, Any]) -> dict[str, metrics.Lift]:
    return {task: metrics.lift(data, task) for task in TASKS}


def _clean_lifts(data: dict[str, Any]) -> dict[str, metrics.CleanLift]:
    return {task: metrics.clean_lift(data, task) for task in TASKS}


def _clean_entries(data: dict[str, Any]) -> str:
    return (f"{metrics.clean_rows(data).rows:,} held-out test-well entries that informed no "
            "choice")


def _scored_rows(data: dict[str, Any]) -> str:
    """The rows the platform scored, which the choices followed; MetricsError when missing."""
    counts = sorted({metrics.scored_rows(data, task).rows for task in TASKS})
    return (f"{' and '.join(map(str, counts))} test-well rows the platform scored and the "
            "choices followed, so optimistic")


def _gain(base: float, student: float, ci: object) -> str:
    interval = (f" [95% interval {ci[0]:.3f} to {ci[1]:.3f}]"
                if isinstance(ci, list | tuple) and len(ci) == metrics.INTERVAL_ENDS else "")
    return f"{base:.3f} to {student:.3f} ({student - base:+.3f}){interval}"


def compared_on_same_data(ctx: Context) -> Result:
    try:
        data = metrics.load(ctx.metrics)
        lifts = _lifts(data)
        clean = _clean_lifts(data)
        clean_rows = metrics.clean_rows(data)
        rows = {task: metrics.scored_rows(data, task) for task in TASKS}
        optimistic = _scored_rows(data)
    except metrics.MetricsError as err:
        return _metrics_fail(ctx, err)
    headline = "; ".join(f"{task} {lift.metric_name} base {lift.base:.3f}, student "
                         f"{lift.student:.3f}" for task, lift in clean.items())
    summary = "; ".join(
        f"{task} {lift.metric_name} on {rows[task].rows} rows (sha256 "
        f"{rows[task].sha256[:SHORT_DIGEST]}): teacher {lift.teacher:.3f}, base {lift.base:.3f}, "
        f"student {lift.student:.3f}" for task, lift in lifts.items())
    return Result(Status.PASS, f"base and student scored on the same {_clean_entries(data)} "
                               f"(sha256 {clean_rows.sha256[:SHORT_DIGEST]}): {headline}; "
                               f"teacher, base and student together on the {optimistic}: "
                               f"{summary}", (shown(ctx, ctx.metrics), "make evaluate"))


def lift_reported(ctx: Context) -> Result:
    try:
        data = metrics.load(ctx.metrics)
        lifts = _lifts(data)
        clean = _clean_lifts(data)
        optimistic = _scored_rows(data)
    except metrics.MetricsError as err:
        return _metrics_fail(ctx, err)
    headline = "; ".join(f"{task} {lift.metric_name} {_gain(lift.base, lift.student, lift.ci)}"
                         for task, lift in clean.items())
    secondary = "; ".join(
        f"{task} {lift.metric_name} "
        f"{_gain(lift.base, lift.student, data['lift'][task].get('ci'))}"
        for task, lift in lifts.items())
    how = (f"lift over the base model on the {_clean_entries(data)}: {headline}; on the "
           f"{optimistic}: {secondary}")
    evidence = (shown(ctx, ctx.metrics), str(README))
    gains = [(lift.base, lift.student) for lift in lifts.values()]
    gains += [(lift.base, lift.student) for lift in clean.values()]
    if any(student <= base for base, student in gains):
        return Result(Status.FAIL, "student does not beat the base model: " + how, evidence)
    return Result(Status.PASS, how, evidence)


def hardware_stated(ctx: Context) -> Result:
    readme = " ".join((ctx.root / README).read_text().split())
    found = {"chip " + CHIP: CHIP in readme, "24 GB RAM": bool(RAM.search(readme)),
             "phone " + PHONE: PHONE in readme}
    missing = [name for name, ok in found.items() if not ok]
    if missing:
        return Result(Status.FAIL, f"README does not state the {', '.join(missing)}",
                      (str(README),))
    return Result(Status.PASS, f"README states the laptop, Apple {CHIP} with 24 GB RAM, and "
                               f"the phone, {PHONE}", (str(README),))


def _thinking_off_in_chat(source: str) -> bool:
    """chat_body sends enable_thinking false, and the label bodies are built on it."""
    tree = ast.parse(source)
    functions = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    if not functions.keys() >= BODY_BUILDERS:
        return False

    def calls(name: str) -> set[str]:
        return {node.func.id for node in ast.walk(functions[name])
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}

    def thinking_off(node: ast.AST) -> bool:
        return (isinstance(node, ast.Dict) and any(
            isinstance(key, ast.Constant) and key.value == "enable_thinking"
            and isinstance(value, ast.Constant) and value.value is False
            for key, value in zip(node.keys, node.values, strict=True)))

    sends_off = any(
        isinstance(node, ast.Dict) and any(
            isinstance(key, ast.Constant) and key.value == "chat_template_kwargs"
            and thinking_off(value) for key, value in zip(node.keys, node.values, strict=True))
        for node in ast.walk(functions["chat_body"]))
    return (sends_off and "chat_body" in calls("request_body")
            and "request_body" in calls("scored_request_body"))


def _server_uses_builders(source: str) -> bool:
    """Every request body comes from the chat builders: none is written out in the server."""
    tree = ast.parse(source)
    imported = {alias.name for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom) and node.module == CHAT_MODULE
                for alias in node.names}
    literal_messages = any(isinstance(node, ast.Dict) and any(
        isinstance(key, ast.Constant) and key.value == "messages" for key in node.keys)
        for node in ast.walk(tree))
    return bool(imported & BODY_BUILDERS) and not literal_messages


def _trained_rows_think(path: Path) -> bool:
    for line in path.read_text().splitlines():
        for message in json.loads(line).get("messages", []):
            if message.get("role") == "assistant" and THINK_TAG in str(message.get("content")):
                return True
    return False


def thinking_consistent(ctx: Context) -> Result:
    root = ctx.root
    problems, notes = [], []
    if not _thinking_off_in_chat((root / CHAT).read_text()):
        problems.append(f"{CHAT} chat_body does not send enable_thinking false to every body")
    if not _server_uses_builders((root / SERVER_LLM).read_text()):
        problems.append(f"{SERVER_LLM} builds a request body without the {CHAT} builders")
    ondevice = (root / ONDEVICE).read_text()
    if not ONDEVICE_THINKING_OFF.search(ondevice) or THINKING_ON.search(ondevice):
        problems.append(f"{ONDEVICE} does not send enable_thinking false")
    configs = [Path("distil") / task / "config.yaml" for task in TASKS]
    configs += [p for p in (Path("models") / task / "config.yaml" for task in TASKS)
                if (root / p).is_file()]
    problems += [f"{p} sets a thinking key" for p in configs
                 if THINKING_KEY.search((root / p).read_text())]
    clients = [Path("models") / task / "model_client.py" for task in TASKS]
    problems += [f"{p} (distil's own client) does not turn thinking off" for p in clients
                 if (root / p).is_file() and CLIENT_THINKING_OFF not in (root / p).read_text()]
    rows = [Path("distil") / task / "train.jsonl" for task in TASKS]
    present = [p for p in rows if (root / p).is_file()]
    problems += [f"{p} has assistant answers with {THINK_TAG}" for p in present
                 if _trained_rows_think(root / p)]
    absent = [str(p) for p in (*clients, *rows) if not (root / p).is_file()]
    if absent:
        notes.append("not present, not checked: " + ", ".join(absent))
    evidence = (str(CHAT), str(SERVER_LLM), str(ONDEVICE), *map(str, configs),
                *map(str, clients), *map(str, present))
    if problems:
        return Result(Status.FAIL, "; ".join(problems), evidence)
    return Result(Status.PASS, "trained without thinking (no thinking key in the configs, no "
                  f"{THINK_TAG} in the training answers, distil's clients send enable_thinking "
                  "false) and served without it: every laptop request body and the phone's "
                  "request send enable_thinking false" + ("; " + "; ".join(notes) if notes else ""),
                  evidence)


def quantisation_measured(ctx: Context) -> Result:
    try:
        values = metrics.task_numbers(metrics.load(ctx.metrics), "quantisation", QUANT_FIELDS)
    except metrics.MetricsError as err:
        return _metrics_fail(ctx, err)
    summary = "; ".join(f"{task} f16 {v['f16']:.3f}, Q8_0 {v['q8_0']:.3f} "
                        f"({v['q8_0'] - v['f16']:+.3f})" for task, v in values.items())
    return Result(Status.PASS, f"same held-out rows at full precision and as shipped: {summary}",
                  (shown(ctx, ctx.metrics),))


def parity_measured(ctx: Context) -> Result:
    try:
        data = metrics.load(ctx.metrics)
        agreeing = {task: metrics.count(metrics.section(data, "parity_details", task),
                                        "agreeing_rows", f"parity_details.{task}")
                    for task in TASKS}
        scored = {task: metrics.scored_rows(data, task).rows for task in TASKS}
        summary = "; ".join(f"{task} {rows} of {scored[task]} "
                            f"({metrics.percent(rows, scored[task])})"
                            for task, rows in agreeing.items())
    except metrics.MetricsError as err:
        return _metrics_fail(ctx, err)
    return Result(Status.PASS, f"laptop Q8_0 labels agree with distil's own predictions on the "
                               f"same rows: {summary}", (shown(ctx, ctx.metrics),))


def _teacher_errors(data: dict[str, Any], task: str) -> str:
    where = f"teacher_errors.{task}.student"
    found = metrics.section(data, "teacher_errors", task).get("student")
    if not isinstance(found, dict):
        raise metrics.MetricsError(f"metrics.json has no {where}")
    wrong, repeats, crew = (metrics.count(found, key, where) for key in TEACHER_COUNTS)
    return (f"{task}: of {wrong} rows the teacher gets wrong, the student repeats the teacher's "
            f"label on {repeats} ({metrics.percent(repeats, wrong)}) and matches the crew on "
            f"{crew} ({metrics.percent(crew, wrong)})")


def teacher_errors_measured(ctx: Context) -> Result:
    try:
        data = metrics.load(ctx.metrics)
        summary = "; ".join(_teacher_errors(data, task) for task in TASKS)
    except metrics.MetricsError as err:
        return _metrics_fail(ctx, err)
    return Result(Status.PASS, summary, (shown(ctx, ctx.metrics),))


def student_against_teacher(ctx: Context) -> Result:
    try:
        lifts = _lifts(metrics.load(ctx.metrics))
    except metrics.MetricsError as err:
        return _metrics_fail(ctx, err)
    summary = "; ".join(f"{task} student {lift.student:.3f} against teacher {lift.teacher:.3f}"
                        for task, lift in lifts.items())
    evidence = (shown(ctx, ctx.metrics), str(DEMO))
    lines = {line.strip() for line in (ctx.root / DEMO).read_text().splitlines()}
    if STAGE_TABLE_HEADER not in lines:
        return Result(Status.FAIL, f"{summary}; {DEMO} has no student against teacher table "
                                   f"(header row \"{STAGE_TABLE_HEADER}\")", evidence)
    return Result(Status.PASS, f"{summary}; the table is in {DEMO}", evidence)


def one_change_per_iteration(ctx: Context) -> Result:
    logs = [run_log(task) for task in TASKS]
    missing = [str(p) for p in logs if not (ctx.root / p).is_file()]
    if missing:
        return skip_missing(missing)
    rows = {str(p): table_rows((ctx.root / p).read_text(), LEDGER_COLUMNS) for p in logs}
    empty = [log for log, found in rows.items() if not found]
    blank = [f"{log}: {row['SLM']}" for log, found in rows.items() for row in found
             if not (row["Hypothesis"] and row["Change"])]
    evidence = (*rows, ITERATIONS_DOC)
    if empty or blank:
        return Result(Status.FAIL, f"no ledger in {empty}; trainings without a hypothesis or "
                                   f"change: {blank}", evidence)
    counts = ", ".join(f"{len(found)} in {log}" for log, found in rows.items())
    return Result(Status.PASS, f"every training in the run ledgers names its hypothesis and the "
                               f"one change against its baseline ({counts})", evidence)
