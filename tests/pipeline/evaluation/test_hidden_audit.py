from typing import Any

import pandas as pd
import pytest

from pipeline.evaluation.hidden_audit import (
    agreement,
    audit,
    blind_entries,
    check_same_sample,
    cohen_kappa,
    share,
)
from pipeline.evaluation.hidden_problems import SEED

REAL, NOT, UNCLEAR = "real problem", "not a problem", "unclear"


def _verdicts(pairs: list[tuple[int, str]]) -> list[dict[str, Any]]:
    return [{"position": p, "verdict": v, "reason": f"reason {p}"} for p, v in pairs]


def test_the_audit_must_hold_the_seeded_sample_of_the_earlier_file() -> None:
    earlier = {"seed": SEED, "entries": [{"position": 7}, {"position": 3}]}
    check_same_sample([3, 7], earlier)
    with pytest.raises(ValueError, match="not the sample"):
        check_same_sample([3, 8], earlier)
    with pytest.raises(ValueError, match="not the sample"):
        check_same_sample([3, 7], {**earlier, "seed": SEED + 1})


def test_blind_entries_carry_the_text_but_no_score_or_verdict() -> None:
    frame = pd.DataFrame({"position": [5, 9], "doc": ["r1", "r2"], "t_start": ["t1", "t2"],
                          "input": ["a", "b"], "p_problem": [0.9, 0.1], "verdict": [REAL, NOT]})
    assert blind_entries(frame, [9]) == [
        {"position": 9, "report": "r2", "t_start": "t2", "input": "b"}]


def test_share_gives_the_wilson_interval() -> None:
    result = share(25, 50)
    assert result["share"] == 0.5
    assert result["ci95_wilson"] == [0.366, 0.634]


def test_kappa_is_one_for_identical_and_zero_for_chance_agreement() -> None:
    assert cohen_kappa([REAL, NOT, UNCLEAR], [REAL, NOT, UNCLEAR]) == 1
    assert cohen_kappa([REAL, REAL, NOT, NOT], [REAL, NOT, REAL, NOT]) == 0
    assert cohen_kappa([REAL, REAL, REAL, NOT], [REAL, REAL, NOT, NOT]) == pytest.approx(0.5)
    with pytest.raises(ValueError, match="undefined"):
        cohen_kappa([REAL, REAL], [REAL, REAL])
    with pytest.raises(ValueError, match="equal"):
        cohen_kappa([REAL], [REAL, NOT])


def test_agreement_lists_pairs_and_disagreements() -> None:
    result = agreement({1: REAL, 2: NOT, 3: UNCLEAR}, {1: REAL, 2: REAL, 3: UNCLEAR})
    assert result["identical"]["count"] == 2
    assert result["disagreements"] == [2]
    assert {"this_audit": NOT, "earlier": REAL, "count": 1} in (
        result["pairs_this_audit_then_earlier"])
    with pytest.raises(ValueError, match="different positions"):
        agreement({1: REAL}, {2: REAL})


def test_audit_counts_the_verdicts_and_bounds_real_with_unclear() -> None:
    mine = {"entries": _verdicts([(4, REAL), (2, UNCLEAR), (6, NOT), (8, REAL)])}
    earlier = {"seed": SEED, "population": 9, "judge": "earlier",
               "entries": _verdicts([(2, REAL), (4, REAL), (6, NOT), (8, NOT)])}
    result = audit(mine, earlier, [2, 4, 6, 8], population=9)
    assert result["counts"] == {REAL: 2, NOT: 1, UNCLEAR: 1}
    assert result["real_problem"]["count"] == 2
    assert result["real_or_unclear_upper_bound"]["count"] == 3
    assert [e["position"] for e in result["entries"]] == [2, 4, 6, 8]
    assert result["agreement_with_earlier"]["disagreements"] == [2, 8]


def test_audit_refuses_another_sample_or_a_missing_reason() -> None:
    earlier = {"seed": SEED, "population": 9, "judge": "earlier",
               "entries": _verdicts([(2, REAL), (4, REAL)])}
    with pytest.raises(ValueError, match="audit verdicts does not hold the seeded sample"):
        audit({"entries": _verdicts([(2, REAL), (5, REAL)])}, earlier, [2, 4], population=9)
    unexplained = {"entries": [{"position": 2, "verdict": REAL, "reason": " "},
                               {"position": 4, "verdict": REAL, "reason": "ok"}]}
    with pytest.raises(ValueError, match="no reason"):
        audit(unexplained, earlier, [2, 4], population=9)
