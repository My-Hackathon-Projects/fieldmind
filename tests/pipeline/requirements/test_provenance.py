import json
from pathlib import Path
from typing import Any

import pytest

from pipeline.requirements.model import CommandResult, Runner
from pipeline.requirements.provenance import (
    MANIFEST,
    SHIPPED,
    build,
    carried_rebuild,
    lineage,
    platform_record,
    read_ids,
)

LOG = """## Lineage

| # | Entity | Id | Parent | What it is | Cost $ | Status |
|---|---|---|---|---|---|---|
| D3 | Dataset | ds-1 | none | rows | 0 | done |
| M3 | Training | slm-1 | D3 | shipped | 1.35 | done |
| M4 | Training | slm-2 | DM9 | sweep | not recorded | done |
"""


def offline_runner() -> Runner:
    """No distil login: the platform record is left out."""
    def run(command: object) -> CommandResult:
        return CommandResult(1, "", "not logged in")

    return run


def test_read_ids_reads_name_value_lines() -> None:
    assert read_ids("# comment\nA=1\nB = 2\n\n") == {"A": "1", "B": "2"}


def test_lineage_gives_cost_and_the_dataset_id() -> None:
    row = lineage(LOG, "slm-1")

    assert row == {"parent": "D3", "what": "shipped", "cost_usd": "1.35", "status": "done",
                   "parent_id": "ds-1"}


def test_lineage_marks_an_unrecorded_dataset() -> None:
    assert lineage(LOG, "slm-2")["parent_id"] == "not recorded"


def test_lineage_refuses_an_unknown_id() -> None:
    with pytest.raises(ValueError, match="no lineage row for slm-9"):
        lineage(LOG, "slm-9")


def test_manifest_traces_each_model_from_tar_to_gguf(shipped_root: Path) -> None:
    manifest = json.loads((shipped_root / MANIFEST).read_text())

    for model, record in zip(SHIPPED, manifest["models"], strict=True):
        assert record["slm_id"] == model.slm_id
        assert record["adapter_matches_tar"] is True
        assert [s["step"] for s in record["chain"]] == [
            "download", "extract", "extract", "merge", "convert", "quantise"]
        assert record["lineage"]["parent_id"] == "dataset-id"
        assert record["differs_from_base"]["differing"] == 2
        assert record["differs_from_base"]["differing_by_kind"] == {"attn_q.weight": 1,
                                                                    "attn_v.weight": 1}
    assert "rebuild" not in manifest


def test_manifest_holds_no_secret_like_values(shipped_root: Path) -> None:
    text = (shipped_root / MANIFEST).read_text().lower()

    assert not any(word in text for word in ("token", "api_key", "password"))


def test_adapter_that_differs_from_its_tar_is_flagged(shipped_root: Path) -> None:
    adapter = shipped_root / SHIPPED[0].folder / "model-adapter" / "adapter_config.json"
    adapter.write_text(json.dumps({"base_model_name_or_path": "x", "r": 1,
                                   "target_modules": []}))

    assert build(shipped_root, offline_runner(), None)["models"][0]["adapter_matches_tar"] is False


def test_build_names_a_missing_file(shipped_root: Path) -> None:
    (shipped_root / "models" / "fm-problem-q8_0.gguf").unlink()

    with pytest.raises(FileNotFoundError, match=r"fm-problem-q8_0\.gguf"):
        build(shipped_root, offline_runner(), None)


def _rebuild(models: list[dict[str, Any]], digest: str) -> dict[str, Any]:
    return {"rebuild": {"results": [
        {"task": m["task"], "outcome": "byte-identical",
         "steps": [{"step": "quantise", "shipped_sha256": digest or m["chain"][-1]["sha256"]}]}
        for m in models]}}


def test_an_earlier_rebuild_is_kept_while_the_files_are_unchanged(shipped_root: Path) -> None:
    models = json.loads((shipped_root / MANIFEST).read_text())["models"]

    assert carried_rebuild(_rebuild(models, ""), models) is not None
    assert carried_rebuild(_rebuild(models, "other"), models) is None
    assert carried_rebuild({}, models) is None


def answering(returncode: int, stdout: str) -> Runner:
    def run(command: object) -> CommandResult:
        return CommandResult(returncode, stdout, "")

    return run


def test_platform_record_reads_the_training_from_distil(tmp_path: Path) -> None:
    model = SHIPPED[0]
    shown = json.dumps({"id": model.slm_id, "dataset_id": "ds-9", "status": "JOB_SUCCESS",
                        "created_at": "2026-11-28T16:35:44Z", "source": "dataset"})

    record = platform_record(model, tmp_path, answering(0, shown), None)

    assert record == {"command": f"distil slm show --output json {model.slm_id}",
                      "dataset_id": "ds-9", "created_at": "2026-11-28T16:35:44Z",
                      "status": "JOB_SUCCESS"}


def test_platform_record_keeps_the_earlier_one_without_a_login(tmp_path: Path) -> None:
    earlier = {"platform": {"dataset_id": "ds-9"}}

    assert platform_record(SHIPPED[0], tmp_path, answering(1, ""), earlier) == {
        "dataset_id": "ds-9"}
    assert platform_record(SHIPPED[0], tmp_path, answering(1, ""), None) is None


def test_platform_record_refuses_another_model(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="describes other"):
        platform_record(SHIPPED[0], tmp_path, answering(0, '{"id": "other"}'), None)
