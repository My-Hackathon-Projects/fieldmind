"""Trace each shipped GGUF to its distil labs training: ids, configs, costs and sha256 digests.

Run:
  python -m pipeline.requirements.provenance build
      writes distil/provenance.json from distil/runs and models/ (identifiers and digests only)
  python -m pipeline.requirements.provenance build --rebuild-dir <empty folder>
      also rebuilds the merged weights and both GGUFs from model.tar in that folder with the
      repository's own steps (needs make install-build and tools/llama.cpp-src) and records
      whether they match the shipped files
"""

import argparse
import hashlib
import json
import re
import subprocess
import tarfile
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pipeline.config import ROOT
from pipeline.digest import sha256_file
from pipeline.inference.llama_server import QUANTIZE, tool_path
from pipeline.requirements.gguf import GgufDiff, compare
from pipeline.requirements.markdown import table_rows
from pipeline.requirements.model import CommandResult, Runner, run_command

MANIFEST = Path("distil") / "provenance.json"
IDS_FILE = Path("distil") / "runs" / "ids.sh"
BASE_HUB_NAME = "Qwen/Qwen3-0.6B"
BASE_GGUF = Path("models") / "Qwen3-0.6B-Q8_0.gguf"
CONVERT_PY = Path("tools") / ".venv-convert" / "bin" / "python"
CONVERTER = Path("tools") / "llama.cpp-src" / "convert_hf_to_gguf.py"
LLAMA_SRC = Path("tools") / "llama.cpp-src"
QUANT_TYPE = "Q8_0"
BUILD_TIMEOUT_S = 900.0
BUILD_COMMAND = "python -m pipeline.requirements.provenance build"
REBUILD_COMMAND = BUILD_COMMAND + " --rebuild-dir <empty folder>"
BYTE_IDENTICAL = "byte-identical"
SAME_WEIGHTS = "same tensor data, different metadata"
DIFFERENT_WEIGHTS = "different tensor data"
LINEAGE_COLUMNS = {"Parent": "parent", "What it is": "what", "Cost $": "cost_usd",
                   "Status": "status"}
ROW_LABEL, ID_COLUMN = "#", "Id"
NOT_RECORDED = "not recorded"
VERSION_LINE = re.compile(r"^version: .+$", re.MULTILINE)
DISTIL = "distil"
DISTIL_LOCAL = Path("tools") / "bin" / "distil"
SLM_SHOW = ("slm", "show", "--output", "json")
PLATFORM_FIELDS = ("dataset_id", "created_at", "status")
ADAPTER_FILES = ("adapter_model.safetensors", "adapter_config.json")


def run_log(task: str) -> Path:
    """The run log of a task's trainings, with its lineage and ledger tables."""
    return Path("distil") / "runs" / task / "log.md"


@dataclass(frozen=True)
class ShippedModel:
    """A shipped classifier: its distil SLM id, what it was trained on, its name in ids.sh and
    its training inputs."""

    task: str
    slm_id: str
    description: str
    ids_name: str
    training_inputs: tuple[Path, ...]

    @property
    def folder(self) -> Path:
        return Path("models") / self.task

    @property
    def run_log(self) -> Path:
        return run_log(self.task)

    def configs(self) -> tuple[Path, ...]:
        job = Path("distil") / self.task
        return (job / "config.yaml", job / "job_description.json", self.folder / "config.yaml",
                *self.training_inputs)

    def chain(self) -> tuple["ChainStep", ...]:
        f16 = Path("models") / f"fm-{self.task}-f16.gguf"
        q8 = Path("models") / f"fm-{self.task}-{QUANT_TYPE.lower()}.gguf"
        merged = self.folder / "merged"
        return (
            ChainStep("download", self.folder / "model.tar",
                      f"distil slm download --destination {self.folder} {self.slm_id}"),
            *(ChainStep("extract", self.folder / "model-adapter" / name,
                        f"tar -xf {self.folder}/model.tar -C {self.folder}")
              for name in ADAPTER_FILES),
            ChainStep("merge", merged / "model.safetensors",
                      f"python -m pipeline.inference.merge_lora {self.folder} {merged}"),
            ChainStep("convert", f16, f"{CONVERT_PY} {CONVERTER} {merged} --outfile {f16} "
                                      "--outtype f16"),
            ChainStep("quantise", q8, f"{QUANTIZE} {f16} {q8} {QUANT_TYPE}"),
        )


@dataclass(frozen=True)
class ChainStep:
    step: str
    path: Path
    command: str


SHIPPED = (
    ShippedModel("activity", "0fa3da26-cde7-4a80-8df4-ba90bb5d6b80",
                 "Qwen3-0.6B trained on all real training rows plus 500 generated rows",
                 "MIX_activity_real_all_syn_500",
                 (Path("distil/runs/activity/mix-sweep/config.yaml"),)),
    ShippedModel("problem", "2142df14-dfe8-44c9-baca-3550ce79518b",
                 "Qwen3-0.6B trained on all real training rows", "PRB_SLM_ALL_Q06",
                 (Path("distil/runs/problem/model-training/realall-Qwen3-0.6B/input/config.yaml"),
                  Path("distil/runs/problem/model-training/realall-Qwen3-0.6B/input/"
                       "job_description.json"))),
)


def read_ids(text: str) -> dict[str, str]:
    """NAME=id lines of distil/runs/ids.sh."""
    pairs = (line.split("=", 1) for line in text.splitlines()
             if "=" in line and not line.startswith("#"))
    return {name.strip(): value.strip() for name, value in pairs}


def lineage(log_text: str, slm_id: str) -> dict[str, str]:
    """The lineage row of a training, with the id of the Dataset it was trained on."""
    rows = table_rows(log_text, (ROW_LABEL, ID_COLUMN, *LINEAGE_COLUMNS))
    row = next((r for r in rows if r[ID_COLUMN] == slm_id), None)
    if row is None:
        raise ValueError(f"no lineage row for {slm_id} in the run log")
    parent = next((r[ID_COLUMN] for r in rows if r[ROW_LABEL] == row["Parent"]), NOT_RECORDED)
    return {**{key: row[column] for column, key in LINEAGE_COLUMNS.items()}, "parent_id": parent}


def file_record(root: Path, path: Path) -> dict[str, Any]:
    full = root / path
    if not full.is_file():
        raise FileNotFoundError(f"{path} is needed to build the provenance manifest")
    return {"path": str(path), "sha256": sha256_file(full), "bytes": full.stat().st_size}


def tar_member_digests(archive: Path, names: tuple[str, ...]) -> dict[str, str]:
    digests = {}
    with tarfile.open(archive) as tar:
        for name in names:
            member = tar.extractfile(name)
            if member is None:
                raise ValueError(f"{archive} has no file {name}")
            digests[name] = hashlib.sha256(member.read()).hexdigest()
    return digests


def diff_summary(diff: GgufDiff) -> dict[str, Any]:
    kinds = Counter(name.split(".", 2)[-1] for name in diff.differing_tensors)
    return {"tensors": diff.tensors, "differing": len(diff.differing_tensors),
            "differing_by_kind": dict(sorted(kinds.items())),
            "only_in_shipped": list(diff.only_in_first), "only_in_other": list(diff.only_in_second),
            "differing_metadata": list(diff.differing_metadata)}


def distil_cli(root: Path) -> str:
    local = root / DISTIL_LOCAL
    return str(local) if local.is_file() else DISTIL


def platform_record(model: ShippedModel, root: Path, run: Runner,
                    previous: dict[str, Any] | None) -> dict[str, Any] | None:
    """What distil labs itself says about the training (read-only, costs nothing).

    Without the CLI or a login, the record from the previous manifest is kept.
    """
    done = run([distil_cli(root), *SLM_SHOW, model.slm_id])
    command = " ".join([DISTIL, *SLM_SHOW, model.slm_id])
    if done.returncode == 0:
        try:
            data = json.loads(done.stdout)
        except json.JSONDecodeError as err:
            raise ValueError(f"{command} did not print JSON: {done.stdout[:200]}") from err
        if data.get("id") != model.slm_id:
            raise ValueError(f"{command} describes {data.get('id')}, not {model.slm_id}")
        return {"command": command, **{key: data.get(key) for key in PLATFORM_FIELDS}}
    if previous is not None and isinstance(previous.get("platform"), dict):
        return dict(previous["platform"])
    return None


def model_record(model: ShippedModel, root: Path, run: Runner,
                 previous: dict[str, Any] | None = None) -> dict[str, Any]:
    chain = model.chain()
    archive_names = tuple(f"model-adapter/{name}" for name in ADAPTER_FILES)
    in_tar = tar_member_digests(root / chain[0].path, archive_names)
    steps = [{"step": s.step, "command": s.command, **file_record(root, s.path)} for s in chain]
    extracted = {f"model-adapter/{Path(s['path']).name}": s["sha256"]
                 for s in steps if s["step"] == "extract"}
    adapter = json.loads((root / model.folder / "model-adapter" / "adapter_config.json")
                         .read_text())
    return {
        "task": model.task,
        "slm_id": model.slm_id,
        "ids_name": model.ids_name,
        "base_model": adapter["base_model_name_or_path"],
        "lora": {"r": adapter["r"], "target_modules": adapter["target_modules"]},
        "lineage": lineage((root / model.run_log).read_text(), model.slm_id),
        "platform": platform_record(model, root, run, previous),
        "configs": [file_record(root, path) for path in model.configs()],
        "chain": steps,
        "adapter_matches_tar": extracted == in_tar,
        "differs_from_base": diff_summary(compare(root / chain[-1].path, root / BASE_GGUF)),
    }


def converter_commit(root: Path, run: Runner) -> str:
    commit = run(["git", "-C", str(root / LLAMA_SRC), "rev-parse", "HEAD"])
    return commit.stdout.strip() or f"unknown: {commit.stderr.strip()}"


def _build_step(command: list[str]) -> CommandResult:
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=True,
                              timeout=BUILD_TIMEOUT_S)
    except subprocess.CalledProcessError as err:
        raise RuntimeError(f"{command[0]} exited with {err.returncode}: "
                           f"{err.stderr.strip()[-500:]}") from err
    return CommandResult(done.returncode, done.stdout, done.stderr)


def rebuild_model(model: ShippedModel, root: Path, workdir: Path) -> dict[str, Any]:
    """Rebuild merged weights, f16 and Q8_0 from model.tar and compare them with the shipped."""
    from pipeline.inference.merge_lora import merge

    work = workdir / model.task
    work.mkdir(parents=True)
    with tarfile.open(root / model.folder / "model.tar") as archive:
        archive.extractall(work, filter="data")
    merged = merge(work, work / "merged")
    f16, q8 = work / "f16.gguf", work / "q8_0.gguf"
    _build_step([str(root / CONVERT_PY), str(root / CONVERTER), str(merged), "--outfile",
                 str(f16), "--outtype", "f16"])
    quantised = _build_step([tool_path(QUANTIZE), str(f16), str(q8), QUANT_TYPE])
    version = VERSION_LINE.search(quantised.stdout + quantised.stderr)
    shipped = {s.step: root / s.path for s in model.chain()}
    rebuilt = {"merge": merged / "model.safetensors", "convert": f16, "quantise": q8}
    steps = []
    for step, path in rebuilt.items():
        digest, shipped_digest = sha256_file(path), sha256_file(shipped[step])
        steps.append({"step": step, "sha256": digest, "shipped_sha256": shipped_digest,
                      "identical": digest == shipped_digest})
    result: dict[str, Any] = {"task": model.task, "steps": steps,
                              QUANTIZE: version.group(0) if version else "not printed"}
    if all(step["identical"] for step in steps):
        result["outcome"] = BYTE_IDENTICAL
    else:
        diff = compare(shipped["quantise"], q8)
        result["outcome"] = SAME_WEIGHTS if diff.identical_weights else DIFFERENT_WEIGHTS
        result["q8_0_diff"] = diff_summary(diff)
    return result


def carried_rebuild(previous: dict[str, Any],
                    models: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Keep an earlier rebuild only while the shipped files it compared against are unchanged."""
    rebuild = previous.get("rebuild")
    if not isinstance(rebuild, dict):
        return None
    shipped = {m["task"]: {s["sha256"] for s in m["chain"]} for m in models}
    for result in rebuild.get("results", []):
        if not {s["shipped_sha256"] for s in result["steps"]} <= shipped.get(result["task"], set()):
            return None
    return rebuild


def build(root: Path, run: Runner, rebuild_dir: Path | None) -> dict[str, Any]:
    manifest_path = root / MANIFEST
    previous = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    earlier = {m.get("slm_id"): m for m in previous.get("models", [])}
    models = [model_record(model, root, run, earlier.get(model.slm_id)) for model in SHIPPED]
    manifest: dict[str, Any] = {
        "about": "Identifiers and sha256 digests only, no secrets. Paths are relative to the "
                 "repository root; models/ and distil/runs/ are git-ignored and stay local.",
        "builder": BUILD_COMMAND,
        "rebuild_command": REBUILD_COMMAND,
        "base_model": {"hub_name": BASE_HUB_NAME, "gguf": file_record(root, BASE_GGUF)},
        "models": models,
    }
    if rebuild_dir is not None:
        manifest["rebuild"] = {"date": datetime.now(UTC).astimezone().date().isoformat(),
                               "llama.cpp-src": converter_commit(root, run),
                               "results": [rebuild_model(m, root, rebuild_dir) for m in SHIPPED]}
    elif (kept := carried_rebuild(previous, models)) is not None:
        manifest["rebuild"] = kept
    return manifest


def write_manifest(manifest: dict[str, Any], root: Path) -> Path:
    path = root / MANIFEST
    path.write_text(json.dumps(manifest, indent=2) + "\n")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["build"])
    parser.add_argument("--rebuild-dir", type=Path, default=None)
    args = parser.parse_args()
    manifest = build(ROOT, run_command, args.rebuild_dir)
    print("wrote", write_manifest(manifest, ROOT))
    for result in manifest.get("rebuild", {}).get("results", []):
        print(f"{result['task']}: rebuild from model.tar is {result['outcome']}")


if __name__ == "__main__":
    main()
