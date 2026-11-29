"""Past incidents like a new problem entry, from the training-well reports only.

An incident is a whole crew event, a run of consecutive crew-flagged entries in one report (as in
pipeline.evaluation.problem_alerts.events), with the entries the same report logged after it up to
the next run: where the crews wrote what they did about it. Ranking: the Ask mix of TF-IDF over
character n-grams and BM25 over drilling word tokens of the event's text, plus a bonus when the
event's crew problem type is one the new entry's words point to (server.question). Only events with
a crew problem type are returned: a run the crew flagged without naming the trouble is often
routine work inside a longer stop.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import groupby

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from server.drilltext import tokens
from server.question import problem_types
from server.ranking import Bm25
from server.retrieval import ANALYZER, CHAR_SHARE, NGRAM_RANGE, normalised
from server.store import Entry, split_id

# What the crew did about a problem is logged right after it (Ask sends the next two); an incident
# is told on its own, so it gets one more.
RESOLUTION_ENTRIES = 3


# The lexical score is at most 1; this is added when the event's crew problem type is one the
# entry's words point to. Chosen on training wells only by pipeline.evaluation.incidents tune
# (2,043 crew-flagged queries, the same wellbore within three days left out): the top incident had
# the query's kind of trouble for a mean over kinds of 0.339 at 0, 0.385 at 0.25, 0.399 at 0.5 and
# 0.400 at 1.0, the largest bonus tried.
PROBLEM_TYPE_BONUS = 1.0


class NoIncidentsError(ValueError):
    """The training-well reports hold no crew-flagged event to index."""


@dataclass(frozen=True)
class Incident:
    report: str
    happened: tuple[Entry, ...]
    resolved: tuple[Entry, ...]

    @property
    def date(self) -> str:
        return self.happened[0].date

    @property
    def wellbore(self) -> str:
        return self.happened[0].wellbore

    @property
    def md_m(self) -> float | None:
        """Where the first entry of the event ended."""
        return self.happened[0].md_m

    @property
    def problem_types(self) -> frozenset[str]:
        return frozenset(e.problem_type for e in self.happened if e.problem_type)

    @property
    def text(self) -> str:
        return " ".join(e.text for e in self.happened)


def _by_report(entries: Iterable[Entry]) -> dict[str, list[Entry]]:
    reports: dict[str, list[Entry]] = defaultdict(list)
    for entry in entries:
        reports[split_id(entry.id)[0]].append(entry)
    return {report: sorted(rows, key=lambda e: split_id(e.id)[1])
            for report, rows in sorted(reports.items())}


def incidents(entries: Iterable[Entry]) -> list[Incident]:
    """Every event of every report, reports in name order and events in row order."""
    found: list[Incident] = []
    for report, rows in _by_report(entries).items():
        runs = [(flagged, tuple(run)) for flagged, run in groupby(rows, key=lambda e: e.problem)]
        for i, (flagged, run) in enumerate(runs):
            if flagged:
                after = runs[i + 1][1][:RESOLUTION_ENTRIES] if i + 1 < len(runs) else ()
                found.append(Incident(report, run, after))
    return found


def _same_text(text: str) -> str:
    return " ".join(text.casefold().split())


class IncidentIndex:
    """Read only once built, so searches need no lock."""

    def __init__(self, entries: Sequence[Entry],
                 problem_type_bonus: float = PROBLEM_TYPE_BONUS) -> None:
        self._incidents = incidents(entries)
        if not self._incidents:
            raise NoIncidentsError(f"no crew-flagged event in {len(entries)} report entries")
        self._bonus = problem_type_bonus
        texts = [incident.text for incident in self._incidents]
        self._vectorizer = TfidfVectorizer(analyzer=ANALYZER, ngram_range=NGRAM_RANGE,
                                           sublinear_tf=True)
        self._char = self._vectorizer.fit_transform(texts)
        self._bm25 = Bm25(tokens(text) for text in texts)
        self._reports = np.array([incident.report for incident in self._incidents])
        self._has_type = np.array([bool(incident.problem_types) for incident in self._incidents])
        self._reports_of_text: dict[str, set[str]] = defaultdict(set)
        for entry in entries:
            self._reports_of_text[_same_text(entry.text)].add(split_id(entry.id)[0])

    def search(self, text: str, k: int,
               skip: Callable[[Incident], bool] | None = None) -> list[Incident]:
        """At most k incidents with a crew problem type, best first, each sharing a word with the
        text. A report holding the text itself is left out: the query is one of its entries. skip
        leaves out more incidents, for scoring."""
        if k < 1:
            raise ValueError(f"k must be at least 1, got {k}")
        kinds = set(problem_types(text))
        typed = np.array([bool(kinds & incident.problem_types) for incident in self._incidents])
        bm25 = self._bm25.scores(tokens(text))
        char = (self._char @ self._vectorizer.transform([text]).T).toarray().ravel()
        own = list(self._reports_of_text.get(_same_text(text), ()))
        # The bonus only reorders incidents that share a word: a type the words merely mention
        # ("no injury") must not bring in an unrelated event.
        allowed = (bm25 > 0) & self._has_type & ~np.isin(self._reports, own)
        if skip is not None:
            allowed &= ~np.array([skip(incident) for incident in self._incidents])
        lexical = (CHAR_SHARE * normalised(np.where(allowed, char, 0.0))
                   + (1 - CHAR_SHARE) * normalised(np.where(allowed, bm25, 0.0)))
        scores = np.where(allowed, lexical + self._bonus * typed, 0.0)
        hits = np.flatnonzero(scores > 0)
        top = hits[np.argsort(-scores[hits], kind="stable")[:k]]
        return [self._incidents[i] for i in top]

    def similarity(self, text: str, incident: Incident) -> float:
        """The TF-IDF cosine between the text and the incident's entry most like it, from 0 to 1.
        Unlike the ranking score, which is scaled to the best incident found, it means the same
        for every text; pipeline.evaluation.incidents measures match gates with it."""
        query = self._vectorizer.transform([text]).T
        happened = self._vectorizer.transform([e.text for e in incident.happened])
        return min(1.0, float((happened @ query).toarray().max()))
