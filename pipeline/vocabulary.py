"""Find the abbreviations crews actually write, so the glossary can cover them."""

import re
from collections import Counter
from collections.abc import Iterable

TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z/]{1,6}(?![A-Za-z0-9])")
VOWEL = re.compile(r"[aeiouy]")
MIN_LETTERS_UPPER = 2


def is_abbreviation(token: str) -> bool:
    """Upper case (POOH), a slash form (M/U, w/) or lower case without vowels (csg, cmt)."""
    letters = sum(c.isalpha() for c in token)
    return ((token.isupper() and letters >= MIN_LETTERS_UPPER) or "/" in token
            or (token.islower() and not VOWEL.search(token)))


def abbreviation_counts(comments: Iterable[str]) -> Counter[str]:
    """In how many comments each abbreviation appears.

    Comments written entirely in capitals are skipped: every word in them looks like an
    abbreviation.
    """
    counts: Counter[str] = Counter()
    for comment in comments:
        if comment.isupper():
            continue
        counts.update({t for t in TOKEN.findall(comment) if is_abbreviation(t)})
    return counts
