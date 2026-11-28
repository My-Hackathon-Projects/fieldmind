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
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from pipeline.config import ROOT
from pipeline.data.distil_export import read_rows

NEAR_DUPLICATE = 0.9
# Rounding slack so a pair of identical texts (cosine 1.0 in floating point) always counts.
SIMILARITY_SLACK = 1e-9
FINGERPRINT_CHARS = 16
BLOCK_ROWS = 500
# Some generated rows put the entry on the same line as the mark, write it in capitals, or garble
# it ("Entry to classiffy:", "Entry to provide classify:").
ENTRY_MARK = re.compile(r"entry to [^\n:]*:\s*", re.IGNORECASE)
EARLIER_LINE = re.compile(r"^\d+\.\s(.*)$")
WORD = r"[a-z0-9]+"


# The uploads behind the shipped students: activity slm 0fa3da26 trained on this mix, problem slm
# 2142df14 on every real training row (distil/runs/*/log.md). The iteration-1 capped uploads and the
# 1,500-row generations were not downloaded, so they cannot be checked here.
SHIPPED_UPLOADS = (ROOT / "data" / "mixes" / "activity" / "real-all-syn-500" / "train.jsonl",
                   ROOT / "distil" / "problem" / "train_real.jsonl")
OVERLAP_KINDS = ("normalised_duplicates", "near_duplicates", "context_lines",
                 "context_near_duplicates")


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


def uploads() -> list[Path]:
    """Every file uploaded to distil labs to train a student, or generated there for training,
    that exists on this machine."""
    return sorted([*(ROOT / "distil").glob("*/train*.jsonl"),
                   *(ROOT / "distil" / "runs").glob(
                       "*/synthetic-data-generation-train/*/output/train.jsonl"),
                   *(ROOT / "data" / "mixes").glob("*/*/train.jsonl")])


def overlap(test_comments: Sequence[str], text: TrainingText) -> dict[str, dict[str, str]]:
    """Test entries that a training upload repeats after normalisation or nearly, as an entry or
    as an earlier-entry line: for each kind, fingerprint to a description of the pair."""
    distinct = sorted(set(test_comments))
    entries = {normalise(e): e for e in text.entries}
    earlier = {normalise(e): e for e in text.earlier}

    def repeated(seen: dict[str, str]) -> dict[str, str]:
        return {fingerprint(c): f"{c!r} = {seen[normalise(c)]!r}" for c in distinct
                if normalise(c) in seen}

    def near(corpus: set[str]) -> dict[str, str]:
        return {fingerprint(c): f"{c!r} ~ {twin!r} ({score:.3f})"
                for c, (twin, score) in near_duplicates(distinct, sorted(corpus)).items()}

    return {"normalised_duplicates": repeated(entries), "near_duplicates": near(text.entries),
            "context_lines": repeated(earlier), "context_near_duplicates": near(text.earlier)}


def overlap_counts(found: dict[str, dict[str, str]], test_comments: Sequence[str],
                   scored: Sequence[int], training_inputs: Sequence[str]) -> dict[str, Any]:
    """How much of the test set each kind of overlap touches: distinct texts, test entries, the
    scored rows among them, and for earlier-entry lines the training rows that carry one."""
    prints = [fingerprint(c) for c in test_comments]
    earlier = [{fingerprint(line) for line in split_input(text)[0]} for text in training_inputs]
    result: dict[str, Any] = {}
    for kind, pairs in found.items():
        hit = [p in pairs for p in prints]
        result[kind] = {"distinct_texts": len(pairs), "test_entries": sum(hit),
                        "test_share": sum(hit) / len(hit) if hit else 0.0,
                        "scored_rows": sum(hit[i] for i in scored)}
        if kind.startswith("context"):
            result[kind]["training_rows_carrying_one"] = sum(bool(lines & pairs.keys())
                                                             for lines in earlier)
    return result
