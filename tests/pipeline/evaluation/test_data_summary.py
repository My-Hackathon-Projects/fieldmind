import pandas as pd

from pipeline.evaluation.data_summary import data_summary


def test_counts_per_split_and_for_the_scored_rows() -> None:
    entries = pd.DataFrame({
        "split": ["train", "train", "test", "test", "test"],
        "doc": ["a", "a", "b", "c", "c"], "wellbore": ["W1", "W1", "W2", "W2 A", "W2 A"],
        "problem": ["ok", "problem", "ok", "problem", "ok"],
        "label": ["x", "y", "x", "x", "y"]})
    test = entries[entries["split"] == "test"].reset_index(drop=True)
    result = data_summary(entries, test, [0, 2])
    assert result["entries"] == {"train": 2, "test": 3, "scored": 2}
    assert result["reports"] == {"train": 1, "test": 2, "scored": 2}
    assert result["wellbores"]["test"] == ["W2", "W2 A"]
    assert result["problem_share"]["train"] == 0.5
    assert result["activity_labels"]["scored"] == {"x": 1, "y": 1}
