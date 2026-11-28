"""Rules that compare held-out text with training text: normalised equality and near-duplicates.

Near-duplicate rule: two texts are near-identical when the cosine similarity of their sets of
words and word pairs, after normalisation, is at least NEAR_DUPLICATE. It depends only on the two
texts, not on the rest of the corpus, so a pinned set stays stable when other rows change.
"""

import hashlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from pipeline.data.distil_export import read_rows

NEAR_DUPLICATE = 0.9
# Rounding slack so a pair of identical texts (cosine 1.0 in floating point) always counts.
SIMILARITY_SLACK = 1e-9
FINGERPRINT_CHARS = 16
BLOCK_ROWS = 500
ENTRY_MARK = re.compile(r"entry to classify:\n", re.IGNORECASE)
EARLIER_LINE = re.compile(r"^\d+\.\s(.*)$")
WORD = r"[a-z0-9]+"


@dataclass(frozen=True)
class TrainingText:
    inputs: set[str]
    entries: set[str]
    earlier: set[str]


def normalise(text: str) -> str:
    """Lower case, every run of characters other than letters and digits as one space."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def fingerprint(text: str) -> str:
    """A short hash of the normalised text, to pin a set of data rows without committing them."""
    return hashlib.sha256(normalise(text).encode()).hexdigest()[:FINGERPRINT_CHARS]


def split_input(user: str) -> tuple[list[str], str]:
    """The earlier entries and the entry to classify of one model input."""
    parts = ENTRY_MARK.split(user, maxsplit=1)
    if len(parts) == 1:
        return [], user.strip()
    head, entry = parts
    earlier = [m.group(1).strip() for line in head.splitlines()
               if (m := EARLIER_LINE.match(line.strip()))]
    return earlier, entry.strip()


def training_text(files: Iterable[Path]) -> TrainingText:
    inputs, entries, earlier = set(), set(), set()
    for path in files:
        for row in read_rows(path):
            lines, entry = split_input(row.user)
            inputs.add(row.user)
            entries.add(entry)
            earlier.update(lines)
    return TrainingText(inputs=inputs, entries=entries, earlier=earlier)


def near_duplicates(queries: Sequence[str], corpus: Sequence[str],
                    threshold: float = NEAR_DUPLICATE) -> dict[str, tuple[str, float]]:
    """Each query with a corpus text at or above the threshold: its closest text and the
    similarity."""
    if not queries or not corpus:
        return {}
    # Binary counts without inverse document frequency, scaled to unit length: the cosine of
    # two texts then depends on them alone.
    vectors = TfidfVectorizer(ngram_range=(1, 2), binary=True, use_idf=False, token_pattern=WORD,
                              preprocessor=normalise)
    vectors.fit_transform([*queries, *corpus])
    q, c = vectors.transform(queries), vectors.transform(corpus)
    found = {}
    for start in range(0, len(queries), BLOCK_ROWS):
        similarity = (q[start:start + BLOCK_ROWS] @ c.T).toarray()
        best, closest = similarity.max(axis=1), similarity.argmax(axis=1)
        for offset in np.flatnonzero(best >= threshold - SIMILARITY_SLACK).tolist():
            row = start + int(offset)
            found[queries[row]] = (corpus[int(closest[offset])], float(best[offset]))
    return found
