import io
import json
import shutil
import struct
import tarfile
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from pipeline.requirements.model import CommandResult, Context, Runner
from pipeline.requirements.provenance import (
    ADAPTER_FILES,
    BASE_GGUF,
    SHIPPED,
    build,
    write_manifest,
)

METRICS_FIXTURE = Path(__file__).parent / "metrics.json"
NOT_LOGGED_IN = CommandResult(1, "", "not logged in")
ALIGNMENT = 32
F32 = 0
FLOAT_BYTES = 4
STRING, ARRAY, UINT32 = 8, 9, 4

WriteGguf = Callable[[Path, dict[str, str], dict[str, bytes]], Path]
GgufBytes = Callable[..., bytes]
MakeContext = Callable[..., Context]


def _string(text: str) -> bytes:
    raw = text.encode()
    return struct.pack("<Q", len(raw)) + raw


def _pad(data: bytes | bytearray) -> bytes:
    return bytes(-len(data) % ALIGNMENT)


def gguf_bytes(metadata: dict[str, str], tensors: dict[str, bytes],
               tensor_type: int = F32) -> bytes:
    """A GGUF v3 file with string metadata, a token array, and one-dimensional tensors."""
    out = bytearray(b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(metadata) + 2))
    out += _string("general.alignment") + struct.pack("<II", UINT32, ALIGNMENT)
    out += _string("tokenizer.ggml.tokens") + struct.pack("<IIQ", ARRAY, STRING, 2)
    out += _string("a") + _string("b")
    for key, value in metadata.items():
        out += _string(key) + struct.pack("<I", STRING) + _string(value)
    offset = 0
    for name, data in tensors.items():
        out += _string(name) + struct.pack("<IQIQ", 1, len(data) // FLOAT_BYTES, tensor_type,
                                           offset)
        offset += len(data) + len(_pad(data))
    out += _pad(out)
    for data in tensors.values():
        out += data + _pad(data)
    return bytes(out)


def write_gguf_file(path: Path, metadata: dict[str, str], tensors: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gguf_bytes(metadata, tensors))
    return path


def fake_runner(results: dict[str, CommandResult] | None = None) -> Runner:
    """Answers each command by its first two words; unknown commands succeed with no output."""
    known = results or {}

    def run(command: Sequence[str]) -> CommandResult:
        return known.get(" ".join(command[:2]), CommandResult(0, "", ""))

    return run


def context(root: Path, run: Runner | None = None, metrics: Path | None = None,
            e2e_result: Path | None = None) -> Context:
    return Context(root=root, run=run or fake_runner(), metrics=metrics or root / "metrics.json",
                   e2e_result=e2e_result or root / "e2e.json")


BASE_TENSORS = {"blk.0.attn_q.weight": b"\x01" * 8, "blk.0.attn_v.weight": b"\x02" * 8,
                "blk.0.ffn_up.weight": b"\x03" * 8}
ADAPTER_CONFIG = {"base_model_name_or_path": "Qwen/Qwen3-0.6B", "r": 64,
                  "target_modules": ["q_proj", "v_proj"]}


def shipped_tensors(task: str) -> dict[str, bytes]:
    marker = task.encode()[:1]
    return {**BASE_TENSORS, "blk.0.attn_q.weight": marker * 8, "blk.0.attn_v.weight": marker * 8}


def _tar(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def lineage_log(slm_id: str) -> str:
    return ("# run log\n\n## Lineage\n\n"
            "| # | Entity | Id | Parent | What it is | Cost $ | Status |\n"
            "|---|---|---|---|---|---|---|\n"
            "| D3 | Dataset | dataset-id | none | real rows | 0 | done |\n"
            f"| M3 | Training | {slm_id} | D3 | shipped | 1.35 | done |\n\n"
            "## Ledger\n\n"
            "| Iteration | Hypothesis | Change | SLM | Score |\n"
            "|---|---|---|---|---|\n"
            f"| 1 | real labels help | train on real rows | {slm_id} | 0.6 |\n")


def make_shipped_tree(root: Path) -> None:
    write_gguf_file(root / BASE_GGUF, {"general.name": "base"}, BASE_TENSORS)
    ids = []
    for model in SHIPPED:
        adapter = {"adapter_model.safetensors": model.task.encode() * 3,
                   "adapter_config.json": json.dumps(ADAPTER_CONFIG).encode()}
        assert set(adapter) == set(ADAPTER_FILES)
        folder = root / model.folder
        (folder / "model-adapter").mkdir(parents=True)
        (folder / "model.tar").write_bytes(_tar({f"model-adapter/{k}": v
                                                 for k, v in adapter.items()}))
        for name, data in adapter.items():
            (folder / "model-adapter" / name).write_bytes(data)
        (folder / "merged").mkdir()
        (folder / "merged" / "model.safetensors").write_bytes(b"merged " + model.task.encode())
        for step in model.chain():
            if step.step in ("convert", "quantise"):
                write_gguf_file(root / step.path, {"general.name": model.task},
                                shipped_tensors(model.task))
        for config in model.configs():
            (root / config).parent.mkdir(parents=True, exist_ok=True)
            (root / config).write_text(f"base:\n  task: question-answering\n# {config}\n")
        (root / model.run_log).write_text(lineage_log(model.slm_id))
        ids.append(f"{model.ids_name}={model.slm_id}")
    (root / "distil" / "runs" / "ids.sh").write_text("# ids\n" + "\n".join(ids) + "\n")
    (root / "README.md").write_text(
        "# App\n\nTested on an Apple M5 Pro laptop with 24 GB RAM.\n\n"
        + "".join(f"make gguf TASK={m.task} SLM={m.slm_id}\n" for m in SHIPPED))
    write_manifest(build(root, fake_runner({"distil slm": NOT_LOGGED_IN}), None), root)


@pytest.fixture
def write_gguf() -> WriteGguf:
    return write_gguf_file


@pytest.fixture
def gguf_of() -> GgufBytes:
    return gguf_bytes


@pytest.fixture
def shipped_root(tmp_path: Path) -> Path:
    make_shipped_tree(tmp_path)
    return tmp_path


@pytest.fixture
def make_ctx() -> MakeContext:
    return context


@pytest.fixture
def metrics_file(tmp_path: Path) -> Path:
    path = tmp_path / "metrics.json"
    shutil.copy(METRICS_FIXTURE, path)
    return path
