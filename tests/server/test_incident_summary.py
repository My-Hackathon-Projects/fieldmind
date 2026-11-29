from server.incident_summary import NOTHING_FOUND, NOTHING_NEXT, cite, quoted, summary
from server.incidents import Incident
from server.store import Entry


def entry(row: int, text: str, *, report: str = "A") -> Entry:
    return Entry(id=f"{report}#{row}", wellbore="NO 15/9-19 A", date="1997-07-26", hours=2.5,
                 text=text, activity="drilling_trip", problem=False, problem_type="",
                 md_m=2840.0)


STUCK = Incident("A", (entry(2, "Pipe stuck at 3558.5 m. "), entry(3, "Jarred, no progress.")),
                 (entry(4, "Worked string free with 50 MT overpull"),))
UNRESOLVED = Incident("B", (entry(5, "Top drive failed.", report="B"),), ())


def test_entries_are_numbered_across_incidents_what_happened_before_what_followed() -> None:
    cited = cite([STUCK, UNRESOLVED])

    assert [[(c.n, c.entry.id) for c in i.happened] for i in cited] == [
        [(1, "A#2"), (2, "A#3")], [(4, "B#5")]]
    assert [[(c.n, c.entry.id) for c in i.resolved] for i in cited] == [[(3, "A#4")], []]


def test_the_summary_quotes_the_first_entry_and_the_first_entry_logged_after_it() -> None:
    assert summary(cite([STUCK, UNRESOLVED])) == (
        "On 26 July 1997 on NO 15/9-19 A: Pipe stuck at 3558.5 m [1]. "
        "Next, the report logged: Worked string free with 50 MT overpull [3].")


def test_with_nothing_logged_after_the_event_the_summary_says_so() -> None:
    assert summary(cite([UNRESOLVED])) == (
        f"On 26 July 1997 on NO 15/9-19 A: Top drive failed [1]. {NOTHING_NEXT}")


def test_no_incident_gives_a_summary_that_says_none_was_found() -> None:
    assert summary([]) == NOTHING_FOUND


def test_a_quoted_entry_keeps_its_text_and_ends_on_its_citation() -> None:
    first = cite([STUCK])[0].happened[0]

    assert quoted(first) == "Pipe stuck at 3558.5 m [1]."
