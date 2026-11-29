"""Proof that the shipped GGUFs are the distil labs trainings, and differ from the base model."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipeline.digest import sha256_file
from pipeline.requirements import metrics
from pipeline.requirements.gguf import compare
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
from pipeline.requirements.provenance import (
    ADAPTER_FILES,
    BASE_GGUF,
    BYTE_IDENTICAL,
    IDS_FILE,
    MANIFEST,
    NOT_RECORDED,
    ROW_LABEL,
    SAME_WEIGHTS,
    SHIPPED,
    read_ids,
    tar_member_digests,
)

BUILD_HINT = "make provenance"
REBUILD_HINT = "make provenance with REBUILD_DIR set to an empty folder"
BILLING_PAGE = "the distil labs billing page"
# A training is charged its estimate when submitted, so a dry run of the same Dataset and config
# prices it again without starting anything.
COST_SOURCE = ("the distil labs CLI does not report a past training's cost; price the same Dataset "
               f"and config with a dry run of the training, or read {BILLING_PAGE}")
COST_COLUMN = "Cost $"
CURRENCY = "US dollars"
# A run-log cost: an amount in US dollars, then an optional note in brackets.
COST = re.compile(r"^(?P<amount>\d+(?:\.\d+)?)\s*(?:\((?P<note>.*)\))?$")
# A note that gives no reason of its own but points at another lineage row, such as "as M1".
SAME_AS = re.compile(r"^as (?P<row>\w+)$")
# Hugging Face module name of a LoRA target: the GGUF tensor kind it becomes.
GGUF_KINDS = {"q_proj": "attn_q.weight", "k_proj": "attn_k.weight", "v_proj": "attn_v.weight",
              "o_proj": "attn_output.weight"}
DOWNLOAD_STEPS = ("download", "extract")
BUILD_STEPS = ("merge", "convert", "quantise")


class ManifestError(ValueError):
    """distil/provenance.json is missing or lacks a record."""


def load_manifest(root: Path) -> dict[str, Any]:
    path = root / MANIFEST
    if not path.is_file():
        raise ManifestError(f"{MANIFEST} not found; run {BUILD_HINT}")
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ManifestError(f"{MANIFEST} must hold a JSON object")
    return data


def model_records(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    records = {m.get("task"): m for m in manifest.get("models", []) if isinstance(m, dict)}
    missing = [model.task for model in SHIPPED if model.task not in records]
    if missing:
        raise ManifestError(f"{MANIFEST} has no record for {', '.join(missing)}; "
                            f"run {BUILD_HINT}")
    return {model.task: records[model.task] for model in SHIPPED}


def rehash(root: Path, files: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """Files whose digest no longer matches the manifest, and files that are not present."""
    changed, missing = [], []
    for record in files:
        path = root / record["path"]
        if not path.is_file():
            missing.append(record["path"])
        elif sha256_file(path) != record["sha256"]:
            changed.append(record["path"])
    return changed, missing


def _traced(ctx: Context, steps: tuple[str, ...], what: str) -> Result:
    try:
        records = model_records(load_manifest(ctx.root))
    except ManifestError as err:
        return Result(Status.FAIL, str(err), (str(MANIFEST),))
    files = [s for r in records.values() for s in r["chain"] if s["step"] in steps]
    changed, missing = rehash(ctx.root, files)
    evidence = (str(MANIFEST), *(f["path"] for f in files))
    if changed:
        return Result(Status.FAIL, f"sha256 differs from {MANIFEST}: {', '.join(changed)}; "
                                   f"rebuild or run {BUILD_HINT}", evidence)
    if missing:
        return skip_missing(missing)
    return Result(Status.PASS, f"{what}: {len(files)} files re-hashed, every sha256 matches "
                               f"{MANIFEST}", evidence)


def ids_recorded(ctx: Context) -> Result:
    try:
        records = model_records(load_manifest(ctx.root))
    except ManifestError as err:
        return Result(Status.FAIL, str(err), (str(MANIFEST),))
    readme = (ctx.root / README).read_text()
    ids_path = ctx.root / IDS_FILE
    ids = read_ids(ids_path.read_text()) if ids_path.is_file() else None
    problems = []
    for model in SHIPPED:
        if records[model.task].get("slm_id") != model.slm_id:
            problems.append(f"{MANIFEST} names another {model.task} id; run {BUILD_HINT}")
        if model.slm_id not in readme:
            problems.append(f"README does not name the {model.task} id {model.slm_id}")
        if ids is not None and ids.get(model.ids_name) != model.slm_id:
            problems.append(f"{IDS_FILE} maps {model.ids_name} to {ids.get(model.ids_name)}")
    evidence = (str(README), str(MANIFEST), str(IDS_FILE))
    if problems:
        return Result(Status.FAIL, "; ".join(problems), evidence)
    shipped = ", ".join(f"{m.task} {m.slm_id} ({m.description})" for m in SHIPPED)
    cross = (f"and in {IDS_FILE}" if ids is not None
             else f"({IDS_FILE} not present, so not cross-checked)")
    return Result(Status.PASS, f"distil labs trainings {shipped} are named in the README, "
                               f"the manifest {cross}", evidence)


@dataclass(frozen=True)
class TrainingFacts:
    """A training's cost and Dataset; problems fail the row, to_check needs a person."""

    summary: str
    problems: tuple[str, ...]
    to_check: tuple[str, ...]


def cost_words(cost: str, log_text: str | None) -> str:
    """A run-log cost with its unit, and a note that points at another row replaced by that
    row's note."""
    found = COST.match(cost)
    if found is None:
        return cost
    note = found["note"]
    same = SAME_AS.match(note or "")
    if same is not None:
        rows = {row[ROW_LABEL]: row[COST_COLUMN]
                for row in table_rows(log_text or "", (ROW_LABEL, COST_COLUMN))}
        other = COST.match(rows.get(same["row"], ""))
        note = (other["note"] if other is not None and other["note"]
                else f"the same cost as row {same['row']} of the run log")
    return f"{found['amount']} {CURRENCY}" + (f" ({note})" if note else "")


def training_facts(task: str, record: dict[str, Any], run_log: Path,
                   log_text: str | None = None) -> TrainingFacts:
    found = record.get("lineage", {})
    platform = record.get("platform") or {}
    cost, logged = found.get("cost_usd"), found.get("parent_id")
    dataset = logged if logged not in (None, NOT_RECORDED) else platform.get("dataset_id")
    problems, to_check = [], []
    if cost is None:
        problems.append(f"{task} training has no cost entry; run {BUILD_HINT}")
    elif cost == NOT_RECORDED:
        to_check.append(f"{task} training cost is not recorded in {run_log}: {COST_SOURCE}")
    if dataset in (None, NOT_RECORDED):
        problems.append(f"{task} training Dataset id is not recorded; fill it in {run_log}")
    elif platform.get("dataset_id") not in (None, dataset):
        problems.append(f"{run_log} names Dataset {dataset} for the {task} training, distil "
                        f"labs names {platform['dataset_id']}")
    shown_cost = cost_words(cost, log_text) if isinstance(cost, str) else cost
    return TrainingFacts(f"{task} training {record.get('slm_id')} cost {shown_cost}, Dataset "
                         f"{dataset}", tuple(problems), tuple(to_check))


def configs_recorded(ctx: Context) -> Result:
    try:
        records = model_records(load_manifest(ctx.root))
    except ManifestError as err:
        return Result(Status.FAIL, str(err), (str(MANIFEST),))
    files = [c for r in records.values() for c in r.get("configs", [])]
    facts = [training_facts(m.task, records[m.task], m.run_log,
                            (ctx.root / m.run_log).read_text()
                            if (ctx.root / m.run_log).is_file() else None) for m in SHIPPED]
    problems = [problem for fact in facts for problem in fact.problems]
    changed, missing = rehash(ctx.root, files)
    evidence = (str(MANIFEST), *(str(m.run_log) for m in SHIPPED), *(f["path"] for f in files))
    if changed:
        problems.append(f"changed since the manifest: {', '.join(changed)}; run {BUILD_HINT}")
    if problems:
        return Result(Status.FAIL, "; ".join(problems), evidence)
    if missing:
        return skip_missing(missing)
    how = (f"{len(files)} job descriptions and configs re-hashed and match; "
           + "; ".join(fact.summary for fact in facts))
    to_check = [note for fact in facts for note in fact.to_check]
    if to_check:
        return Result(Status.MANUAL, how + "; " + "; ".join(to_check),
                      (*evidence, BILLING_PAGE))
    return Result(Status.PASS, how, evidence)


def adapter_traced(ctx: Context) -> Result:
    result = _traced(ctx, DOWNLOAD_STEPS, "model.tar and the extracted adapter")
    if result.status is not Status.PASS:
        return result
    names = tuple(f"model-adapter/{name}" for name in ADAPTER_FILES)
    for model in SHIPPED:
        in_tar = tar_member_digests(ctx.root / model.folder / "model.tar", names)
        for name, digest in in_tar.items():
            if sha256_file(ctx.root / model.folder / name) != digest:
                return Result(Status.FAIL, f"{model.folder / name} differs from the same file "
                                           "inside model.tar", result.evidence)
    return Result(Status.PASS, result.how + "; the extracted adapter equals the files inside "
                                            "each model.tar", result.evidence)


def gguf_traced(ctx: Context) -> Result:
    return _traced(ctx, BUILD_STEPS, "merged weights, f16 GGUF and shipped Q8_0 GGUF")


def rebuild_reproduces(ctx: Context) -> Result:
    try:
        manifest = load_manifest(ctx.root)
        records = model_records(manifest)
    except ManifestError as err:
        return Result(Status.FAIL, str(err), (str(MANIFEST),))
    rebuild = manifest.get("rebuild")
    if not isinstance(rebuild, dict):
        return Result(Status.FAIL, f"no rebuild recorded; run {REBUILD_HINT}",
                      (str(MANIFEST),))
    outcomes = {}
    for result in rebuild.get("results", []):
        shipped = {s["sha256"] for s in records[result["task"]]["chain"]}
        stale = any(s["shipped_sha256"] not in shipped for s in result["steps"])
        outcomes[result["task"]] = "stale" if stale else result["outcome"]
    good = {BYTE_IDENTICAL, SAME_WEIGHTS}
    summary = ", ".join(f"{task} {outcome}" for task, outcome in outcomes.items())
    evidence = (str(MANIFEST), REBUILD_HINT)
    if set(outcomes) != {m.task for m in SHIPPED} or not set(outcomes.values()) <= good:
        return Result(Status.FAIL, f"rebuild from model.tar: {summary or 'none'}; run "
                                   f"{REBUILD_HINT}", evidence)
    return Result(Status.PASS, f"merged weights, f16 and Q8_0 rebuilt from model.tar on "
                               f"{rebuild.get('date')} with merge_lora, convert_hf_to_gguf.py "
                               f"and llama-quantize: {summary}", evidence)


def weights_differ(ctx: Context) -> Result:
    shipped = {m.task: Path("models") / f"fm-{m.task}-q8_0.gguf" for m in SHIPPED}
    missing = [str(p) for p in (*shipped.values(), BASE_GGUF) if not (ctx.root / p).is_file()]
    if missing:
        return skip_missing(missing)
    try:
        records = model_records(load_manifest(ctx.root))
    except ManifestError as err:
        return Result(Status.FAIL, str(err), (str(MANIFEST),))
    evidence = (*map(str, shipped.values()), str(BASE_GGUF), str(MANIFEST))
    parts = []
    for task, path in shipped.items():
        try:
            diff = compare(ctx.root / path, ctx.root / BASE_GGUF)
        except ValueError as err:
            return Result(Status.FAIL, f"could not read the GGUF files: {err}", evidence)
        if not diff.differing_tensors:
            return Result(Status.FAIL, f"{path} has the same tensor data as {BASE_GGUF}",
                          evidence)
        kinds = {name.split(".", 2)[-1] for name in diff.differing_tensors}
        targets = records[task].get("lora", {}).get("target_modules", [])
        within = kinds <= {GGUF_KINDS.get(t) for t in targets}
        parts.append(f"{path.name}: {len(diff.differing_tensors)} of {diff.tensors} tensors "
                     f"differ ({', '.join(sorted(kinds))}), the others are byte-identical"
                     + (f"; only the adapter's targets ({', '.join(targets)}) changed"
                        if within else ""))
    return Result(Status.PASS, "per-tensor sha256 against the base model: " + "; ".join(parts),
                  evidence)


def behaviour_differs(ctx: Context) -> Result:
    evidence = (shown(ctx, ctx.metrics),)
    try:
        data = metrics.load(ctx.metrics)
        lifts = {m.task: metrics.lift(data, m.task) for m in SHIPPED}
    except metrics.MetricsError as err:
        return Result(Status.FAIL, f"{err}; {EVALUATE_HINT}", evidence)
    same = [task for task, lift in lifts.items() if lift.student == lift.base]
    summary = "; ".join(f"{task} {lift.metric_name} base {lift.base:.3f}, student "
                        f"{lift.student:.3f}"
                        for task, lift in lifts.items())
    if same:
        return Result(Status.FAIL, f"student scores the same as the base model: {summary}",
                      evidence)
    return Result(Status.PASS, f"on the same held-out rows: {summary}", evidence)
