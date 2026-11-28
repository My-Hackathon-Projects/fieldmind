"""Merge a distil labs LoRA adapter into its base model so llama.cpp can convert it to GGUF.

Run: python -m pipeline.inference.merge_lora <model-dir> <out-dir>   (needs make install-build)
<model-dir> is the extracted `distil slm download` folder holding model-adapter/.
A base model already in models/hf/<name> is used instead of the Hub, so this works offline.
Only the bases in PINNED_BASES are accepted, each fetched from the Hub at its pinned commit.
"""

import argparse
import json
import shutil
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
# Hub commits, so a base cannot change under the adapter after it was trained.
PINNED_BASES = {
    "Qwen/Qwen3-0.6B": "c1899de289a04d12100db370d81485cdf75e47ca",
    "Qwen/Qwen3-1.7B": "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e",
    "Qwen/Qwen3.5-0.8B": "2fc06364715b967f1860aea9cf38778875588b17",
    "Qwen/Qwen3.5-2B": "15852e8c16360a2fea060d615a32b45270f8a8fc",
}


@dataclass(frozen=True)
class Base:
    """Where the base model loads from; revision is None for a local copy."""

    name: str
    source: str
    revision: str | None


def model_folders(model_dir: Path, out_dir: Path,
                  models_dir: Path = MODELS_DIR) -> tuple[Path, Path]:
    """Both folders resolved, refused when either leads outside models/."""
    return inside(model_dir, models_dir), inside(out_dir, models_dir)


def base_model_name(adapter_dir: Path) -> str:
    config = json.loads((adapter_dir / "adapter_config.json").read_text())
    return str(config["base_model_name_or_path"])


def resolve_base(name: str, local_models: Path = LOCAL_MODELS) -> Base:
    """A local copy (models/hf/Qwen3-0.6B for Qwen/Qwen3-0.6B) when present, else the Hub name
    at its pinned commit; a base outside PINNED_BASES is refused."""
    if name not in PINNED_BASES:
        raise ValueError(f"base model {name} is not one of the pinned bases: "
                         f"{', '.join(sorted(PINNED_BASES))}")
    local = local_models / name.split("/")[-1]
    if (local / "config.json").exists():
        return Base(name, str(owner_only(local)), None)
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


def merge(model_dir: Path, out_dir: Path, local_models: Path = LOCAL_MODELS) -> Path:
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
    merged.save_pretrained(out_dir, safe_serialization=True)
    if (adapter / TOKENIZER_CONFIG).exists():
        tokenizer = AutoTokenizer.from_pretrained(adapter)
    else:
        tokenizer = AutoTokenizer.from_pretrained(base.source, revision=base.revision)
    tokenizer.save_pretrained(out_dir)
    saved = out_dir / TOKENIZER_CONFIG
    config = readable_by_converter(json.loads(saved.read_text()))
    saved.write_text(json.dumps(config, indent=2, ensure_ascii=False))
    if (adapter / CHAT_TEMPLATE).exists():
        shutil.copy(adapter / CHAT_TEMPLATE, out_dir / CHAT_TEMPLATE)
    (out_dir / BASE_RECORD).write_text(json.dumps(asdict(base), indent=2) + "\n")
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
