"""Merge a distil labs LoRA adapter into its base model so llama.cpp can convert it to GGUF.

Run: python -m pipeline.inference.merge_lora <model-dir> <out-dir>   (needs make install-build)
<model-dir> is the extracted `distil slm download` folder holding model-adapter/.
A base model already in models/hf/<name> is used instead of the Hub, so this works offline.
Only the bases in PINNED_BASES are accepted, each fetched from the Hub at its pinned commit; a
local copy must match the digests in LOCAL_BASE_FILES.
"""

import argparse
import hashlib
import json
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pipeline.config import ROOT
from pipeline.paths import inside, owner_only

MODELS_DIR = ROOT / "models"
LOCAL_MODELS = MODELS_DIR / "hf"
VISION_LANGUAGE_SUFFIX = "ForConditionalGeneration"
CHAT_TEMPLATE = "chat_template.jinja"
TOKENIZER_CONFIG = "tokenizer_config.json"
BASE_RECORD = "base_model.json"
OUT_FOLDER_MODE = 0o700
# A local base copy may hold these besides its pinned files: no loader reads them.
INERT_BASE_FILES = frozenset({"LICENSE", "README.md", ".gitattributes"})
# Written by the Hub download into the folder it fills.
DOWNLOAD_RECORDS = ".cache"
# Hub commits, so a base cannot change under the adapter after it was trained.
PINNED_BASES = {
    "Qwen/Qwen3-0.6B": "c1899de289a04d12100db370d81485cdf75e47ca",
    "Qwen/Qwen3-1.7B": "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e",
    "Qwen/Qwen3.5-0.8B": "2fc06364715b967f1860aea9cf38778875588b17",
    "Qwen/Qwen3.5-2B": "15852e8c16360a2fea060d615a32b45270f8a8fc",
}
# SHA-256 of every file the merge reads from a local copy in models/hf/, with the commit it was
# downloaded at; see load_local_base_files.
LOCAL_BASES_FILE = Path(__file__).with_name("local_bases.json")


def load_local_base_files(path: Path = LOCAL_BASES_FILE) -> dict[str, dict[str, str]]:
    """The pinned digests of each local base copy, by base and file name.

    They were taken from the copy the shipped models were built from. It was downloaded at the
    pinned commit, and its download records hold the Hub's sha256 for the two large files and git
    blob ids for the rest, all of which match these files. A record whose commit is not the one
    in PINNED_BASES is refused, so the digests and the pin cannot drift apart.
    """
    bases = json.loads(path.read_text())
    for name, record in bases.items():
        if record["commit"] != PINNED_BASES.get(name):
            raise ValueError(f"{path} pins {name} at commit {record['commit']}, but PINNED_BASES "
                             f"pins it at {PINNED_BASES.get(name)}")
    return {name: {entry["name"]: entry["sha256"] for entry in record["files"]}
            for name, record in bases.items()}


LOCAL_BASE_FILES = load_local_base_files()


@dataclass(frozen=True)
class Base:
    """Where the base model loads from; revision is None for a local copy."""

    name: str
    source: str
    revision: str | None


def model_folders(model_dir: Path, out_dir: Path,
                  models_dir: Path = MODELS_DIR) -> tuple[Path, Path]:
    """Both folders resolved, refused when either leads outside models/, when another account
    could replace them or a folder above them, or when out_dir is a link."""
    if out_dir.is_symlink():
        raise PermissionError(f"{out_dir} is a symbolic link; remove it and merge again")
    resolved_out = inside(out_dir, models_dir)
    if resolved_out == models_dir.resolve():
        raise ValueError(f"{out_dir} is the models folder itself, not a folder inside it")
    owner_only(next(part for part in (resolved_out, *resolved_out.parents) if part.exists()))
    return owner_only(inside(model_dir, models_dir)), resolved_out


def base_model_name(adapter_dir: Path) -> str:
    config = json.loads((adapter_dir / "adapter_config.json").read_text())
    return str(config["base_model_name_or_path"])


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_local_copy(name: str, folder: Path,
                     local_files: Mapping[str, Mapping[str, str]]) -> None:
    """Refuse a local copy unless every pinned file of the base has its pinned digest and it
    holds nothing else a loader might read: only the inert files and the download records."""
    pinned = local_files.get(name)
    if not pinned:
        raise ValueError(f"{folder} has no pinned digests for {name}; remove it so {name} loads "
                         f"from the Hub at commit {PINNED_BASES[name]}")
    unpinned = sorted(entry.name for entry in folder.iterdir()
                      if entry.name not in pinned and entry.name not in INERT_BASE_FILES
                      and not (entry.name == DOWNLOAD_RECORDS and entry.is_dir()))
    if unpinned:
        raise ValueError(f"{folder} holds files that are not pinned for {name}: "
                         f"{', '.join(unpinned)}; remove them")
    for file_name, expected in pinned.items():
        actual = sha256(folder / file_name)
        if actual != expected:
            raise ValueError(f"{folder / file_name} has sha256 {actual}, not the pinned {expected} "
                             f"of {name} at commit {PINNED_BASES[name]}")


def resolve_base(name: str, local_models: Path = LOCAL_MODELS,
                 local_files: Mapping[str, Mapping[str, str]] = LOCAL_BASE_FILES) -> Base:
    """A local copy (models/hf/Qwen3-0.6B for Qwen/Qwen3-0.6B) when present and matching its
    pinned digests, else the Hub name at its pinned commit; a base outside PINNED_BASES is
    refused."""
    if name not in PINNED_BASES:
        raise ValueError(f"base model {name} is not one of the pinned bases: "
                         f"{', '.join(sorted(PINNED_BASES))}")
    local = local_models / name.split("/")[-1]
    if (local / "config.json").exists():
        folder = owner_only(local)
        check_local_copy(name, folder, local_files)
        return Base(name, str(folder), None)
    return Base(name, name, PINNED_BASES[name])


def is_vision_language(architecture: str) -> bool:
    """Qwen3.5 checkpoints are vision-language models; their adapters target that class."""
    return architecture.endswith(VISION_LANGUAGE_SUFFIX)


def readable_by_converter(config: dict[str, Any]) -> dict[str, Any]:
    """transformers 5 saves the special-token list as extra_special_tokens; the GGUF converter
    runs transformers 4 (tools/.venv-convert), which expects it as additional_special_tokens.
    """
    tokens = config.get("extra_special_tokens")
    if not isinstance(tokens, list):
        return config
    converted = {k: v for k, v in config.items() if k != "extra_special_tokens"}
    converted["additional_special_tokens"] = tokens
    return converted


def install(built: Path, out_dir: Path, staging: Path) -> None:
    """Move built into out_dir and any old out_dir into staging; a link at out_dir is refused."""
    if out_dir.is_symlink():
        raise PermissionError(f"{out_dir} is a symbolic link; remove it and merge again")
    if out_dir.exists():
        out_dir.rename(staging / "old")
    built.rename(out_dir)


def merge(model_dir: Path, out_dir: Path, local_models: Path = LOCAL_MODELS) -> Path:
    """Write the merged model into a fresh private folder next to out_dir, then move it into
    place, so nothing is written through a link put at out_dir while the merge runs."""
    # Build-only packages (make install-build), imported here so the module loads without them.
    import torch
    from peft import PeftModel
    from transformers import (
        AutoConfig,
        AutoModelForCausalLM,
        AutoModelForImageTextToText,
        AutoTokenizer,
    )

    adapter = model_dir / "model-adapter"
    base = resolve_base(base_model_name(adapter), local_models)
    architecture = AutoConfig.from_pretrained(base.source, revision=base.revision).architectures[0]
    vision = is_vision_language(architecture)
    loader = AutoModelForImageTextToText if vision else AutoModelForCausalLM
    model = loader.from_pretrained(base.source, dtype=torch.bfloat16, revision=base.revision)
    merged = PeftModel.from_pretrained(model, adapter).merge_and_unload()
    staging = Path(tempfile.mkdtemp(prefix=".merge-", dir=out_dir.parent))
    try:
        built = staging / "new"
        built.mkdir(mode=OUT_FOLDER_MODE)
        merged.save_pretrained(built, safe_serialization=True)
        if (adapter / TOKENIZER_CONFIG).exists():
            tokenizer = AutoTokenizer.from_pretrained(adapter)
        else:
            tokenizer = AutoTokenizer.from_pretrained(base.source, revision=base.revision)
        tokenizer.save_pretrained(built)
        saved = built / TOKENIZER_CONFIG
        config = readable_by_converter(json.loads(saved.read_text()))
        saved.write_text(json.dumps(config, indent=2, ensure_ascii=False))
        if (adapter / CHAT_TEMPLATE).exists():
            shutil.copy(adapter / CHAT_TEMPLATE, built / CHAT_TEMPLATE)
        (built / BASE_RECORD).write_text(json.dumps(asdict(base), indent=2) + "\n")
        install(built, out_dir, staging)
    finally:
        shutil.rmtree(staging)
    return out_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    parser.add_argument("out_dir", type=Path)
    args = parser.parse_args()
    model_dir, out_dir = model_folders(args.model_dir, args.out_dir)
    print("merged model written to", merge(model_dir, out_dir))


if __name__ == "__main__":
    main()
