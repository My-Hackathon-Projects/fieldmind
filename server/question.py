"""What a spoken or typed question asks for: the wellbore, hole section, depth and dates it names,
and the crew problem types its words point at.
"""

import calendar
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

from pipeline.data.split import well_slot
from server.drilltext import SIZE, size_inches

# A depth named once ("at 3191 m") matches entries logged within this distance: an entry's depth
# is where the period ended, while the crew's text often names where it started.
DEPTH_TOLERANCE_M = 50.0
# The reports run from 1992 to 2016; a four-digit number outside this span is not a year.
FIRST_YEAR = 1990
LAST_YEAR = 2039
SECTION_WORDS = re.compile(r"\s*(?:hole|section)\b", re.IGNORECASE)
MONTHS = {name.lower(): number for names in (calendar.month_name, calendar.month_abbr)
          for number, name in enumerate(names) if name}
_MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
_YEAR = r"(?:19|20)\d\d"
DAY_DATE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH})\.?,?\s+({_YEAR})\b",
                      re.IGNORECASE)
MONTH_DATE = re.compile(rf"\b({_MONTH})\.?,?\s+({_YEAR})\b", re.IGNORECASE)
_UNIT = r"\s*(?:m|mmd|md|meters?|metres?|lpm|l/min|bar|psi|rpm|kg|t|mt|tonnes?|ft)\b"
YEAR = re.compile(rf"(?<![\d/.,-])({_YEAR})\b(?!{_UNIT})(?![.,]\d)", re.IGNORECASE)
_DEPTH = r"(\d{2,5}(?:[.,]\d+)?)"
_METRES = r"\s*(?:m|mmd|m md|meters?|metres?)\b"
DEPTH_RANGE = re.compile(rf"\b(?:from|between)\s+{_DEPTH}(?:{_METRES})?\s+(?:to|and)\s+"
                         rf"{_DEPTH}{_METRES}", re.IGNORECASE)
DEPTH_BELOW = re.compile(rf"\b(?:below|deeper than|beyond)\s+{_DEPTH}{_METRES}", re.IGNORECASE)
DEPTH_ABOVE = re.compile(rf"\b(?:above|shallower than)\s+{_DEPTH}{_METRES}", re.IGNORECASE)
DEPTH_AT = re.compile(rf"(?<![\d.,/-]){_DEPTH}{_METRES}", re.IGNORECASE)
WELLBORE_NAME = re.compile(r"NO (\d+)/(\d+)-(.+)")
F_WELL = re.compile(r"F-(\d+)(?: (\w+))?")

CIRCULATION_LOSS = "circulation loss"
MUD_LOSS = "mud loss"
STUCK = "stuck equipment"
EQUIPMENT_FAILURE = "equipment failure"
OPERATION_FAILED = "operation failed"
INJURY = "injury"
PROBLEM_TYPES = (
    (re.compile(r"\blos[et]\b.{0,20}\b(?:circulation|returns)\b|\bcirculation loss|\blosses\b"
                r"|\blosing (?:circulation|returns|mud)\b|\bno returns\b", re.IGNORECASE),
     (CIRCULATION_LOSS, MUD_LOSS)),
    (re.compile(r"\bmud (?:was |were )?lost\b|\blost mud\b|\bmud loss", re.IGNORECASE),
     (MUD_LOSS,)),
    (re.compile(r"\bstuck\b|\bpack(?:ed)?[ -]?off\b|\btight hole\b|\boverpull|\bfreed?\b"
                r"|\bjar(?:red|ring)?\b|\bfish", re.IGNORECASE), (STUCK,)),
    (re.compile(r"\bfail", re.IGNORECASE), (EQUIPMENT_FAILURE, OPERATION_FAILED)),
    (re.compile(r"\bfault|\bbroke|\bbreakdown|\brepair|\bleak|\bmalfunction|\balarm"
                r"|\bshut ?down|\bwashout|\bwashed out|\bdamage", re.IGNORECASE),
     (EQUIPMENT_FAILURE,)),
    (re.compile(r"\bcould(?: \w+){0,3} not\b|\bcouldn't\b|\bunable\b|\bnot able\b"
                r"|\bwent wrong\b|\bno go\b|\boff depth\b|\bdid not\b|\bwithout success\b",
                re.IGNORECASE), (OPERATION_FAILED,)),
    (re.compile(r"\binjur|\bincident\b|\bhurt\b|\baccident\b|\bfirst aid\b", re.IGNORECASE),
     (INJURY,)),
)
PROBLEM_WORDS = re.compile(r"\bproblems?\b|\bwrong\b|\bissues?\b|\btrouble|\bhappened\b"
                           r"|\bfix(?:ed)?\b", re.IGNORECASE)


@dataclass(frozen=True)
class Question:
    """text is the question without the wellbore and date it names, for lexical ranking."""

    question: str
    text: str
    wellbores: tuple[str, ...] = ()
    section_in: float | None = None
    depth_m: tuple[float, float] | None = None
    dates: tuple[str, str] | None = None
    problem_types: tuple[str, ...] = ()
    wants_problem: bool = False


def _wellbore_pattern(wellbore: str) -> re.Pattern[str]:
    """Tolerates "NO 15/9-F-14", "15/9-F-14", "F-14", "F14"; the 19 series needs "15/9-",
    because "19 A" alone could be a day or a count. Suffix letters must be capitals."""
    name = WELLBORE_NAME.fullmatch(wellbore)
    if name is None:
        return re.compile(rf"(?<![\w/]){re.escape(wellbore)}(?!\w)", re.IGNORECASE)
    quadrant, block, rest = name.groups()
    prefix = rf"(?:no\s*)?{quadrant}\s*/\s*{block}\s*-?\s*"
    f_well = F_WELL.fullmatch(rest)
    if f_well is not None:
        number, suffix = f_well.groups()
        body = rf"f\s*-?\s*{number}" + (rf"\s*-?\s*(?-i:{suffix})" if suffix else "")
        return re.compile(rf"(?<![\w/])(?:{prefix})?{body}(?!\w)", re.IGNORECASE)
    number, _, suffix = rest.partition(" ")
    body = re.escape(number) + (rf"\s*(?-i:{re.escape(suffix)})" if suffix else "")
    return re.compile(rf"(?<![\w/]){prefix}{body}(?!\w)", re.IGNORECASE)


def _named_wellbores(question: str,
                     wellbores: Sequence[str]) -> tuple[tuple[str, ...], list[tuple[int, int]]]:
    matches = sorted(((m.start(), m.end(), w) for w in wellbores
                      for m in _wellbore_pattern(w).finditer(question)),
                     key=lambda match: match[0] - match[1])
    kept: list[tuple[int, int, str]] = []
    for start, end, wellbore in matches:
        if all(end <= s or start >= e for s, e, _ in kept):
            kept.append((start, end, wellbore))
    named = {w for _, _, w in kept}
    # A wellbore named without a sidetrack letter stands for the well and its sidetracks.
    found = {w for w in wellbores
             if w in named or any(n == well_slot(n) and well_slot(w) == n for n in named)}
    return tuple(sorted(found)), [(s, e) for s, e, _ in kept]


def _month_end(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _dates(question: str) -> tuple[tuple[str, str] | None, list[tuple[int, int]]]:
    spans: list[tuple[int, int]] = []
    starts: list[str] = []
    ends: list[str] = []

    def free(match: re.Match[str]) -> bool:
        return all(match.end() <= s or match.start() >= e for s, e in spans)

    for match in DAY_DATE.finditer(question):
        year, month, day = int(match[3]), MONTHS[match[2].lower()], int(match[1])
        if FIRST_YEAR <= year <= LAST_YEAR and 1 <= day <= _month_end(year, month):
            starts.append(f"{year:04d}-{month:02d}-{day:02d}")
            ends.append(starts[-1])
            spans.append(match.span())
    for match in MONTH_DATE.finditer(question):
        year, month = int(match[2]), MONTHS[match[1].lower()]
        if free(match) and FIRST_YEAR <= year <= LAST_YEAR:
            starts.append(f"{year:04d}-{month:02d}-01")
            ends.append(f"{year:04d}-{month:02d}-{_month_end(year, month):02d}")
            spans.append(match.span())
    for match in YEAR.finditer(question):
        year = int(match[1])
        if free(match) and FIRST_YEAR <= year <= LAST_YEAR:
            starts.append(f"{year:04d}-01-01")
            ends.append(f"{year:04d}-12-31")
            spans.append(match.span())
    if not starts:
        return None, spans
    return (min(starts), max(ends)), spans


def _metres(value: str) -> float:
    return float(value.replace(",", "."))


def _depth(question: str) -> tuple[float, float] | None:
    if (match := DEPTH_RANGE.search(question)) is not None:
        low, high = sorted((_metres(match[1]), _metres(match[2])))
        return low - DEPTH_TOLERANCE_M, high + DEPTH_TOLERANCE_M
    if (match := DEPTH_BELOW.search(question)) is not None:
        return _metres(match[1]), math.inf
    if (match := DEPTH_ABOVE.search(question)) is not None:
        return 0.0, _metres(match[1])
    if (match := DEPTH_AT.search(question)) is not None:
        depth = _metres(match[1])
        return depth - DEPTH_TOLERANCE_M, depth + DEPTH_TOLERANCE_M
    return None


def _section(question: str) -> float | None:
    for match in SIZE.finditer(question):
        if SECTION_WORDS.match(question, match.end()):
            return size_inches(match)
    return None


def _without(text: str, spans: Sequence[tuple[int, int]]) -> str:
    kept = text
    for start, end in sorted(spans, reverse=True):
        kept = f"{kept[:start]} {kept[end:]}"
    return " ".join(kept.split())


def problem_types(text: str) -> tuple[str, ...]:
    """The crew problem types the words of a question or an entry point at, in PROBLEM_TYPES
    order."""
    return tuple(dict.fromkeys(
        kind for pattern, kinds in PROBLEM_TYPES if pattern.search(text) for kind in kinds))


def parse_question(question: str, wellbores: Sequence[str]) -> Question:
    """wellbores is the store's allow-list; only names on it become a filter."""
    named, wellbore_spans = _named_wellbores(question, wellbores)
    dates, date_spans = _dates(question)
    kinds = problem_types(question)
    return Question(question=question, text=_without(question, wellbore_spans + date_spans),
                    wellbores=named, section_in=_section(question), depth_m=_depth(question),
                    dates=dates, problem_types=kinds,
                    wants_problem=bool(kinds) or bool(PROBLEM_WORDS.search(question)))
