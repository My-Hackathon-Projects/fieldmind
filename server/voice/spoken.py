"""Drilling text rewritten as the words a driller says, before it is spoken.

Phonon reads "sg" as "seconds", inch fractions as separate numbers and slashed shorthand letter by
letter, so answers copied from the reports are rewritten first. Shorthand expansions come from the
glossary.
"""

import re
from collections.abc import Mapping
from functools import cache

from pipeline.config import GLOSSARY_FILE
from server.prompts import GlossaryTerm, read_glossary

# Drillers say these in full; other glossary terms, such as BOP or MWD, are said letter by letter.
SPOKEN_IN_FULL = ("POOH", "POH", "RIH", "TIH", "M/U", "P/U", "L/D", "L/O", "R/U", "R/D", "R/B",
                  "B/O", "B/U", "WOB", "ECD", "BHA", "WOW", "SG", "LPM", "MD", "w/")
NOT_IN_GLOSSARY = {"circ": "circulate", "TOC": "top of cement"}

ONES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
        "nineteen")
TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
TEN = 10
HUNDRED = 100
FRACTION_NAMES = {2: "half", 4: "quarter", 8: "eighth", 16: "sixteenth"}
VOWELS = "aeiou"

INCH = r'(\s*"|\s*inch(?:es)?\b)'
MIXED_FRACTION = re.compile(rf"(?<![\w/.,-])(\d+)[ -](\d+)/(\d+)(?![\w/]){INCH}?")
INCH_FRACTION = re.compile(rf"(?<![\w/.,-])(\d+)/(\d+){INCH}")
THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?!\d)")
GLUED_UNIT = re.compile(r"(?<=\d)(?=(?:m3|mMD|m|t|MT|bar|kNm|lpm|l/min)(?![A-Za-z0-9]))",
                        re.IGNORECASE)
SLASHED_PAIR = re.compile(r"(?<![\w/.-])(\d+)/(\d+)(?=\s?(?:bar|min)\b)")
RANGE = re.compile(r"(?<![\w/.-])(\d+(?:\.\d+)?)(?:\s+-\s+|-)(\d+(?:\.\d+)?)(?![\w/-]|\.\d)")
DECIMAL = re.compile(r"(?<![\d.])(\d+)\.(\d+)(?!\.?\d)")
PARENTHESES = re.compile(r"\s*\([^)]*\)")
DEFINITION_END = re.compile(r"[:,]")

UNIT_WORDS = {
    "m3/hr": "cubic metres per hour", "m3/h": "cubic metres per hour", "m3": "cubic metres",
    "m/hr": "metres per hour", "m/h": "metres per hour", "mmd": "metres MD",
    "knm": "kilonewton metres", "l/min": "LPM", "mt": "tonnes", "t": "tonnes", "m": "metres",
}
# A capital M after a number can mean million, so only a lower case m is metres.
CASE_SENSITIVE_UNITS = frozenset({"m"})


def _unit_pattern() -> re.Pattern[str]:
    names = sorted(UNIT_WORDS, key=len, reverse=True)
    choices = "|".join(re.escape(n) if n in CASE_SENSITIVE_UNITS else f"(?i:{re.escape(n)})"
                       for n in names)
    return re.compile(rf"(?<=\d)\s+({choices})(?![\w/])")


UNIT = _unit_pattern()


def _number(n: int) -> str:
    if n < len(ONES):
        return ONES[n]
    if n < HUNDRED:
        tens, ones = divmod(n, TEN)
        return TENS[tens] + (f"-{ONES[ones]}" if ones else "")
    return str(n)


def _fraction(numerator: int, denominator: int) -> str | None:
    name = FRACTION_NAMES.get(denominator)
    if name is None or not 0 < numerator < denominator:
        return None
    if numerator == 1:
        return f"{'an' if name[0] in VOWELS else 'a'} {name}"
    return f"{_number(numerator)} {name}s"


def _mixed(match: re.Match[str]) -> str:
    whole, numerator, denominator, inch = match.groups()
    fraction = _fraction(int(numerator), int(denominator))
    if fraction is None:
        return match.group(0)
    return f"{_number(int(whole))} and {fraction}" + (" inch" if inch else "")


def _inch(match: re.Match[str]) -> str:
    numerator, denominator, _ = match.groups()
    fraction = _fraction(int(numerator), int(denominator))
    return match.group(0) if fraction is None else f"{fraction} inch"


def _decimal(match: re.Match[str]) -> str:
    whole, digits = match.groups()
    return f"{whole} point {' '.join(ONES[int(digit)] for digit in digits)}"


def expansion(term: GlossaryTerm) -> str:
    """The short form at the start of a definition, such as "run in hole" for RIH."""
    head = DEFINITION_END.split(term.definition, maxsplit=1)[0]
    return " ".join(PARENTHESES.sub("", head).split())


def _said(name: str, glossary: tuple[GlossaryTerm, ...]) -> str:
    for term in glossary:
        if name not in (term.term, *term.aliases):
            continue
        if name != term.term and " " in term.term:
            return term.term
        return expansion(term)
    raise ValueError(f"{name!r} is spoken in full but is not a term or alias in {GLOSSARY_FILE}")


@cache
def _shorthand() -> tuple[re.Pattern[str], Mapping[str, str]]:
    glossary = read_glossary(GLOSSARY_FILE)
    words = {name.casefold(): _said(name, glossary) for name in SPOKEN_IN_FULL}
    words.update({name.casefold(): said for name, said in NOT_IN_GLOSSARY.items()})
    choices = "|".join(re.escape(n) for n in sorted(words, key=len, reverse=True))
    return re.compile(rf"(?<![A-Za-z0-9/])(?:{choices})(?![A-Za-z0-9])", re.IGNORECASE), words


def spoken(text: str) -> str:
    """The text with inch sizes, numbers, units and drilling shorthand written as spoken words."""
    text = MIXED_FRACTION.sub(_mixed, text)
    text = INCH_FRACTION.sub(_inch, text)
    text = THOUSANDS.sub(lambda m: m.group(0).replace(",", ""), text)
    text = GLUED_UNIT.sub(" ", text)
    text = SLASHED_PAIR.sub(r"\1 and \2", text)
    text = RANGE.sub(r"\1 to \2", text)
    text = UNIT.sub(lambda m: " " + UNIT_WORDS[m.group(1).casefold()], text)
    text = DECIMAL.sub(_decimal, text)
    pattern, words = _shorthand()
    return pattern.sub(lambda m: words[m.group(0).casefold()], text)
