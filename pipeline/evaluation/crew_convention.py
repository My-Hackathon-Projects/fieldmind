"""How the crews label the entries that name a kick, stuck pipe, losses or overpull.

An entry mentions a term when server/safety.py's matcher finds it there: whole words after
lower-casing, drills and other senses of a word blanked, negations ignored, overpull only with
at least min_tonnes in the same clause and not when the entry sets or tests a tool. Counts are on
training-well entries, the rows the problem model learned from. The plain word counts (the
lower-cased comment contains the word anywhere, drills and kick-offs included) are kept next to
them because an earlier draft quoted them.
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

from pipeline.data.labels import OK
from pipeline.evaluation.classification import ratio
from server.safety import SafetyTerms, matched_terms

TERMS = ("overpull", "kick", "stuck pipe", "losses")
CATEGORIES = ("overpull", "well control", "stuck pipe", "losses")
PLAIN_WORDS = ("overpull", "kick")


@dataclass(frozen=True)
class CrewLabels:
    mention: str
    entries: int
    crew_ok: int
    ok_share: float


def crew_labels(mention: str, hits: Sequence[bool], labels: Sequence[str]) -> CrewLabels:
    entries = sum(hits)
    crew_ok = sum(hit and label == OK for hit, label in zip(hits, labels, strict=True))
    return CrewLabels(mention=mention, entries=entries, crew_ok=crew_ok,
                      ok_share=ratio(crew_ok, entries))


def term_categories(terms: SafetyTerms) -> dict[str, str]:
    return {term.name: term.category for term in (*terms.terms, terms.overpull.term)}


def crew_convention(comments: Sequence[str], labels: Sequence[str],
                    terms: SafetyTerms) -> dict[str, Any]:
    if len(comments) != len(labels):
        raise ValueError(f"{len(comments)} comments but {len(labels)} labels")
    found = [set(matched_terms(text, terms)) for text in comments]
    category = term_categories(terms)
    by_term = [crew_labels(name, [name in hits for hits in found], labels) for name in TERMS]
    by_category = [crew_labels(name, [any(category[t] == name for t in hits) for hits in found],
                               labels) for name in CATEGORIES]
    lowered = [text.lower() for text in comments]
    plain = [crew_labels(word, [word in text for text in lowered], labels)
             for word in PLAIN_WORDS]
    return {"entries": len(comments), "crew_ok": sum(label == OK for label in labels),
            "safety_terms": [asdict(c) for c in by_term],
            "safety_categories": [asdict(c) for c in by_category],
            "plain_words": [asdict(c) for c in plain]}
