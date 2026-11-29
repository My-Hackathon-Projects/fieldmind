import hashlib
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
    load_local_base_files,
    merge,
    model_folders,
    readable_by_converter,
    resolve_base,
)


def test_base_model_name_comes_from_the_adapter_config(tmp_path: Path) -> None:
    (tmp_path / "adapter_config.json").write_text(
        json.dumps({"base_model_name_or_path": "Qwen/Qwen3-0.6B", "r": 64}))
    assert base_model_name(tmp_path) == "Qwen/Qwen3-0.6B"


LOCAL_CONFIG = b'{"architectures": ["Qwen3ForCausalLM"]}'
LOCAL_FILES = {"Qwen/Qwen3-0.6B": {"config.json": hashlib.sha256(LOCAL_CONFIG).hexdigest()}}


def local_copy(local_models: Path, config: bytes = LOCAL_CONFIG) -> Path:
    local = local_models / "Qwen3-0.6B"
    local.mkdir(parents=True)
    (local / "config.json").write_bytes(config)
    return local


def test_a_local_copy_of_the_base_is_preferred(tmp_path: Path) -> None:
    local = local_copy(tmp_path)
    assert resolve_base("Qwen/Qwen3-0.6B", tmp_path, LOCAL_FILES) == Base(
        "Qwen/Qwen3-0.6B", str(local.resolve()), None)
    assert resolve_base("Qwen/Qwen3.5-0.8B", tmp_path, LOCAL_FILES) == Base(
        "Qwen/Qwen3.5-0.8B", "Qwen/Qwen3.5-0.8B", PINNED_BASES["Qwen/Qwen3.5-0.8B"])


def test_a_local_copy_others_can_write_is_refused(tmp_path: Path) -> None:
    local_copy(tmp_path).chmod(0o777)
    with pytest.raises(PermissionError, match="writable by other accounts"):
        resolve_base("Qwen/Qwen3-0.6B", tmp_path, LOCAL_FILES)


def test_a_local_copy_that_differs_from_its_pinned_digest_is_refused(tmp_path: Path) -> None:
    local_copy(tmp_path, b'{"architectures": ["SomethingElse"]}')
    with pytest.raises(ValueError, match=r"config\.json has sha256 .* not the pinned"):
        resolve_base("Qwen/Qwen3-0.6B", tmp_path, LOCAL_FILES)


def test_a_local_copy_missing_a_pinned_file_is_refused(tmp_path: Path) -> None:
    local_copy(tmp_path)
    pinned = {"Qwen/Qwen3-0.6B": {**LOCAL_FILES["Qwen/Qwen3-0.6B"], "model.safetensors": "0" * 64}}
    with pytest.raises(FileNotFoundError, match=r"model\.safetensors"):
        resolve_base("Qwen/Qwen3-0.6B", tmp_path, pinned)


@pytest.mark.parametrize("extra", ["added_tokens.json", "model.safetensors.index.json",
                                   "special_tokens_map.json", "tokenizer.model",
                                   "model-00001-of-00002.safetensors"])
def test_a_local_copy_with_an_unpinned_file_is_refused(tmp_path: Path, extra: str) -> None:
    (local_copy(tmp_path) / extra).write_text("{}")
    with pytest.raises(ValueError, match=f"files that are not pinned for Qwen/Qwen3-0.6B: {extra}"):
        resolve_base("Qwen/Qwen3-0.6B", tmp_path, LOCAL_FILES)


def test_a_local_copy_with_an_unpinned_folder_is_refused(tmp_path: Path) -> None:
    (local_copy(tmp_path) / "original").mkdir()
    with pytest.raises(ValueError, match=r"not pinned for Qwen/Qwen3-0\.6B: original"):
        resolve_base("Qwen/Qwen3-0.6B", tmp_path, LOCAL_FILES)


def test_a_local_copy_may_hold_its_licence_readme_and_download_records(tmp_path: Path) -> None:
    local = local_copy(tmp_path)
    for inert in ("LICENSE", "README.md", ".gitattributes"):
        (local / inert).write_text("text")
    (local / ".cache" / "huggingface").mkdir(parents=True)
    assert resolve_base("Qwen/Qwen3-0.6B", tmp_path, LOCAL_FILES).source == str(local.resolve())


def test_a_file_named_like_the_download_records_folder_is_refused(tmp_path: Path) -> None:
    (local_copy(tmp_path) / ".cache").write_text("{}")
    with pytest.raises(ValueError, match=r"not pinned for Qwen/Qwen3-0\.6B: \.cache"):
        resolve_base("Qwen/Qwen3-0.6B", tmp_path, LOCAL_FILES)


def test_a_local_copy_of_a_base_without_pinned_digests_is_refused(tmp_path: Path) -> None:
    local_copy(tmp_path)
    with pytest.raises(ValueError, match="no pinned digests"):
        resolve_base("Qwen/Qwen3-0.6B", tmp_path, {})


def test_every_pinned_local_copy_names_a_pinned_base_and_full_sha256_digests() -> None:
    local_base_files = load_local_base_files()
    assert set(local_base_files) <= set(PINNED_BASES)
    digests = [sha for files in local_base_files.values() for sha in files.values()]
    assert digests
    assert all(len(sha) == 64 and int(sha, 16) >= 0 for sha in digests)


def test_a_base_outside_the_allow_list_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"Qwen/Qwen3-0\.6B") as raised:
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
def test_vision_language_models_are_detected(architecture: str, *, expected: bool) -> None:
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


def test_merge_folders_others_can_write_are_refused(tmp_path: Path) -> None:
    models = tmp_path / "models"
    (models / "activity" / "model-adapter").mkdir(parents=True)
    models.chmod(0o777)
    with pytest.raises(PermissionError, match="writable by other accounts"):
        model_folders(models / "activity", models / "activity" / "merged", models)


def test_a_link_at_the_merge_output_is_refused(tmp_path: Path) -> None:
    models = tmp_path / "models"
    (models / "activity" / "elsewhere").mkdir(parents=True)
    (models / "activity" / "merged").symlink_to(models / "activity" / "elsewhere")
    with pytest.raises(PermissionError, match="symbolic link"):
        model_folders(models / "activity", models / "activity" / "merged", models)


def adapter_folder(models: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    adapter = models / "activity" / "model-adapter"
    adapter.mkdir(parents=True)
    (adapter / "adapter_config.json").write_text(
        json.dumps({"base_model_name_or_path": "Qwen/Qwen3.5-0.8B"}))
    for module, fake in Loads("Qwen3_5ForConditionalGeneration").modules().items():
        monkeypatch.setitem(sys.modules, module, fake)
    return models / "activity"


def test_the_merge_output_replaces_the_old_one_in_a_private_folder(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    models = tmp_path / "models"
    model_dir = adapter_folder(models, monkeypatch)
    (model_dir / "merged").mkdir()
    (model_dir / "merged" / "stale.safetensors").write_text("old")
    model_dir, out_dir = model_folders(model_dir, model_dir / "merged", models)

    merge(model_dir, out_dir, local_models=tmp_path / "hf")

    assert sorted(p.name for p in out_dir.iterdir()) == ["base_model.json",
                                                         "tokenizer_config.json"]
    assert out_dir.stat().st_mode & 0o777 == 0o700
    assert sorted(p.name for p in model_dir.iterdir()) == ["merged", "model-adapter"]


def test_a_merge_output_swapped_for_a_link_after_the_check_is_not_written_through(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    models = tmp_path / "models"
    model_dir = adapter_folder(models, monkeypatch)
    (model_dir / "merged").mkdir()
    model_dir, out_dir = model_folders(model_dir, model_dir / "merged", models)
    victim = tmp_path / "victim"
    victim.mkdir()
    out_dir.rmdir()
    out_dir.symlink_to(victim)

    with pytest.raises(PermissionError, match="symbolic link"):
        merge(model_dir, out_dir, local_models=tmp_path / "hf")

    assert list(victim.iterdir()) == []
    assert sorted(p.name for p in model_dir.iterdir()) == ["merged", "model-adapter"]


def test_local_digests_pinned_at_another_commit_are_refused(tmp_path: Path) -> None:
    record = tmp_path / "local_bases.json"
    record.write_text(json.dumps({"Qwen/Qwen3-0.6B": {"commit": "0" * 40, "files": []}}))
    with pytest.raises(ValueError, match=r"pins Qwen/Qwen3-0\.6B at commit 0+, but PINNED_BASES"):
        load_local_base_files(record)
