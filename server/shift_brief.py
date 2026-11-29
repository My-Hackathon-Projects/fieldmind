"""The shift brief: the last report hours of one wellbore, said only in quotes and counts.

The window holds whole entries. Walking back from the wellbore's newest entry in the store (in
start time order, where a field entry sorts at the start of its day), an entry is in the window
while the entries newer than it log less than WINDOW_HOURS, so the window logs at least
WINDOW_HOURS when the wellbore has them, and its oldest entry may start before them.

No model writes any of it. Every sentence either quotes one entry verbatim and cites it, or states
a count or an hours figure computed from exactly the entries it cites, so each one can be checked
against the numbered entries listed with the brief.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from server.flags import Reason
from server.store import Entry

WINDOW_HOURS = Decimal(12)
SENTENCE_ENDS = (".", "!", "?")
LABEL_SEPARATOR = "_"


class Section(StrEnum):
    WINDOW = "window"
    FLAGGED = "flagged"
    HIDDEN = "hidden"
    ACTIVITY = "activity"


class Kind(StrEnum):
    COUNT = "count"
    QUOTE = "quote"


@dataclass(frozen=True)
class Sentence:
    section: Section
    kind: Kind
    text: str
    cites: tuple[int, ...]


@dataclass(frozen=True)
class Cited:
    """An entry of the window and its citation number; reason is set when the entry is logged
    as ok and FieldMind's problem decision flags it."""

    n: int
    entry: Entry
    reason: Reason | None


@dataclass(frozen=True)
class ActivityHours:
    activity: str
    hours: Decimal
    cites: tuple[int, ...]


@dataclass(frozen=True)
class Brief:
    wellbore: str
    hours: Decimal
    entries: tuple[Cited, ...]
    flags_ready: bool
    activity_mix: tuple[ActivityHours, ...]
    sentences: tuple[Sentence, ...]
    spoken: str


def _logged(entry: Entry) -> Decimal:
    """The hours as the report states them, so sums carry no binary rounding."""
    return Decimal(str(entry.hours))


def _total(entries: Iterable[Entry]) -> Decimal:
    return sum((_logged(entry) for entry in entries), Decimal(0))


def window(entries: Sequence[Entry], hours: Decimal = WINDOW_HOURS) -> list[Entry]:
    """The newest of a wellbore's entries, given oldest first, that make up its last hours."""
    newer = Decimal(0)
    start = len(entries)
    while start > 0 and newer < hours:
        start -= 1
        newer += _logged(entries[start])
    return list(entries[start:])


def _counted(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _hours(value: Decimal) -> str:
    return f"{format(value.normalize(), 'f')} {'hour' if value == 1 else 'hours'}"


def _cites(cited: Iterable[Cited]) -> tuple[int, ...]:
    return tuple(c.n for c in cited)


def _quotes(section: Section, cited: Iterable[Cited]) -> list[Sentence]:
    return [Sentence(section, Kind.QUOTE, c.entry.text, (c.n,)) for c in cited]


def _window_sentence(wellbore: str, cited: Sequence[Cited]) -> Sentence:
    if not cited:
        return Sentence(Section.WINDOW, Kind.COUNT, f"No entries are logged for {wellbore}.", ())
    first, last = cited[0].entry.date, cited[-1].entry.date
    days = f"on {first}" if first == last else f"from {first} to {last}"
    verb = "logs" if len(cited) == 1 else "log"
    text = (f"{_counted(len(cited), 'entry', 'entries')} {verb} "
            f"{_hours(_total(c.entry for c in cited))} for {wellbore} {days}.")
    return Sentence(Section.WINDOW, Kind.COUNT, text, _cites(cited))


def _how_many(section: Section, cited: Sequence[Cited], what: str) -> Sentence:
    """'N entries are <what>.' or, for none, 'No entry is <what>.'"""
    if not cited:
        return Sentence(section, Kind.COUNT, f"No entry is {what}.", ())
    verb = "is" if len(cited) == 1 else "are"
    return Sentence(section, Kind.COUNT,
                    f"{_counted(len(cited), 'entry', 'entries')} {verb} {what}.", _cites(cited))


def _flagged(cited: Sequence[Cited], *, flags_ready: bool) -> list[Sentence]:
    logged = [c for c in cited if c.entry.problem]
    said = [_how_many(Section.FLAGGED, logged, "logged as a problem"),
            *_quotes(Section.FLAGGED, logged)]
    if not flags_ready:
        return said
    flagged = [c for c in cited if c.entry.problem or c.reason is not None]
    hidden = [c for c in cited if c.reason is not None]
    found = (f"FieldMind flags {_counted(len(hidden), 'entry', 'entries')} logged as OK."
             if hidden else "FieldMind flags no entry logged as OK.")
    return [_how_many(Section.FLAGGED, flagged, "flagged as a problem"), *said,
            Sentence(Section.HIDDEN, Kind.COUNT, found, _cites(hidden)),
            *_quotes(Section.HIDDEN, hidden)]


def _activity_mix(cited: Sequence[Cited]) -> list[ActivityHours]:
    by_label: dict[str, list[Cited]] = {}
    for c in cited:
        by_label.setdefault(c.entry.activity, []).append(c)
    mix = [ActivityHours(label, _total(c.entry for c in members), _cites(members))
           for label, members in by_label.items()]
    return sorted(mix, key=lambda item: (-item.hours, item.activity))


def _mix_sentence(item: ActivityHours) -> Sentence:
    label = item.activity.replace(LABEL_SEPARATOR, " ")
    text = f"{label}: {_hours(item.hours)} in {_counted(len(item.cites), 'entry', 'entries')}."
    return Sentence(Section.ACTIVITY, Kind.COUNT, text, item.cites)


def _spoken_sentence(sentence: Sentence) -> str:
    text = " ".join(sentence.text.split())
    return text if text.endswith(SENTENCE_ENDS) else f"{text}."


def spoken(sentences: Iterable[Sentence], max_chars: int) -> str:
    """The sentences in order, each on one line, up to the last whole one within max_chars."""
    said = ""
    for sentence in sentences:
        line = _spoken_sentence(sentence)
        longer = f"{said} {line}" if said else line
        if len(longer) > max_chars:
            break
        said = longer
    return said


def shift_brief(wellbore: str, entries: Sequence[Entry], hidden: Mapping[str, Reason] | None,
                spoken_chars: int) -> Brief:
    """The brief of a window of entries, oldest first. hidden maps the id of each entry logged as
    ok that FieldMind flags to its reason; None when FieldMind's flags cannot be read."""
    cited = tuple(Cited(n, entry, None if hidden is None else hidden.get(entry.id))
                  for n, entry in enumerate(entries, start=1))
    mix = _activity_mix(cited)
    sentences = [_window_sentence(wellbore, cited)]
    if cited:
        sentences += [*_flagged(cited, flags_ready=hidden is not None),
                      *(_mix_sentence(item) for item in mix)]
    return Brief(wellbore=wellbore, hours=_total(entries), entries=cited,
                 flags_ready=hidden is not None, activity_mix=tuple(mix),
                 sentences=tuple(sentences), spoken=spoken(sentences, spoken_chars))
