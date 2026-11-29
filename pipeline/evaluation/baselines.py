"""Non-LLM baselines: keyword rules, majority class and TF-IDF with logistic regression."""

import re
from collections import Counter
from collections.abc import Sequence

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

from pipeline.config import TARGET_COLUMN
from pipeline.data.labels import OK, PROBLEM

# The heuristic used in prior Volve work: words crews use when something goes wrong.
PROBLEM_WORDS = re.compile(
    r"overpull|stuck|pack.?off|losses|lost circ|kick|influx|gain|fail|broke|leak|"
    r"repair|wait on|w\.o\.|fish|twist.?off|washout|tight",
    re.IGNORECASE,
)
TFIDF_MAX_ITER = 2000


def keyword_problem(texts: Sequence[str]) -> list[str]:
    return [PROBLEM if PROBLEM_WORDS.search(t) else OK for t in texts]


def majority(train_labels: Sequence[str], n: int) -> list[str]:
    """The most common train label; ties go to the label seen first, so runs are repeatable."""
    [(most_common, _count)] = Counter(train_labels).most_common(1)
    return [most_common] * n


def tfidf_predict(train_texts: Sequence[str], train_labels: Sequence[str],
                  test_texts: Sequence[str]) -> list[str]:
    model = make_pipeline(
        TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True),
        LogisticRegression(max_iter=TFIDF_MAX_ITER, class_weight="balanced"),
    ).fit(list(train_texts), list(train_labels))
    return [str(p) for p in model.predict(list(test_texts))]


def baseline_predictions(train: pd.DataFrame, test: pd.DataFrame,
                         task: str) -> dict[str, list[str]]:
    """Every baseline's labels for the test rows, in test order, learnt from train only."""
    target = TARGET_COLUMN[task]
    result = {"tfidf": tfidf_predict(list(train["input"]), list(train[target]),
                                     list(test["input"])),
              "majority": majority(list(train[target]), len(test))}
    if task == PROBLEM:
        result["keyword"] = keyword_problem(list(test["comment"]))
    return result
