import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from pipeline.inference.merge_lora import (
    PINNED_BASES,
    Base,
    base_model_name,
    is_vision_language,
    merge,
    model_folders,
    readable_by_converter,
    resolve_base,
)


def test_base_model_name_comes_from_the_adapter_config(tmp_path: Path) -> None:
    (tmp_path / "adapter_config.json").write_text(
        json.dumps({"base_model_name_or_path": "Qwen/Qwen3-0.6B", "r": 64}))
    assert base_model_name(tmp_path) == "Qwen/Qwen3-0.6B"


def test_a_local_copy_of_the_base_is_preferred(tmp_path: Path) -> None:
    local = tmp_path / "Qwen3-0.6B"
    local.mkdir()
    (local / "config.json").write_text("{}")
    assert resolve_base("Qwen/Qwen3-0.6B", tmp_path) == Base(
        "Qwen/Qwen3-0.6B", str(local.resolve()), None)
    assert resolve_base("Qwen/Qwen3.5-0.8B", tmp_path) == Base(
        "Qwen/Qwen3.5-0.8B", "Qwen/Qwen3.5-0.8B", PINNED_BASES["Qwen/Qwen3.5-0.8B"])


def test_a_local_copy_others_can_write_is_refused(tmp_path: Path) -> None:
    local = tmp_path / "Qwen3-0.6B"
    local.mkdir()
    (local / "config.json").write_text("{}")
    local.chmod(0o777)
    with pytest.raises(PermissionError, match="writable by other accounts"):
        resolve_base("Qwen/Qwen3-0.6B", tmp_path)


def test_a_base_outside_the_allow_list_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Qwen/Qwen3-0.6B") as raised:
        resolve_base("someone/Qwen3-0.6B-modified", tmp_path)
    assert "someone/Qwen3-0.6B-modified" in str(raised.value)


def test_every_pinned_revision_is_a_full_commit_sha() -> None:
    assert all(len(sha) == 40 and int(sha, 16) >= 0 for sha in PINNED_BASES.values())


def fake_module(name: str, **attributes: object) -> ModuleType:
    module = ModuleType(name)
    module.__dict__.update(attributes)
    return module


class Loads:
    """Fake torch, peft and transformers modules that record every from_pretrained call."""

    def __init__(self, architecture: str) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.architecture = architecture

    def loader(self, kind: str, result: object) -> SimpleNamespace:
        def from_pretrained(name: object, *args: object, **kwargs: Any) -> object:
            self.calls.append((kind, str(name), kwargs))
            return result
        return SimpleNamespace(from_pretrained=from_pretrained)

    def modules(self) -> dict[str, ModuleType]:
        def save_model(out_dir: Path, **_kwargs: object) -> None:
            Path(out_dir).mkdir(parents=True, exist_ok=True)

        def save_tokenizer(out_dir: Path) -> None:
            (Path(out_dir) / "tokenizer_config.json").write_text("{}")

        merged = SimpleNamespace(save_pretrained=save_model)
        model = SimpleNamespace()
        return {
            "torch": fake_module("torch", bfloat16="bfloat16"),
            "peft": fake_module("peft", PeftModel=self.loader(
                "adapter", SimpleNamespace(merge_and_unload=lambda: merged))),
            "transformers": fake_module(
                "transformers",
                AutoConfig=self.loader(
                    "config", SimpleNamespace(architectures=[self.architecture])),
                AutoModelForCausalLM=self.loader("causal", model),
                AutoModelForImageTextToText=self.loader("vision", model),
                AutoTokenizer=self.loader(
                    "tokenizer", SimpleNamespace(save_pretrained=save_tokenizer))),
        }


def test_a_hub_base_is_loaded_at_its_pinned_revision(tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    name = "Qwen/Qwen3.5-0.8B"
    adapter = tmp_path / "model" / "model-adapter"
    adapter.mkdir(parents=True)
    (adapter / "adapter_config.json").write_text(json.dumps({"base_model_name_or_path": name}))
    loads = Loads("Qwen3_5ForConditionalGeneration")
    for module, fake in loads.modules().items():
        monkeypatch.setitem(sys.modules, module, fake)
    out_dir = tmp_path / "merged"
    merge(tmp_path / "model", out_dir, local_models=tmp_path / "hf")
    from_base = [(kind, kwargs) for kind, source, kwargs in loads.calls if source == name]
    assert [kind for kind, _ in from_base] == ["config", "vision", "tokenizer"]
    assert all(kwargs["revision"] == PINNED_BASES[name] for _, kwargs in from_base)
    assert json.loads((out_dir / "base_model.json").read_text()) == {
        "name": name, "revision": PINNED_BASES[name], "source": name}


@pytest.mark.parametrize(("architecture", "expected"), [
    ("Qwen3_5ForConditionalGeneration", True),
    ("Qwen3ForCausalLM", False),
])
def test_vision_language_models_are_detected(architecture: str, expected: bool) -> None:
    assert is_vision_language(architecture) is expected


def test_the_v5_special_token_list_gets_its_v4_name() -> None:
    config = {"extra_special_tokens": ["<|im_start|>", "<|im_end|>"], "model_max_length": 8}
    assert readable_by_converter(config) == {
        "additional_special_tokens": ["<|im_start|>", "<|im_end|>"], "model_max_length": 8}


def test_a_v4_tokenizer_config_is_left_alone() -> None:
    config = {"additional_special_tokens": ["<|im_start|>"], "extra_special_tokens": {}}
    assert readable_by_converter(config) == config


def test_merge_folders_must_stay_inside_models(tmp_path: Path) -> None:
    models = tmp_path / "models"
    (models / "activity").mkdir(parents=True)
    assert model_folders(models / "activity", models / "activity" / "merged", models)[0] == (
        models / "activity").resolve()
    with pytest.raises(ValueError, match="outside"):
        model_folders(models / ".." / "elsewhere", models / "out", models)
