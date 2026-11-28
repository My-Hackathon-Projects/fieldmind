import hashlib
import json
from pathlib import Path

import pandas as pd

from pipeline.config import PrepareConfig
from pipeline.data import prepare
from pipeline.data.split import well_slot
from pipeline.evaluation import baseline_report

OUTPUTS = ["data/activities.parquet", "data/train.csv", "data/test.csv", "data/labels.json",
           "distil/activity/train.jsonl", "distil/activity/test.jsonl",
           "distil/activity/train_real.jsonl", "distil/problem/train_real.jsonl",
           "distil/problem/train.jsonl", "distil/problem/test.jsonl"]


def config(raw_dir: Path, out: Path) -> PrepareConfig:
    return PrepareConfig(raw_dir=raw_dir, data_dir=out / "data", distil_dir=out / "distil",
                         top_k_codes=3, min_test_rows_per_label=1,
                         activity_seeds_per_label=4, problem_seeds_per_label=4,
                         activity_real_rows_per_label=8, problem_real_rows_per_label=8,
                         distil_test_rows=6)


def digests(out: Path) -> dict[str, str]:
    return {name: hashlib.sha256((out / name).read_bytes()).hexdigest() for name in OUTPUTS}


def test_prepare_writes_every_output_with_a_clean_split(raw_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    prepare.main(config(raw_dir, out))
    assert all((out / name).exists() for name in OUTPUTS)

    df = pd.read_parquet(out / "data" / "activities.parquet")
    slots = df.assign(slot=df["well"].map(well_slot)).groupby("slot")["split"].nunique()
    assert (slots == 1).all()
    train, test = df[df["split"] == "train"], df[df["split"] == "test"]
    assert not set(train["comment"].str.lower()) & set(test["comment"].str.lower())

    labels = json.loads((out / "data" / "labels.json").read_text())
    assert labels["labels"][-1] == "other"
    assert labels["test_well_slots"] == ["NO 1/1-C"]


def test_prepare_is_deterministic(raw_dir: Path, tmp_path: Path) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    prepare.main(config(raw_dir, first))
    prepare.main(config(raw_dir, second))
    assert digests(first) == digests(second)


def test_baseline_report_writes_scores_for_both_tasks(raw_dir: Path, tmp_path: Path) -> None:
    cfg = config(raw_dir, tmp_path / "out")
    prepare.main(cfg)
    baseline_report.main(cfg)
    results = json.loads((cfg.data_dir / "baselines.json").read_text())
    assert set(results) == {"activity", "problem"}
    assert {"keyword", "majority", "tfidf"} <= set(results["problem"])
    assert 0.0 <= results["activity"]["tfidf"]["macro_f1"] <= 1.0
