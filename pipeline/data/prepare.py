"""Build every dataset FieldMind needs from the raw Volve reports.

Run: python -m pipeline.data.prepare   (or: make data)
Writes data/activities.parquet, data/train.csv, data/test.csv, data/labels.json,
distil/activity/{train,test}.jsonl and distil/problem/{train,test}.jsonl.
"""

import json

import pandas as pd

from pipeline.config import ACTIVITIES_NAME, LABELS_NAME, TARGET_COLUMN, TASKS, PrepareConfig
from pipeline.data.clean import clean_entries
from pipeline.data.context import add_model_inputs
from pipeline.data.distil_export import ExportPlan, export_task
from pipeline.data.labels import (
    activity_labels,
    choose_activity_labels,
    label_list,
    low_test_support,
    problem_labels,
)
from pipeline.data.load import explode_activities, read_reports
from pipeline.data.split import TEST, TRAIN, assign_split, holdout_slots, remove_leaks

CSV_COLUMNS = ["comment", "input", "label", "problem", "wellbore", "date"]


def build_entries(cfg: PrepareConfig) -> tuple[pd.DataFrame, dict[str, str], list[str]]:
    reports = read_reports(cfg.raw_dir)
    entries = explode_activities(reports)
    print(f"reports={len(reports)} entries={len(entries)}")
    df = clean_entries(entries, cfg.min_comment_chars, cfg.max_entry_hours)
    df["problem"] = problem_labels(df["state"], df["state_detail"])
    df["input"] = add_model_inputs(df, cfg.context_entries)
    held_out = holdout_slots(df, cfg.test_fraction)
    df["split"] = assign_split(df, held_out)
    df = remove_leaks(df)
    mapping = choose_activity_labels(df.loc[df["split"] == TRAIN, "code_raw"], cfg.top_k_codes)
    df["label"] = activity_labels(df["code_raw"], mapping)
    return df, mapping, held_out


def export_plans(cfg: PrepareConfig) -> dict[str, ExportPlan]:
    seeds = {"activity": cfg.activity_seeds_per_label, "problem": cfg.problem_seeds_per_label}
    real = {"activity": cfg.activity_real_rows_per_label,
            "problem": cfg.problem_real_rows_per_label}
    return {task: ExportPlan(TARGET_COLUMN[task], seeds[task], real[task], cfg.distil_test_rows,
                             cfg.seed) for task in TASKS}


def report(df: pd.DataFrame, held_out: list[str]) -> None:
    print("test well slots:", held_out)
    print(df["split"].value_counts().to_string())
    print(pd.crosstab(df["state"].fillna("NA"), df["state_detail"].fillna("NA")).to_string())
    print(pd.crosstab(df["problem"], df["split"], normalize="columns").round(3).to_string())
    print(pd.crosstab(df["label"], df["split"]).to_string())


def main(cfg: PrepareConfig | None = None) -> None:
    cfg = cfg or PrepareConfig()
    df, mapping, held_out = build_entries(cfg)
    report(df, held_out)

    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    df.to_parquet(cfg.data_dir / ACTIVITIES_NAME, index=False)
    train, test = df[df["split"] == TRAIN], df[df["split"] == TEST]
    train[CSV_COLUMNS].to_csv(cfg.data_dir / "train.csv", index=False)
    test[CSV_COLUMNS].to_csv(cfg.data_dir / "test.csv", index=False)
    labels = label_list(mapping)
    thin = low_test_support(test["label"], labels, cfg.min_test_rows_per_label)
    if thin:
        print(f"labels with fewer than {cfg.min_test_rows_per_label} test rows "
              f"(scores are noisy): {thin}")
    meta = {"labels": labels, "code_to_label": mapping, "test_well_slots": held_out,
            "low_test_support": thin}
    (cfg.data_dir / LABELS_NAME).write_text(json.dumps(meta, indent=2) + "\n")

    for task, plan in export_plans(cfg).items():
        counts = export_task(train, test, plan, cfg.distil_dir / task)
        print(f"distil/{task}: {counts}")


if __name__ == "__main__":
    main()
