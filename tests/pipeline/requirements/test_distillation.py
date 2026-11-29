import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pipeline.requirements import distillation
from pipeline.requirements.model import Context, Status
from pipeline.requirements.provenance import BASE_GGUF, MANIFEST, SHIPPED

MakeContext = Callable[..., Context]
WriteGguf = Callable[[Path, dict[str, str], dict[str, bytes]], Path]


def manifest(root: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((root / MANIFEST).read_text())
    return data


def save(root: Path, data: dict[str, Any]) -> None:
    (root / MANIFEST).write_text(json.dumps(data))


def test_ids_pass_when_readme_manifest_and_ids_agree(shipped_root: Path,
                                                    make_ctx: MakeContext) -> None:
    result = distillation.ids_recorded(make_ctx(shipped_root))

    assert result.status is Status.PASS
    assert SHIPPED[0].slm_id in result.how
    assert f"({SHIPPED[0].description})" in result.how
    assert SHIPPED[0].ids_name not in result.how
    assert "ids.sh" in result.how


def test_ids_fail_when_the_readme_lacks_an_id(shipped_root: Path, make_ctx: MakeContext) -> None:
    (shipped_root / "README.md").write_text("no ids here")

    result = distillation.ids_recorded(make_ctx(shipped_root))

    assert result.status is Status.FAIL
    assert "README does not name the activity id" in result.how


def test_ids_fail_when_ids_sh_maps_another_model(shipped_root: Path,
                                                make_ctx: MakeContext) -> None:
    (shipped_root / "distil/runs/ids.sh").write_text(f"{SHIPPED[1].ids_name}=other\n"
                                                     f"{SHIPPED[0].ids_name}={SHIPPED[0].slm_id}")

    assert distillation.ids_recorded(make_ctx(shipped_root)).status is Status.FAIL


def test_ids_pass_without_ids_sh_and_say_so(shipped_root: Path, make_ctx: MakeContext) -> None:
    (shipped_root / "distil/runs/ids.sh").unlink()

    result = distillation.ids_recorded(make_ctx(shipped_root))

    assert result.status is Status.PASS
    assert "not cross-checked" in result.how


def test_every_proof_fails_without_the_manifest(shipped_root: Path,
                                               make_ctx: MakeContext) -> None:
    (shipped_root / MANIFEST).unlink()
    checks = (distillation.ids_recorded, distillation.configs_recorded,
              distillation.adapter_traced, distillation.gguf_traced,
              distillation.rebuild_reproduces)

    for check in checks:
        result = check(make_ctx(shipped_root))
        assert result.status is Status.FAIL
        assert "make provenance" in result.how


def test_configs_pass_with_costs(shipped_root: Path, make_ctx: MakeContext) -> None:
    result = distillation.configs_recorded(make_ctx(shipped_root))

    assert result.status is Status.PASS
    assert "cost 1.35 US dollars, Dataset dataset-id" in result.how


def test_a_cost_note_that_points_at_another_row_is_written_out(
        shipped_root: Path, make_ctx: MakeContext) -> None:
    log = shipped_root / SHIPPED[1].run_log
    log.write_text(log.read_text().replace(
        "| D3 | Dataset |", "| M1 | Training | m1-id | D3 | first | 0.42 (covers both tasks) | "
        "done |\n| D3 | Dataset |"))
    _lineage(shipped_root, "problem", cost_usd="1.35 (as M1)")

    result = distillation.configs_recorded(make_ctx(shipped_root))

    assert "problem training 2142df14-dfe8-44c9-baca-3550ce79518b cost 1.35 US dollars (covers " \
           "both tasks)" in result.how
    assert "M1" not in result.how


def _lineage(root: Path, task: str, **values: Any) -> None:
    data = manifest(root)
    record = next(m for m in data["models"] if m["task"] == task)
    for key, value in values.items():
        if key == "platform":
            record["platform"] = value
        else:
            record["lineage"][key] = value
    save(root, data)


def test_an_unrecorded_cost_is_left_for_a_person(shipped_root: Path,
                                                make_ctx: MakeContext) -> None:
    _lineage(shipped_root, "activity", cost_usd="not recorded")

    result = distillation.configs_recorded(make_ctx(shipped_root))

    assert result.status is Status.MANUAL
    assert ("activity training cost is not recorded in distil/runs/activity/log.md: the distil "
            "labs CLI does not report a past training's cost; price the same Dataset and config "
            "with a dry run of the training, or read the distil labs billing page") in result.how
    assert "the distil labs billing page" in result.evidence


def test_a_missing_cost_entry_fails(shipped_root: Path, make_ctx: MakeContext) -> None:
    data = manifest(shipped_root)
    del data["models"][1]["lineage"]["cost_usd"]
    save(shipped_root, data)

    result = distillation.configs_recorded(make_ctx(shipped_root))

    assert result.status is Status.FAIL
    assert "problem training has no cost entry" in result.how


def test_configs_take_the_dataset_from_distil_when_the_log_lacks_it(
        shipped_root: Path, make_ctx: MakeContext) -> None:
    _lineage(shipped_root, "activity", parent_id="not recorded",
             platform={"dataset_id": "ds-platform"})

    result = distillation.configs_recorded(make_ctx(shipped_root))

    assert result.status is Status.PASS
    assert "Dataset ds-platform" in result.how


def test_configs_fail_without_any_dataset_id(shipped_root: Path, make_ctx: MakeContext) -> None:
    _lineage(shipped_root, "problem", parent_id="not recorded")

    result = distillation.configs_recorded(make_ctx(shipped_root))

    assert result.status is Status.FAIL
    assert "problem training Dataset id is not recorded" in result.how


def test_configs_fail_when_the_log_and_distil_disagree(shipped_root: Path,
                                                      make_ctx: MakeContext) -> None:
    _lineage(shipped_root, "problem", platform={"dataset_id": "ds-other"})

    result = distillation.configs_recorded(make_ctx(shipped_root))

    assert result.status is Status.FAIL
    assert "distil labs names ds-other" in result.how


def test_configs_fail_when_a_config_changed(shipped_root: Path, make_ctx: MakeContext) -> None:
    (shipped_root / "distil/problem/config.yaml").write_text("changed")

    result = distillation.configs_recorded(make_ctx(shipped_root))

    assert result.status is Status.FAIL
    assert "distil/problem/config.yaml" in result.how


def test_configs_skip_when_run_inputs_are_absent(shipped_root: Path,
                                                make_ctx: MakeContext) -> None:
    run_config = shipped_root / SHIPPED[0].training_inputs[0]
    run_config.unlink()

    result = distillation.configs_recorded(make_ctx(shipped_root))

    assert result.status is Status.SKIP
    assert str(SHIPPED[0].training_inputs[0]) in result.how


def test_adapter_passes_and_matches_the_tar(shipped_root: Path, make_ctx: MakeContext) -> None:
    result = distillation.adapter_traced(make_ctx(shipped_root))

    assert result.status is Status.PASS
    assert "inside each model.tar" in result.how


def test_adapter_fails_when_the_extracted_file_changed(shipped_root: Path,
                                                      make_ctx: MakeContext) -> None:
    (shipped_root / "models/problem/model-adapter/adapter_model.safetensors").write_bytes(b"x")

    assert distillation.adapter_traced(make_ctx(shipped_root)).status is Status.FAIL


def test_ggufs_pass_fail_and_skip(shipped_root: Path, make_ctx: MakeContext) -> None:
    q8 = shipped_root / "models/fm-activity-q8_0.gguf"
    assert distillation.gguf_traced(make_ctx(shipped_root)).status is Status.PASS

    q8.write_bytes(q8.read_bytes() + b"\x00")
    assert distillation.gguf_traced(make_ctx(shipped_root)).status is Status.FAIL

    q8.unlink()
    skipped = distillation.gguf_traced(make_ctx(shipped_root))
    assert skipped.status is Status.SKIP
    assert "models/fm-activity-q8_0.gguf" in skipped.how


def _with_rebuild(root: Path, outcome: str, *, stale: bool = False) -> None:
    data = manifest(root)
    data["rebuild"] = {"date": "2026-11-29", "results": [
        {"task": m["task"], "outcome": outcome,
         "steps": [{"step": "quantise",
                    "shipped_sha256": "old" if stale else m["chain"][-1]["sha256"]}]}
        for m in data["models"]]}
    save(root, data)


def test_rebuild_fails_until_one_is_recorded(shipped_root: Path, make_ctx: MakeContext) -> None:
    result = distillation.rebuild_reproduces(make_ctx(shipped_root))

    assert result.status is Status.FAIL
    assert "REBUILD_DIR" in result.how


def test_rebuild_passes_when_byte_identical(shipped_root: Path, make_ctx: MakeContext) -> None:
    _with_rebuild(shipped_root, "byte-identical")

    result = distillation.rebuild_reproduces(make_ctx(shipped_root))

    assert result.status is Status.PASS
    assert "activity byte-identical" in result.how


def test_rebuild_fails_on_other_weights_or_stale_files(shipped_root: Path,
                                                      make_ctx: MakeContext) -> None:
    _with_rebuild(shipped_root, "different tensor data")
    assert distillation.rebuild_reproduces(make_ctx(shipped_root)).status is Status.FAIL

    _with_rebuild(shipped_root, "byte-identical", stale=True)
    stale = distillation.rebuild_reproduces(make_ctx(shipped_root))
    assert stale.status is Status.FAIL
    assert "stale" in stale.how


def test_weights_differ_names_the_changed_tensors(shipped_root: Path,
                                                 make_ctx: MakeContext) -> None:
    result = distillation.weights_differ(make_ctx(shipped_root))

    assert result.status is Status.PASS
    assert "2 of 3 tensors differ (attn_q.weight, attn_v.weight)" in result.how
    assert "only the adapter's targets (q_proj, v_proj) changed" in result.how


def test_weights_fail_when_the_shipped_file_is_the_base(shipped_root: Path,
                                                       make_ctx: MakeContext) -> None:
    base = (shipped_root / BASE_GGUF).read_bytes()
    (shipped_root / "models/fm-problem-q8_0.gguf").write_bytes(base)

    assert distillation.weights_differ(make_ctx(shipped_root)).status is Status.FAIL


def test_weights_fail_with_the_reason_on_a_broken_file(shipped_root: Path,
                                                       make_ctx: MakeContext) -> None:
    (shipped_root / "models/fm-activity-q8_0.gguf").write_bytes(b"GGUF" + bytes(4))

    result = distillation.weights_differ(make_ctx(shipped_root))

    assert result.status is Status.FAIL
    assert "could not read the GGUF files" in result.how
    assert "version 0" in result.how


def test_weights_skip_without_the_base_model(shipped_root: Path, make_ctx: MakeContext) -> None:
    (shipped_root / BASE_GGUF).unlink()

    assert distillation.weights_differ(make_ctx(shipped_root)).status is Status.SKIP


def test_behaviour_reads_base_and_student(tmp_path: Path, metrics_file: Path,
                                         make_ctx: MakeContext) -> None:
    result = distillation.behaviour_differs(make_ctx(tmp_path, metrics=metrics_file))

    assert result.status is Status.PASS
    assert "activity accuracy base 0.300, student 0.600" in result.how


def test_behaviour_fails_without_metrics(tmp_path: Path, make_ctx: MakeContext) -> None:
    result = distillation.behaviour_differs(make_ctx(tmp_path))

    assert result.status is Status.FAIL
    assert "run make evaluate" in result.how


def test_behaviour_fails_when_student_equals_base(tmp_path: Path, metrics_file: Path,
                                                 make_ctx: MakeContext) -> None:
    data = json.loads(metrics_file.read_text())
    data["lift"]["problem"]["student"] = data["lift"]["problem"]["base"]
    metrics_file.write_text(json.dumps(data))

    assert distillation.behaviour_differs(
        make_ctx(tmp_path, metrics=metrics_file)).status is Status.FAIL
