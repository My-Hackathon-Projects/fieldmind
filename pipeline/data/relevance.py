"""The incident relevance input: a crew-flagged entry with the entries written just before it in its
report, and one past incident, as the text the relevance model reads. The answer is a label."""

from collections.abc import Sequence

from pipeline.data.context import NO_EARLIER

RELEVANT = "relevant"
NOT_RELEVANT = "not_relevant"
RELEVANCE_LABELS = (RELEVANT, NOT_RELEVANT)
# An event's first entries say what went wrong; three quarters of the training-well events have at
# most three entries and nine in ten at most seven, so longer runs are cut here.
HAPPENED_ENTRIES = 5
NOTHING_LOGGED = "nothing before the next problem"


def _numbered(texts: Sequence[str], empty: str) -> str:
    lines = [f"{i}. {text}" for i, text in enumerate([t for t in texts if t], start=1)]
    return "\n".join(lines) if lines else empty


def label(*, relevant: bool) -> str:
    return RELEVANT if relevant else NOT_RELEVANT


def pair_text(entry: str, earlier: Sequence[str], happened: Sequence[str],
              logged_next: Sequence[str]) -> str:
    """The new entry first, its earlier entries oldest first, then the past incident: the
    entries the crew flagged and the entries its report logged next."""
    return (f"New entry, flagged by the crew:\n{entry}\n\n"
            f"Earlier entries in its report:\n{_numbered(earlier, NO_EARLIER)}\n\n"
            f"Past incident, what happened:\n"
            f"{_numbered(happened[:HAPPENED_ENTRIES], NO_EARLIER)}\n\n"
            f"Past incident, what its report logged next:\n"
            f"{_numbered(logged_next, NOTHING_LOGGED)}")
