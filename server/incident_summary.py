"""The spoken summary of the most similar past incident, quoted from its own entries: the first
entry of the event and the first entry the report logged after it, each with its citation. No
model writes it, so it never says more than the reports.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from server.incidents import Incident
from server.prompts import written_date
from server.store import Entry

NOTHING_NEXT = "Next, the report logged nothing before the next problem."
NEXT_LOGGED = "Next, the report logged:"
NOTHING_FOUND = "No similar past incident with a crew problem type was found."
# Trailing periods and spaces of an entry, so its citation closes the sentence.
SENTENCE_END = ". "


@dataclass(frozen=True)
class Cited:
    n: int
    entry: Entry


@dataclass(frozen=True)
class CitedIncident:
    incident: Incident
    happened: tuple[Cited, ...]
    resolved: tuple[Cited, ...]


def cite(incidents: Sequence[Incident]) -> list[CitedIncident]:
    """Every entry numbered from 1, incident by incident, what happened before what followed."""
    cited: list[CitedIncident] = []
    n = 1
    for incident in incidents:
        happened = tuple(Cited(n + i, e) for i, e in enumerate(incident.happened))
        n += len(happened)
        resolved = tuple(Cited(n + i, e) for i, e in enumerate(incident.resolved))
        n += len(resolved)
        cited.append(CitedIncident(incident, happened, resolved))
    return cited


def sentence(entry: Entry) -> str:
    """The entry's text as written, without the marks that would end its sentence twice."""
    return entry.text.strip().rstrip(SENTENCE_END)


def quoted(cited: Cited) -> str:
    """The entry's text as written, closed by its citation."""
    return f"{sentence(cited.entry)} [{cited.n}]."


def spoken_summary(cited: CitedIncident) -> str:
    incident = cited.incident
    opening = (f"On {written_date(incident.date)} on {incident.wellbore}: "
               f"{quoted(cited.happened[0])}")
    following = (f"{NEXT_LOGGED} {quoted(cited.resolved[0])}" if cited.resolved
                 else NOTHING_NEXT)
    return f"{opening} {following}"


def summary(cited: Sequence[CitedIncident]) -> str:
    return spoken_summary(cited[0]) if cited else NOTHING_FOUND
