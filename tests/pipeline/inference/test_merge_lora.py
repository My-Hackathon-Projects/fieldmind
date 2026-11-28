import json
from pathlib import Path

import pytest

from pipeline.inference.merge_lora import (
    base_model_name,
    is_vision_language,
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
    assert resolve_base("Qwen/Qwen3-0.6B", tmp_path) == str(local)
    assert resolve_base("Qwen/Qwen3.5-0.8B", tmp_path) == "Qwen/Qwen3.5-0.8B"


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
