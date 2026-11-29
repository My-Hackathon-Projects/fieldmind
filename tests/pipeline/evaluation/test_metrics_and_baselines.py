import pytest
from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score

from pipeline.evaluation.baselines import keyword_problem, majority, tfidf_predict
from pipeline.evaluation.metrics import scores


def test_scores_match_hand_computed_values() -> None:
    y_true = ["problem", "problem", "ok", "ok"]
    y_pred = ["problem", "ok", "problem", "ok"]
    result = scores(y_true, y_pred, positive="problem")
    assert result["accuracy"] == 0.5
    assert result["precision"] == 0.5
    assert result["recall"] == 0.5
    assert result["f1"] == 0.5
    assert result["macro_f1"] == 0.5
    assert "f1" not in scores(y_true, y_pred)


@pytest.mark.parametrize(("gold", "pred"), [([], []), (["a", "b", "a"], ["a"])])
def test_no_labels_or_a_length_mismatch_is_refused(gold: list[str], pred: list[str]) -> None:
    with pytest.raises(ValueError, match="same, non-zero length"):
        scores(gold, pred)


def test_prose_answers_count_as_wrong_without_adding_classes() -> None:
    y_true = ["problem", "ok", "ok", "ok"]
    y_pred = ["problem", "ok", "The entry describes routine work", "ok"]
    result = scores(y_true, y_pred, positive="problem")
    assert result["accuracy"] == 0.75
    assert result["f1"] == 1.0
    assert result["macro_f1"] == round((1.0 + 0.8) / 2, 4)


def test_scores_agree_with_scikit_learn_on_the_positive_class_and_the_gold_labels() -> None:
    y_true = ["problem", "ok", "ok", "problem", "ok", "problem"]
    y_pred = ["problem", "problem", "ok", "ok", "prose", "problem"]
    result = scores(y_true, y_pred, positive="problem")
    only = ["problem"]
    assert result["accuracy"] == round(accuracy_score(y_true, y_pred), 4)
    assert result["macro_f1"] == round(f1_score(y_true, y_pred, labels=["ok", "problem"],
                                                average="macro", zero_division=0), 4)
    assert result["f1"] == round(f1_score(y_true, y_pred, labels=only, average="micro"), 4)
    assert result["precision"] == round(precision_score(y_true, y_pred, labels=only,
                                                        average="micro"), 4)
    assert result["recall"] == round(recall_score(y_true, y_pred, labels=only, average="micro"), 4)


@pytest.mark.parametrize(("text", "expected"), [
    ("Overpull 25 t at 2840 m, worked pipe free", "problem"),
    ("Pack-off while circulating", "problem"),
    ("Wait on weather, heave above limit", "problem"),
    ("POOH to shoe, flow check ok", "ok"),
    ("Drilled 12 1/4 in hole to 2900 m", "ok"),
])
def test_keyword_rules(text: str, expected: str) -> None:
    assert keyword_problem([text]) == [expected]


def test_majority_predicts_the_most_common_train_label() -> None:
    assert majority(["a", "b", "b"], 2) == ["b", "b"]


def test_majority_tie_goes_to_the_first_seen_label() -> None:
    assert majority(["x", "y", "y", "x"], 1) == ["x"]
    assert majority(["y", "x", "x", "y"], 1) == ["y"]


def test_tfidf_learns_a_separable_toy_task() -> None:
    train = ["trip out of hole", "trip in hole", "run in hole trip",
             "drill ahead rotate", "drilled ahead slide", "drill new hole"] * 3
    labels = ["trip", "trip", "trip", "drill", "drill", "drill"] * 3
    assert tfidf_predict(train, labels, ["trip out", "drill ahead"]) == ["trip", "drill"]
