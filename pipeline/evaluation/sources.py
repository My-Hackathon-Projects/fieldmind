"""Every input of the evaluation report, where it lives, and how to read a predictions file.

All of them are git-ignored: the prepared data (make data), distil labs downloads in distil/runs,
the verification's base-model runs, and our own laptop runs (pipeline.evaluation.local_runs).
"""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from pipeline.config import DATA_DIR, ROOT
from pipeline.data.distil_export import message_text

RUNS = ROOT / "distil" / "runs"
VERIFICATION = ROOT / "logs" / "verification" / "work" / "metrics"
ACTIVITIES = DATA_DIR / "activities.parquet"
LABELS_FILE = DATA_DIR / "labels.json"
HASH_CHUNK_BYTES = 1 << 20
TEACHER = "teacher-evaluation"
TRAINING = "model-training"
SWEEP = RUNS / "sweep-predictions"
LOCAL_RUNS_NAME = "<local runs>"
SIZE_RUN_PREFIX = {"activity": "ACT", "problem": "PRB"}

# Groups: the base student, the teacher, other large models, the shipped student, its training
# history, and the data-mix sweep.
BASE, TEACHER_GROUP, LARGE, SHIPPED, ITERATION, SWEEP_GROUP = (
    "base", "teacher", "large", "shipped", "iteration", "sweep")


@dataclass(frozen=True)
class Method:
    key: str
    name: str
    group: str
    path: Path


@dataclass(frozen=True)
class PredictionFile:
    gold: list[str]
    predictions: list[str]
    latencies_ms: list[float] | None


class MissingInputs(FileNotFoundError):
    def __init__(self, missing: Iterable[Path], hint: str) -> None:
        names = "\n".join(f"  {path}" for path in missing)
        super().__init__(f"missing evaluation inputs:\n{names}\n{hint}")


def _teacher(task: str, folder: str) -> Path:
    return RUNS / task / TEACHER / folder / "output" / "predictions.jsonl"


def _training(task: str, folder: str, file: str = "predictions.jsonl") -> Path:
    return RUNS / task / TRAINING / folder / "output" / file


def _sweep(folder: str, file: str = "predictions.jsonl") -> Path:
    return SWEEP / folder / file


def _common(task: str) -> list[Method]:
    glm_v1 = {"activity": ("glm-5.3-jd-v1-d076d81e", "glm-5.3-jd-v1-80285c70"),
              "problem": ("glm-5.3-jd-v1-0ffadd33", "glm-5.3-jd-v1-f710ae24")}[task]
    return [
        Method("base", "Qwen3-0.6B before training, laptop", BASE,
               VERIFICATION / f"base-{task}-grammar400.jsonl"),
        Method("glm_v1_r1", "GLM-5.3 teacher, prompt v1, run 1", TEACHER_GROUP,
               _teacher(task, glm_v1[0])),
        Method("glm_v1_r2", "GLM-5.3 teacher, prompt v1, run 2", TEACHER_GROUP,
               _teacher(task, glm_v1[1])),
        Method("glm_v2_r1", "GLM-5.3 teacher, prompt v2, run 1", TEACHER_GROUP,
               _teacher(task, "glm-jd-v2-r1")),
        Method("glm_v2_r2", "GLM-5.3 teacher, prompt v2, run 2", TEACHER_GROUP,
               _teacher(task, "glm-jd-v2-r2")),
        Method("gpt", "GPT-6.1 Terra", LARGE, _teacher(task, "v2-GPT_6")),
        Method("kimi", "Kimi K3.1 Pro", LARGE, _teacher(task, "v2-KIMI_K3")),
        Method("claude", "Claude Sonnet 5.5", LARGE, _teacher(task, "v2-CLAUDE_SONNET_5_5")),
    ]


def _history(task: str) -> list[Method]:
    student = {"activity": "Qwen3-0.6B", "problem": "Qwen3.5-0.8B"}[task]
    methods = [
        Method("real_q06", "Qwen3-0.6B, real rows capped per label (iteration 1)", ITERATION,
               _training(task, "real-Qwen3-0.6B")),
        Method("real_q08", "Qwen3.5-0.8B, real rows capped per label (iteration 1)", ITERATION,
               _training(task, "real-Qwen3.5-0.8B")),
        Method("realall_q08", "Qwen3.5-0.8B, every real row (iteration 2)", ITERATION,
               _training(task, "realall-Qwen3.5-0.8B")),
        Method("syn_q08", "Qwen3.5-0.8B, synthetic only (ablation)", ITERATION,
               _training(task, "syn-Qwen3.5-0.8B")),
        Method("realsyn_q08", "Qwen3.5-0.8B, capped real plus 1,500 synthetic (ablation)",
               ITERATION, _training(task, "realsyn-Qwen3.5-0.8B")),
        Method("all_q17", "Qwen3-1.7B, every real row (size)", ITERATION,
               _sweep(f"{SIZE_RUN_PREFIX[task]}_SLM_ALL_Q17")),
        Method("all_q2", "Qwen3.5-2B, every real row (size)", ITERATION,
               _sweep(f"{SIZE_RUN_PREFIX[task]}_SLM_ALL_Q2")),
    ]
    mixes = [("real_1500", "1,500 real"), ("real_5000", "5,000 real"),
             ("noise", "every real row, second run"), ("syn_1500", "1,500 synthetic"),
             ("syn_all", "every synthetic row"),
             ("real_all_syn_1500", "every real plus 1,500 synthetic"),
             ("real_all_syn_all", "every real plus every synthetic row")]
    methods += [Method(f"mix_{mix}", f"{student}, {label} (sweep)", SWEEP_GROUP,
                       _sweep(f"MIX_{task}_{mix}")) for mix, label in mixes]
    return methods


def methods(task: str) -> list[Method]:
    """Stored predictions on the 400 scored rows, in the report's order."""
    if task == "activity":
        shipped = [
            Method("platform", "FieldMind activity (shipped), platform", SHIPPED,
                   _sweep("MIX_activity_real_all_syn_500")),
            Method("laptop", "FieldMind activity (shipped), laptop Q8_0", SHIPPED,
                   _sweep("MIX_activity_real_all_syn_500", "local-q8_0.jsonl")),
        ]
        extra = [
            Method("realall_q06", "Qwen3-0.6B, every real row (iteration 2)", ITERATION,
                   _training(task, "realall-Qwen3-0.6B")),
            Method("realall_q06_laptop", "Qwen3-0.6B, every real row, laptop Q8_0", ITERATION,
                   _training(task, "realall-Qwen3-0.6B", "local-q8_0.jsonl")),
            Method("mix_real_all_syn_500_seed2", "Qwen3-0.6B, every real plus 500 synthetic,"
                   " second run (sweep)", SWEEP_GROUP,
                   _sweep("MIX_activity_real_all_syn_500_seed2")),
        ]
    else:
        shipped = [
            Method("platform", "FieldMind problem (shipped), platform", SHIPPED,
                   _training(task, "realall-Qwen3-0.6B")),
            Method("laptop", "FieldMind problem (shipped), laptop Q8_0", SHIPPED,
                   _training(task, "realall-Qwen3-0.6B", "local-q8_0.jsonl")),
        ]
        extra = [Method("mix_real_all_syn_500", "Qwen3.5-0.8B, every real plus 500 synthetic"
                        " (sweep)", SWEEP_GROUP, _sweep("MIX_problem_real_all_syn_500"))]
    return _common(task) + shipped + _history(task) + extra


def read_predictions(path: Path) -> PredictionFile:
    """A distil labs predictions file (completion, prediction) or a laptop run (gold,
    prediction and optionally ms), in file order."""
    gold, predicted, latencies = [], [], []
    for number, line in enumerate(path.read_text().splitlines(), start=1):
        row = json.loads(line)
        try:
            if "completion" in row:
                gold.append(message_text(row["completion"]))
                predicted.append(message_text(row["prediction"]))
            else:
                gold.append(str(row["gold"]).strip())
                predicted.append(str(row["prediction"]).strip())
        except KeyError as error:
            raise ValueError(f"{path}:{number} has no {error} field") from error
        if "ms" in row:
            latencies.append(float(row["ms"]))
    return PredictionFile(gold=gold, predictions=predicted,
                          latencies_ms=latencies if len(latencies) == len(gold) else None)


def require(paths: Iterable[Path], hint: str) -> None:
    missing = sorted({path for path in paths if not path.is_file()})
    if missing:
        raise MissingInputs(missing, hint)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def relative(path: Path, local: Path | None = None) -> str:
    """The path as a reader of the repository knows it: relative to the repository, or to the
    laptop-runs folder (which lives wherever --local-runs pointed), else the file name only, so
    no home folder is ever written into a result."""
    if local is not None and path.is_relative_to(local):
        return f"{LOCAL_RUNS_NAME}/{path.relative_to(local)}"
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else path.name
