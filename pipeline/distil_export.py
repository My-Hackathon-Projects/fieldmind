"""Training and test files for distil labs: one chat per line, the answer is the label."""

import json
from pathlib import Path
from typing import Any

import pandas as pd


def message_row(text: str, answer: str) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": text},
                         {"role": "assistant", "content": answer}]}


def balanced_sample(df: pd.DataFrame, target: str, per_label: int | None,
                    seed: int) -> pd.DataFrame:
    """Up to per_label rows of each label; None keeps every row, shuffled."""
    if per_label is None:
        return df.sample(frac=1, random_state=seed).reset_index(drop=True)
    parts = [group.sample(min(len(group), per_label), random_state=seed)
             for _, group in df.groupby(target, sort=True)]
    return pd.concat(parts).reset_index(drop=True)


def write_jsonl(df: pd.DataFrame, target: str, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for text, answer in zip(df["input"], df[target], strict=True):
            f.write(json.dumps(message_row(text, answer), ensure_ascii=False) + "\n")
    return len(df)


def export_task(train: pd.DataFrame, test: pd.DataFrame, target: str, out_dir: Path,
                seeds_per_label: int, real_rows_per_label: int | None, test_rows: int,
                seed: int) -> dict[str, int]:
    """Seeds for synthetic generation, real labelled rows for training, and the locked test."""
    seeds = balanced_sample(train, target, seeds_per_label, seed)
    real = balanced_sample(train, target, real_rows_per_label, seed)
    locked = test.sample(min(len(test), test_rows), random_state=seed)
    return {
        "train": write_jsonl(seeds, target, out_dir / "train.jsonl"),
        "train_real": write_jsonl(real, target, out_dir / "train_real.jsonl"),
        "test": write_jsonl(locked, target, out_dir / "test.jsonl"),
    }
