"""Find logged entries similar to a new one, or that answer a question.

Similar entries: TF-IDF over character n-grams of the comment, plus a weighted match on the
crew's problem type, which comments rarely name ("lost circulation"). Questions add BM25 over
drilling word tokens of the comment and problem type, the wellbore, section, depth and dates the
question names, and a boost for problem entries when the question asks what went wrong.
"""

import logging
import threading
from collections.abc import Sequence

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from server.drilltext import sizes, tokens
from server.question import Question
from server.ranking import Bm25
from server.store import Entry, split_id

log = logging.getLogger(__name__)

# Measured on training wells only (an index without the validation slots F-5, F-7, F-9 and F-14,
# those slots as queries): the nearest neighbour shared the activity label 44.2% of the time with
# char_wb (2, 4), 44.3% with words (1, 1) and 42.9% with words (1, 2). The first two tie (exact
# McNemar p = 0.79), and character n-grams still score spellings the fitted vocabulary never saw.
ANALYZER = "char_wb"
NGRAM_RANGE = (2, 4)
# Measured on ten problem-type questions ("When did we lose circulation before?"): the share of the
# top 5 with the asked problem type was 0.02 on comments alone, 0.54 at weight 0.5, 0.62 at 0.6
# and 0.74 at 1.0, while ten routine questions kept 0.76, 0.74, 0.74 and 0.68 of their top 5 on
# topic. Writing the type into the comment instead ranked short entries such as "CONTINUED RIH."
# first, because the type then outweighs the rest of a short comment.
TYPE_WEIGHT = 0.6
# Chosen on 20 questions about training wells 15/9-19 ST2, F-5, F-7 and F-9, none of them in the
# answer-quality question set, over an index without the test wells. Character n-grams alone found
# an answering entry for 17 of 20 with 35% of sources relevant; these settings find 19 of 20 with
# 75% relevant and 3.2 sources a question. Boosting the asked problem type or activity label on top
# found no more and lowered relevance, as the problem type words are already in each entry's BM25
# text. A cut-off above half the best score started to lose answering entries.
CHAR_SHARE = 0.3
PROBLEM_BOOST = 0.5
SHORT_ENTRY_TOKENS = 6
SOURCE_CUTOFF = 0.5
# Filters dropped one at a time, least certain first, when together they leave no entry.
DEPTH, SECTION, DATES, WELLBORES = "depth", "section", "dates", "wellbores"
DROP_ORDER = (DEPTH, SECTION, DATES, WELLBORES)


def _words(entry: Entry) -> list[str]:
    return tokens(f"{entry.text} {entry.problem_type}")


def _depth(entry: Entry) -> float:
    return np.nan if entry.md_m is None else entry.md_m


def normalised(scores: np.ndarray) -> np.ndarray:
    top = scores.max(initial=0.0)
    return scores / top if top > 0 else scores


class Retriever:
    """Added entries are scored with the vocabulary and IDF weights fitted at start-up."""

    def __init__(self, entries: Sequence[Entry]) -> None:
        self._lock = threading.Lock()
        self._vectorizer = TfidfVectorizer(analyzer=ANALYZER, ngram_range=NGRAM_RANGE,
                                           sublinear_tf=True)
        self._entries = list(entries)
        texts = self._vectorizer.fit_transform(entry.text for entry in self._entries)
        types = self._vectorizer.transform(entry.problem_type for entry in self._entries)
        self._blocks = [(texts, types)]
        self._bm25 = Bm25(_words(entry) for entry in self._entries)
        self._doc_sizes: dict[str, set[float]] = {}
        for entry in self._entries:
            self._index_sizes(entry)
        self._columns()

    def _index_sizes(self, entry: Entry) -> None:
        self._doc_sizes.setdefault(split_id(entry.id)[0], set()).update(sizes(entry.text))

    def _columns(self) -> None:
        entries = self._entries
        self._wellbores = np.array([entry.wellbore for entry in entries])
        self._problems = np.array([entry.problem for entry in entries], dtype=bool)
        self._dates = np.array([entry.date for entry in entries])
        self._depths = np.array([_depth(entry) for entry in entries], dtype=float)
        self._docs = np.array([split_id(entry.id)[0] for entry in entries])

    def add(self, entry: Entry) -> None:
        block = (self._vectorizer.transform([entry.text]),
                 self._vectorizer.transform([entry.problem_type]))
        with self._lock:
            self._entries.append(entry)
            self._blocks.append(block)
            self._bm25.add(_words(entry))
            self._index_sizes(entry)
            self._wellbores = np.append(self._wellbores, entry.wellbore)
            self._problems = np.append(self._problems, entry.problem)
            self._dates = np.append(self._dates, entry.date)
            self._depths = np.append(self._depths, _depth(entry))
            self._docs = np.append(self._docs, split_id(entry.id)[0])

    def _char_scores(self, text: str) -> np.ndarray:
        query = self._vectorizer.transform([text]).T
        return np.concatenate([(texts @ query).toarray().ravel()
                               + TYPE_WEIGHT * (types @ query).toarray().ravel()
                               for texts, types in self._blocks])

    def _top(self, scores: np.ndarray, k: int) -> list[tuple[Entry, float]]:
        hits = np.flatnonzero(scores > 0)
        top = hits[np.argsort(-scores[hits], kind="stable")[:k]]
        return [(self._entries[i], float(scores[i])) for i in top]

    def similar(self, text: str, k: int,
                wellbore: str | None = None) -> list[tuple[Entry, float]]:
        if k < 1:
            raise ValueError(f"k must be at least 1, got {k}")
        with self._lock:
            scores = self._char_scores(text)
            if wellbore is not None:
                scores[self._wellbores != wellbore] = 0.0
            return self._top(scores, k)

    def _filters(self, question: Question) -> dict[str, np.ndarray]:
        masks: dict[str, np.ndarray] = {}
        if question.depth_m is not None:
            low, high = question.depth_m
            masks[DEPTH] = (self._depths >= low) & (self._depths <= high)
        if question.section_in is not None:
            docs = [doc for doc, found in self._doc_sizes.items() if question.section_in in found]
            masks[SECTION] = np.isin(self._docs, docs)
        if question.dates is not None:
            start, end = question.dates
            masks[DATES] = (self._dates >= start) & (self._dates <= end)
        if question.wellbores:
            masks[WELLBORES] = np.isin(self._wellbores, question.wellbores)
        return masks

    def _candidates(self, question: Question, matched: np.ndarray) -> np.ndarray:
        """Entries that pass every filter the question names, dropping filters that together
        leave no matching entry; each dropped filter is logged."""
        masks = self._filters(question)
        while True:
            allowed: np.ndarray = np.logical_and.reduce([matched, *masks.values()])
            if allowed.any() or not masks:
                return allowed
            dropped = next(name for name in DROP_ORDER if name in masks)
            del masks[dropped]
            log.warning("ask filter dropped: no entry matched the question's %s", dropped,
                        extra={"filter": dropped})

    def ask(self, question: Question, k: int, wellbore: str | None = None,
            cutoff: float = SOURCE_CUTOFF) -> list[tuple[Entry, float]]:
        """At most k entries for the question, best first; entries scoring under cutoff times
        the best are left out. wellbore is the caller's filter and is never dropped."""
        if k < 1:
            raise ValueError(f"k must be at least 1, got {k}")
        query = tokens(question.text)
        with self._lock:
            char = self._char_scores(question.text)
            bm25 = self._bm25.scores(query)
            # Character n-grams give almost every entry some score; a source shares a word.
            matched = bm25 > 0
            if wellbore is not None:
                matched &= self._wellbores == wellbore
            allowed = self._candidates(question, matched)
            base = (CHAR_SHARE * normalised(np.where(allowed, char, 0.0))
                    + (1 - CHAR_SHARE) * normalised(np.where(allowed, bm25, 0.0)))
            boost = 1 + PROBLEM_BOOST * (question.wants_problem & self._problems)
            short = np.minimum(1.0, self._bm25.lengths() / SHORT_ENTRY_TOKENS)
            scores = base * boost * short
            hits = self._top(scores, k)
        if not hits:
            return hits
        floor = cutoff * hits[0][1]
        return [(entry, score) for entry, score in hits if score >= floor]
