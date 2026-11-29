import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from decimal import Decimal

import pytest

from server.flags import Reason
from server.shift_brief import WINDOW_HOURS, Brief, Kind, Section, shift_brief, window
from server.store import Entry

WELLBORE = "NO 15/9-19 S"
SPOKEN_CHARS = 1200
NUMBER = re.compile(r"\d+(?:\.\d+)?")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
DAY = "1992-12-18"


def entry(n: int, hours: float, text: str = "", *, problem: bool = False,
          activity: str = "drilling_drill") -> Entry:
    return Entry(f"R_1992_12_18#{n}", WELLBORE, DAY, hours, text or f"Entry {n}", activity,
                 problem=problem, problem_type="kick" if problem else "")


def hours_of(entries: Sequence[Entry]) -> list[float]:
    return [e.hours for e in entries]


SHIFT = [
    replace(entry(1, 3.0, "Drilled 8 1/2in hole to 2850 m"), id="R_1992_12_17#1",
            date="1992-12-17"),
    entry(2, 2.0, "Circulated bottoms up", activity="drilling_trip"),
    entry(3, 1.5, "Took a kick, shut in the well", problem=True),
    entry(4, 4.0, "Drilled to 2910 m, losses 3 m3/hr"),
    entry(5, 2.5, "Pulled out of hole, overpull 25 t",
          activity="drilling_trip"),
    entry(6, 2.0, "Waited on weather", activity="interruption_other"),
]
HIDDEN = {SHIFT[3].id: Reason.BOTH, SHIFT[4].id: Reason.TERM}


def brief(entries: Sequence[Entry], hidden: Mapping[str, Reason] | None = None,
          spoken_chars: int = SPOKEN_CHARS) -> Brief:
    return shift_brief(WELLBORE, entries, {} if hidden is None else hidden, spoken_chars)


def texts(made: Brief, section: Section) -> list[str]:
    return [s.text for s in made.sentences if s.section == section]


@pytest.mark.parametrize(("hours", "kept"), [
    ([5.0, 3.0, 4.0, 2.0, 6.0], [4.0, 2.0, 6.0]),
    ([3.0, 4.0, 5.0, 6.0], [4.0, 5.0, 6.0]),
    ([2.0, 3.0], [2.0, 3.0]),
    ([13.0, 1.0], [13.0, 1.0]),
    ([24.0], [24.0]),
    ([4.0, 8.0, 0.0], [4.0, 8.0, 0.0]),
    ([], []),
], ids=["exactly-12", "crosses-12", "fewer-than-12", "oldest-straddles", "one-day-entry",
        "field-entry-last", "empty"])
def test_the_window_sums_whole_entries_back_from_the_newest_until_12_hours(
        hours: list[float], kept: list[float]) -> None:
    entries = [entry(n, h) for n, h in enumerate(hours, start=1)]
    assert hours_of(window(entries)) == kept


def test_the_window_sums_hours_exactly_as_logged() -> None:
    tenth = Decimal("0.1")
    tenths = [entry(n, float(tenth)) for n in range(1, 200)]
    assert len(window(tenths)) == WINDOW_HOURS / tenth


def test_entries_are_numbered_oldest_first_and_the_window_sentence_counts_them() -> None:
    made = brief(SHIFT[1:])
    assert [c.n for c in made.entries] == [1, 2, 3, 4, 5]
    assert [c.entry for c in made.entries] == SHIFT[1:]
    assert made.hours == Decimal(12)
    [said] = [s for s in made.sentences if s.section == Section.WINDOW]
    assert said.text == f"5 entries log 12 hours for {WELLBORE} on 1992-12-18."
    assert said.cites == (1, 2, 3, 4, 5)


def test_a_window_over_two_days_names_both() -> None:
    assert texts(brief(SHIFT[:2]), Section.WINDOW) == [
        f"2 entries log 5 hours for {WELLBORE} from 1992-12-17 to 1992-12-18."]


def test_flagged_counts_the_logged_problems_and_what_fieldmind_flags() -> None:
    made = brief(SHIFT, HIDDEN)
    flagged = [s for s in made.sentences if s.section == Section.FLAGGED]
    assert [(s.kind, s.text, s.cites) for s in flagged] == [
        (Kind.COUNT, "3 entries are flagged as a problem.", (3, 4, 5)),
        (Kind.COUNT, "1 entry is logged as a problem.", (3,)),
        (Kind.QUOTE, "Took a kick, shut in the well", (3,)),
    ]
    hidden = [s for s in made.sentences if s.section == Section.HIDDEN]
    assert [(s.kind, s.text, s.cites) for s in hidden] == [
        (Kind.COUNT, "FieldMind flags 2 entries logged as OK.", (4, 5)),
        (Kind.QUOTE, "Drilled to 2910 m, losses 3 m3/hr", (4,)),
        (Kind.QUOTE, "Pulled out of hole, overpull 25 t", (5,)),
    ]
    assert [c.reason for c in made.entries] == [None, None, None, Reason.BOTH, Reason.TERM, None]


def test_the_activity_mix_sums_hours_per_label_most_first() -> None:
    made = brief(SHIFT, HIDDEN)
    assert [(a.activity, a.hours, a.cites) for a in made.activity_mix] == [
        ("drilling_drill", Decimal("8.5"), (1, 3, 4)),
        ("drilling_trip", Decimal("4.5"), (2, 5)),
        ("interruption_other", Decimal(2), (6,)),
    ]
    assert texts(made, Section.ACTIVITY) == [
        "drilling drill: 8.5 hours in 3 entries.",
        "drilling trip: 4.5 hours in 2 entries.",
        "interruption other: 2 hours in 1 entry.",
    ]
    assert sum(a.hours for a in made.activity_mix) == made.hours


def test_nothing_flagged_is_said_as_none() -> None:
    made = brief(SHIFT[:2])
    assert texts(made, Section.FLAGGED) == ["No entry is flagged as a problem.",
                                            "No entry is logged as a problem."]
    assert texts(made, Section.HIDDEN) == ["FieldMind flags no entry logged as OK."]
    assert all(not s.cites for s in made.sentences
               if s.section in (Section.FLAGGED, Section.HIDDEN))


def test_without_fieldmind_flags_only_the_logged_problems_are_said() -> None:
    made = shift_brief(WELLBORE, SHIFT, None, SPOKEN_CHARS)
    assert not made.flags_ready
    assert texts(made, Section.FLAGGED) == ["1 entry is logged as a problem.",
                                            "Took a kick, shut in the well"]
    assert texts(made, Section.HIDDEN) == []
    assert all(c.reason is None for c in made.entries)


def test_an_empty_window_says_only_that_nothing_is_logged() -> None:
    made = brief([])
    assert made.entries == ()
    assert made.hours == 0
    assert made.activity_mix == ()
    assert [(s.section, s.kind, s.text, s.cites) for s in made.sentences] == [
        (Section.WINDOW, Kind.COUNT, f"No entries are logged for {WELLBORE}.", ())]
    assert made.spoken == f"No entries are logged for {WELLBORE}."


def _numbers_said(text: str, cited: Sequence[Entry]) -> list[str]:
    """The numbers a count sentence states, apart from the wellbore name and the cited days."""
    rest = text.replace(WELLBORE, "")
    days = ISO_DATE.findall(rest)
    assert set(days) <= {e.date for e in cited}, text
    return NUMBER.findall(ISO_DATE.sub("", rest))


def _hours_said(value: Decimal) -> str:
    return format(value.normalize(), "f")


@pytest.mark.parametrize("made", [
    brief(SHIFT, HIDDEN), brief(SHIFT[:2]), shift_brief(WELLBORE, SHIFT, None, SPOKEN_CHARS),
    brief([]), brief(window([entry(n, 0.25, problem=n % 3 == 0) for n in range(1, 80)]))],
    ids=["flagged", "quiet", "flags-not-ready", "empty", "many-short"])
def test_every_sentence_quotes_one_entry_or_counts_the_entries_it_cites(made: Brief) -> None:
    by_n = {c.n: c.entry for c in made.entries}
    assert made.sentences
    for said in made.sentences:
        assert "[" not in said.text, said
        cited = [by_n[n] for n in said.cites]
        if said.kind == Kind.QUOTE:
            assert len(cited) == 1, said
            assert said.text == cited[0].text
            continue
        counts = {str(len(cited))} | {_hours_said(sum(
            (Decimal(str(e.hours)) for e in cited), Decimal(0)))}
        numbers = _numbers_said(said.text, cited)
        if not cited:
            assert numbers == [], said
        assert set(numbers) <= counts, said


def test_the_spoken_brief_is_every_sentence_in_order_without_citations() -> None:
    made = brief(SHIFT, HIDDEN)
    assert made.spoken.startswith(f"6 entries log 15 hours for {WELLBORE} from 1992-12-17 to ")
    assert "logged as a problem. Took a kick, shut in the well. FieldMind flags" in made.spoken
    assert made.spoken.endswith("interruption other: 2 hours in 1 entry.")
    assert "[" not in made.spoken


def test_the_spoken_brief_stops_at_the_last_whole_sentence_that_fits() -> None:
    full = brief(SHIFT, HIDDEN).spoken
    cut = brief(SHIFT, HIDDEN, spoken_chars=len(full) - 1).spoken
    assert full.startswith(cut)
    assert full[len(cut):] == " interruption other: 2 hours in 1 entry."


def test_a_quote_is_spoken_on_one_line() -> None:
    lines = entry(1, 2.0, "Kick at 2850 m\nShut in", problem=True)
    assert "Kick at 2850 m Shut in." in brief([lines]).spoken
