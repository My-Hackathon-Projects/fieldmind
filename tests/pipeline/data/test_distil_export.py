import json
from pathlib import Path

import pandas as pd

from pipeline.data.distil_export import (
    ExportPlan,
    balanced_sample,
    export_task,
    message_row,
    message_text,
)


def frame(n_ok: int, n_problem: int, prefix: str) -> pd.DataFrame:
    labels = ["ok"] * n_ok + ["problem"] * n_problem
    return pd.DataFrame({"input": [f"{prefix} entry {i}" for i in range(len(labels))],
                         "problem": labels})


def test_message_row_is_one_user_and_one_assistant_turn() -> None:
    assert message_row("POOH to shoe", "ok") == {"messages": [
        {"role": "user", "content": "POOH to shoe"}, {"role": "assistant", "content": "ok"}]}


def test_message_text_accepts_objects_and_plain_text() -> None:
    assert message_text({"role": "assistant", "content": " ok "}) == "ok"
    assert message_text("problem") == "problem"
    assert message_text(None) == ""


def test_balanced_sample_caps_each_label() -> None:
    sample = balanced_sample(frame(50, 3, "t"), "problem", per_label=10, seed=7)
    assert sample["problem"].value_counts().to_dict() == {"ok": 10, "problem": 3}


def test_no_cap_keeps_every_row_in_its_natural_mix() -> None:
    sample = balanced_sample(frame(50, 3, "t"), "problem", per_label=None, seed=7)
    assert sample["problem"].value_counts().to_dict() == {"ok": 50, "problem": 3}


def test_export_writes_valid_jsonl_with_disjoint_train_and_test(tmp_path: Path) -> None:
    plan = ExportPlan(target="problem", seeds_per_label=5, real_rows_per_label=25, test_rows=12,
                      seed=7)
    counts = export_task(frame(30, 30, "train"), frame(20, 20, "test"), plan, tmp_path)
    assert counts == {"train": 10, "train_real": 50, "test": 12}
    rows = {name: [json.loads(line)
                   for line in (tmp_path / f"{name}.jsonl").read_text().splitlines()]
            for name in ("train", "test")}
    assert all(r["messages"][1]["content"] in {"ok", "problem"} for r in rows["train"])
    texts = {name: {r["messages"][0]["content"] for r in rows[name]} for name in rows}
    assert not texts["train"] & texts["test"]
