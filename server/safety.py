"""The problem decision: the problem model's probability against a threshold, or a safety term.

The problem model learned the Volve crews' convention, which flags mostly equipment trouble, so it
calls plain kicks, stuck pipe and losses ok. A curated term list catches those whatever the
convention. web/js/ondevice.js ports the matcher; both read the same JSON files, and a test runs
the same cases through both.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SERVER_DIR = Path(__file__).resolve().parent
SAFETY_TERMS_FILE = SERVER_DIR / "safety_terms.json"
THRESHOLD_FILE = SERVER_DIR / "problem_threshold.json"
MODEL_REASON = "crew-convention model"
SAFETY_REASON = "safety term"
# The same pattern in web/js/ondevice.js: a number (decimal point or comma), a word, or a mark
# that ends a clause. ASCII classes only, so Python and JavaScript split text identically.
TOKEN = re.compile(r"([0-9]+(?:[.,][0-9]+)?)|([a-z]+)|([.;!?,\n])")
BLANK = ""

Phrase = tuple[str, ...]


@dataclass(frozen=True)
class Term:
    name: str
    category: str
    phrases: tuple[Phrase, ...]
    unless: frozenset[str]


@dataclass(frozen=True)
class Overpull:
    term: Term
    units: frozenset[str]
    min_tonnes: float


@dataclass(frozen=True)
class SafetyTerms:
    before: frozenset[str]
    after: frozenset[str]
    window: int
    ignored: tuple[Phrase, ...]
    terms: tuple[Term, ...]
    overpull: Overpull


@dataclass(frozen=True)
class ProblemRules:
    threshold: float
    terms: SafetyTerms
    terms_source: dict[str, Any]


@dataclass(frozen=True)
class ProblemDecision:
    problem: bool
    confidence: float
    reasons: list[str]
    terms: list[str]


def clauses(text: str) -> list[list[str]]:
    """Lower-cased word and number tokens, split into clauses at . , ; ! ? and new lines."""
    result: list[list[str]] = [[]]
    for match in TOKEN.finditer(text.lower()):
        number, word, mark = match.groups()
        if mark is not None:
            if result[-1]:
                result.append([])
        else:
            result[-1].append(number or word)
    return [clause for clause in result if clause]


def _phrase(text: str) -> Phrase:
    tokens = tuple(token for clause in clauses(text) for token in clause)
    if not tokens:
        raise ValueError(f"safety phrase {text!r} has no words")
    return tokens


def _term(item: dict[str, Any]) -> Term:
    return Term(str(item["name"]), str(item["category"]),
                tuple(_phrase(text) for text in item["phrases"]),
                frozenset(item.get("unless", [])))


def parse_terms(data: dict[str, Any]) -> SafetyTerms:
    negation, overpull = data["negation"], data["overpull"]
    return SafetyTerms(
        before=frozenset(negation["before"]), after=frozenset(negation["after"]),
        window=int(negation["window"]),
        ignored=tuple(_phrase(text) for text in data["ignored"]),
        terms=tuple(_term(item) for item in data["terms"]),
        overpull=Overpull(_term(overpull), frozenset(overpull["units"]),
                          float(overpull["min_tonnes"])))


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path} must hold a JSON object")
    return data


def _parsed(data: dict[str, Any], path: Path) -> SafetyTerms:
    try:
        return parse_terms(data)
    except (KeyError, TypeError) as error:
        raise ValueError(f"{path} is missing {error}") from error


def load_terms(path: Path = SAFETY_TERMS_FILE) -> SafetyTerms:
    return _parsed(read_json(path), path)


def load_threshold(path: Path = THRESHOLD_FILE) -> float:
    threshold = read_json(path).get("threshold")
    if not isinstance(threshold, int | float) or not 0 < threshold <= 1:
        raise ValueError(f"{path} must give a threshold above 0 and at most 1, got {threshold!r}")
    return float(threshold)


def load_rules() -> ProblemRules:
    """The threshold and the terms, with the term file as written for the phone to parse."""
    source = read_json(SAFETY_TERMS_FILE)
    return ProblemRules(load_threshold(), _parsed(source, SAFETY_TERMS_FILE), source)


def _starts(clause: Sequence[str], phrase: Phrase) -> list[int]:
    size = len(phrase)
    return [i for i in range(len(clause) - size + 1) if tuple(clause[i:i + size]) == phrase]


def _blank_ignored(clause: list[str], ignored: Sequence[Phrase]) -> list[str]:
    blanked = list(clause)
    for phrase in ignored:
        for start in _starts(blanked, phrase):
            blanked[start:start + len(phrase)] = [BLANK] * len(phrase)
    return blanked


def _negated(clause: Sequence[str], start: int, size: int, terms: SafetyTerms) -> bool:
    ahead = clause[max(0, start - terms.window):start]
    behind = clause[start + size:start + size + terms.window]
    return any(t in terms.before for t in ahead) or any(t in terms.after for t in behind)


def _hits(clause: Sequence[str], term: Term, terms: SafetyTerms) -> list[int]:
    return [start for phrase in term.phrases for start in _starts(clause, phrase)
            if not _negated(clause, start, len(phrase), terms)]


def _tonnes(clause: Sequence[str], units: frozenset[str]) -> float:
    return max((float(clause[i].replace(",", ".")) for i in range(len(clause) - 1)
                if clause[i][:1].isdigit() and clause[i + 1] in units), default=0.0)


def matched_terms(text: str, terms: SafetyTerms) -> list[str]:
    """Names of the safety terms in the text, each once, in the order they first appear."""
    first: dict[str, tuple[int, int, int]] = {}
    overpull = terms.overpull
    split = clauses(text)
    words = {token for clause in split for token in clause}
    for c, raw in enumerate(split):
        clause = _blank_ignored(raw, terms.ignored)
        found = [(term, _hits(clause, term, terms)) for term in terms.terms]
        if _tonnes(clause, overpull.units) >= overpull.min_tonnes:
            found.append((overpull.term, _hits(clause, overpull.term, terms)))
        for order, (term, starts) in enumerate(found):
            if starts and term.name not in first and not term.unless & words:
                first[term.name] = (c, min(starts), order)
    return sorted(first, key=first.__getitem__)


def decide(probability: float, text: str, rules: ProblemRules) -> ProblemDecision:
    found = matched_terms(text, rules.terms)
    reasons = ([MODEL_REASON] if probability >= rules.threshold else []) + (
        [SAFETY_REASON] if found else [])
    return ProblemDecision(problem=bool(reasons), confidence=probability, reasons=reasons,
                           terms=found)
