from typing import Any

import pandas as pd
import pytest

from pipeline.evaluation.hidden_problems import flagged_ok, sample, summary


def test_flagged_ok_are_crew_ok_entries_flagged_by_the_model_or_a_term() -> None:
    frame = pd.DataFrame({"position": [0, 1, 2, 3], "gold": [False, False, True, False],
                          "p_problem": [0.3, 0.1, 0.9, 0.1], "safety": [False, True, False, False]})
    assert flagged_ok(frame, threshold=0.25) == [0, 1]


def test_the_sample_is_seeded_sorted_and_never_larger_than_the_population() -> None:
    first, second = sample(list(range(100)), 5, seed=1), sample(list(range(100)), 5, seed=1)
    assert first == second == sorted(first)
    assert len(set(first)) == 5
    with pytest.raises(ValueError, match="only 3"):
        sample([1, 2, 3], 5)


def test_summary_counts_verdicts_and_checks_the_file_holds_the_sample() -> None:
    verdicts: dict[str, Any] = {"seed": 1, "population": 9, "judge": "a model", "entries": [
        {"position": 4, "verdict": "real problem"}, {"position": 2, "verdict": "unclear"}]}
    result = summary(verdicts, [2, 4])
    assert result["counts"] == {"real problem": 1, "not a problem": 0, "unclear": 1}
    with pytest.raises(ValueError, match="seeded sample"):
        summary(verdicts, [2, 5])
    verdicts["entries"][0]["verdict"] = "maybe"
    with pytest.raises(ValueError, match="outside"):
        summary(verdicts, [2, 4])
