"""Okapi BM25 over word tokens, with documents added one at a time."""

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence

import numpy as np

# The usual Okapi defaults (Robertson and Zaragoza, "The Probabilistic Relevance Framework",
# 2009): term frequency saturates around k1 and b scales the length normalisation.
K1 = 1.2
B = 0.75


class Bm25:
    def __init__(self, documents: Iterable[Sequence[str]]) -> None:
        self._postings: dict[str, list[int]] = defaultdict(list)
        self._counts: dict[str, list[int]] = defaultdict(list)
        self._lengths: list[int] = []
        for document in documents:
            self.add(document)

    def add(self, document: Sequence[str]) -> None:
        index = len(self._lengths)
        for term, count in Counter(document).items():
            self._postings[term].append(index)
            self._counts[term].append(count)
        self._lengths.append(len(document))

    def lengths(self) -> np.ndarray:
        return np.array(self._lengths, dtype=float)

    def scores(self, query: Sequence[str]) -> np.ndarray:
        """One score per document in the order added; 0 for documents sharing no query term."""
        lengths = self.lengths()
        out = np.zeros(len(lengths))
        if not len(lengths):
            return out
        norm = K1 * (1 - B + B * lengths / max(lengths.mean(), 1.0))
        for term in set(query):
            postings = self._postings.get(term)
            if not postings:
                continue
            frequency = len(postings)
            idf = math.log(1 + (len(lengths) - frequency + 0.5) / (frequency + 0.5))
            ids = np.array(postings)
            tf = np.array(self._counts[term], dtype=float)
            out[ids] += idf * tf * (K1 + 1) / (tf + norm[ids])
        return out
