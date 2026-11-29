"""The past incidents found for an entry, numbered for citation, and the sentence said with them.

The app claims no match. A match gate chosen on training wells did not hold on the test wells,
where 17 of 40 incidents it let through were relevant (results/incidents-eval.json), so the
incidents found are offered as the nearest reports, for reference only.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from server.incidents import Incident
from server.store import Entry

NOTHING_FOUND = "No similar past incident with a crew problem type was found."
NO_CLOSE_MATCH = "No close past incident found. Here are the nearest reports for reference."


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


def summary(cited: Sequence[CitedIncident]) -> str:
    return NO_CLOSE_MATCH if cited else NOTHING_FOUND
