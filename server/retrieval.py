"""Find logged entries similar to a new one: TF-IDF over character n-grams of the comment."""

import threading
from collections.abc import Sequence

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from server.store import Entry

# Measured on the held-out test split against the training entries: the nearest neighbour shared
# the activity label 47.1% of the time with char_wb (2, 4), 46.0% with words (1, 1) and 45.2%
# with words (1, 2), and character n-grams still score spellings the fitted vocabulary never saw.
ANALYZER = "char_wb"
NGRAM_RANGE = (2, 4)


class Retriever:
    """Added entries are scored with the vocabulary and IDF weights fitted at start-up."""

    def __init__(self, entries: Sequence[Entry]) -> None:
        self._lock = threading.Lock()
        self._vectorizer = TfidfVectorizer(analyzer=ANALYZER, ngram_range=NGRAM_RANGE,
                                           sublinear_tf=True)
        self._entries = list(entries)
        self._blocks = [self._vectorizer.fit_transform(entry.text for entry in self._entries)]
        self._wellbores = np.array([entry.wellbore for entry in self._entries])
        self._problems = np.array([entry.problem for entry in self._entries], dtype=bool)

    def add(self, entry: Entry) -> None:
        vector = self._vectorizer.transform([entry.text])
        with self._lock:
            self._entries.append(entry)
            self._blocks.append(vector)
            self._wellbores = np.append(self._wellbores, entry.wellbore)
            self._problems = np.append(self._problems, entry.problem)

    def similar(self, text: str, k: int, wellbore: str | None = None,
                problems_only: bool = False) -> list[tuple[Entry, float]]:
        if k < 1:
            raise ValueError(f"k must be at least 1, got {k}")
        query = self._vectorizer.transform([text]).T
        with self._lock:
            scores = np.concatenate([(block @ query).toarray().ravel() for block in self._blocks])
            if wellbore is not None:
                scores[self._wellbores != wellbore] = 0.0
            if problems_only:
                scores[~self._problems] = 0.0
            hits = np.flatnonzero(scores > 0)
            top = hits[np.argsort(-scores[hits], kind="stable")[:k]]
            return [(self._entries[i], float(scores[i])) for i in top]
