"""Laptop runs that the report scores: each GGUF on the 400 scored rows and P(problem) for every
test-well and validation entry, all through our own llama-server on localhost.

Run (needs models/, llama-server and llama-quantize; pick a free port of your own):
  python -m pipeline.evaluation.local_runs --port 8620 [--out logs/evaluation]
Writes to --out: <task>-<variant>.jsonl (gold, prediction and milliseconds per row, one request at
a time after one warm-up request, as a crew member sends them), runs.json (model file, sha256 and
the load average before and after each run), gguf/ (Q6_K, Q5_K_M and Q4_K_M quantisations of the
shipped F16 files, made with llama-quantize), <name>-test-wells.jsonl (the shipped activity
model and the base model on every test-well entry, see TEST_WELLS_RUNS) and
{test,validation}-probabilities.jsonl (pipeline.evaluation.problem_alerts predict).
"""

import argparse
import asyncio
import json
import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd

from pipeline.config import ACTIVITIES_FILE, MODELS_DIR, ROOT, TARGET_COLUMN, TASKS
from pipeline.data.distil_export import Row, read_rows
from pipeline.data.split import held_out_entries
from pipeline.digest import sha256_file
from pipeline.evaluation import problem_alerts
from pipeline.evaluation.local_eval import Endpoint, run, task_prompt
from pipeline.evaluation.sources import relative, scored_rows_file
from pipeline.inference.llama_server import QUANTIZE, new_api_key, running_server, tool_path

DEFAULT_OUT = ROOT / "logs" / "evaluation"
BASE_MODEL = MODELS_DIR / "Qwen3-0.6B-Q8_0.gguf"
# General local models with no training, on the same prompt and grammar: the alternative to
# fine-tuning that a team could run offline today.
UNTUNED = {"gemma4b": MODELS_DIR / "gemma-3-4b-it-Q4_K_M.gguf",
           "gemma1b": MODELS_DIR / "gemma-3-1b-it-Q8_0.gguf"}
# The iteration-1 problem student (Qwen3.5-0.8B, real rows capped per label), the only local
# file of a student larger than 0.6B: its size and speed stand for that student size.
LARGER_STUDENT = ("problem", "it1q08-q8_0", MODELS_DIR / "fm-problem-it1-q08-q8_0.gguf")
TEST_WELLS_RUN = "activity-q8_0-test-wells"
# Every test-well entry, in test order: the shipped activity model (the problem model's labels
# come with test-probabilities.jsonl), and the base model for the lift on the rows distil never
# scored.
TEST_WELLS_RUNS = {TEST_WELLS_RUN: ("activity", MODELS_DIR / "fm-activity-q8_0.gguf"),
                   "activity-base-test-wells": ("activity", BASE_MODEL),
                   "problem-base-test-wells": ("problem", BASE_MODEL)}
QUANTISATIONS = ("Q6_K", "Q5_K_M", "Q4_K_M")
# The iteration-2 activity model (slm 667f08e2, all real rows): its K-quant files in models/ are
# byte-identical to llama-quantize of fm-activity-realall-f16.gguf, not of the shipped model.
ITERATION_2_TASK = "activity"
ITERATION_2_PREFIX = "it2-"
SEQUENTIAL = 1
QUANTISE_TIMEOUT_S = 600
RUNS_FILE = "runs.json"


@dataclass(frozen=True)
class LocalModel:
    task: str
    variant: str
    model: Path

    @property
    def name(self) -> str:
        return f"{self.task}-{self.variant}"


@dataclass(frozen=True)
class RunRecord:
    name: str
    model: str
    model_bytes: int
    model_sha256: str
    rows: int
    load_average_before: tuple[float, float, float]
    load_average_after: tuple[float, float, float]


def quantised_file(out: Path, task: str, kind: str) -> Path:
    return out / "gguf" / f"fm-{task}-{kind.lower()}.gguf"


def local_models(out: Path) -> list[LocalModel]:
    models = []
    for task in TASKS:
        models += [LocalModel(task, "base", BASE_MODEL),
                   LocalModel(task, "f16", MODELS_DIR / f"fm-{task}-f16.gguf"),
                   LocalModel(task, "q8_0", MODELS_DIR / f"fm-{task}-q8_0.gguf")]
        models += [LocalModel(task, kind.lower(), quantised_file(out, task, kind))
                   for kind in QUANTISATIONS]
        models += [LocalModel(task, name, path) for name, path in UNTUNED.items()]
    models.append(LocalModel(*LARGER_STUDENT))
    iteration_2 = {"f16": MODELS_DIR / "fm-activity-realall-f16.gguf",
                   "q8_0": MODELS_DIR / "fm-activity-realall-q8_0.gguf"}
    iteration_2 |= {kind.lower(): MODELS_DIR / f"fm-activity-{kind.lower()}.gguf"
                    for kind in QUANTISATIONS}
    return models + [LocalModel(ITERATION_2_TASK, ITERATION_2_PREFIX + variant, path)
                     for variant, path in iteration_2.items()]


def quantise(source: Path, target: Path, kind: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run([tool_path(QUANTIZE), str(source), str(target), kind],
                            capture_output=True, text=True, timeout=QUANTISE_TIMEOUT_S,
                            check=False)
    if result.returncode != 0:
        raise RuntimeError(f"{QUANTIZE} {source.name} to {kind} failed: {result.stderr[-500:]}")


def score_model(spec: LocalModel, port: int, out: Path) -> RunRecord:
    prompt, rows = task_prompt(spec.task), read_rows(scored_rows_file(spec.task))
    key = new_api_key()
    before = os.getloadavg()
    with running_server(spec.model, port, key, out / f"{spec.name}.log") as url:
        endpoint = Endpoint(url, key)
        asyncio.run(run(rows[:1], endpoint, prompt, concurrency=SEQUENTIAL))
        predictions = asyncio.run(run(rows, endpoint, prompt, concurrency=SEQUENTIAL))
    after = os.getloadavg()
    (out / f"{spec.name}.jsonl").write_text("".join(
        json.dumps({"gold": r.answer, "prediction": p.label, "ms": round(p.latency_ms, 2)}) + "\n"
        for r, p in zip(rows, predictions, strict=True)))
    return RunRecord(name=spec.name, model=relative(spec.model, out),
                     model_bytes=spec.model.stat().st_size, model_sha256=sha256_file(spec.model),
                     rows=len(rows), load_average_before=before, load_average_after=after)


def score_test_wells(name: str, port: int, out: Path) -> None:
    """One of TEST_WELLS_RUNS on every test-well entry, in test order."""
    task, model = TEST_WELLS_RUNS[name]
    entries = held_out_entries(pd.read_parquet(ACTIVITIES_FILE))
    rows = [Row(user=text, answer=answer) for text, answer in
            zip(entries["input"], entries[TARGET_COLUMN[task]], strict=True)]
    key = new_api_key()
    with running_server(model, port, key, out / f"{name}.log") as url:
        # One at a time: parallel requests share the server's context between slots, and the
        # longest activity inputs then overflow their slot.
        predictions = asyncio.run(run(rows, Endpoint(url, key), task_prompt(task),
                                      concurrency=SEQUENTIAL))
    (out / f"{name}.jsonl").write_text("".join(
        json.dumps({"gold": r.answer, "prediction": p.label}) + "\n"
        for r, p in zip(rows, predictions, strict=True)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for task in TASKS:
        for kind in QUANTISATIONS:
            target = quantised_file(args.out, task, kind)
            if not target.exists():
                quantise(MODELS_DIR / f"fm-{task}-f16.gguf", target, kind)
    records = []
    for spec in local_models(args.out):
        record = score_model(spec, args.port, args.out)
        records.append(asdict(record))
        print(f"{record.name}: {record.rows} rows, load {record.load_average_after[0]:.2f}")
    (args.out / RUNS_FILE).write_text(json.dumps(records, indent=1) + "\n")
    for name in TEST_WELLS_RUNS:
        score_test_wells(name, args.port, args.out)
        print(f"{name}.jsonl written")
    for rows in ("test", "validation"):
        problem_alerts.predict(rows, args.port, args.out / f"{rows}-probabilities.jsonl")
        print(f"{rows}-probabilities.jsonl written")


if __name__ == "__main__":
    main()
