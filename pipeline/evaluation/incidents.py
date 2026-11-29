"""What fixed it last time, checked on training wells only: the test wells take no part.

tune    chooses server.incidents.PROBLEM_TYPE_BONUS. Queries: every crew-flagged training-well
        entry with a crew problem type, outside the reports of the judged sample. A query counts
        when its top incident has its kind of crew problem type (circulation and mud loss are one
        kind). The score is the mean over kinds, as equipment failure is three quarters of the
        queries. Rule, fixed before the table was computed: the largest mean, compared at three
        decimals, wins; a tie goes to the smaller bonus.
sample  the seeded judged sample: each entry with its three incidents and the spoken summary,
        and whether every sentence of the summary quotes the entry it cites, as JSON lines to
        read.
score   checks results/incidents-eval.json holds the seeded sample with both verdicts for each
        entry, and writes the two shares into it.

When scoring an entry, its own report and every incident of the same wellbore within three days
of its date are left out: the same ongoing event is not "last time".

Run on a copy of the store:
  python -m pipeline.evaluation.incidents tune --store <copy>/fieldmind.chdb
  python -m pipeline.evaluation.incidents sample --store <copy>/fieldmind.chdb
  python -m pipeline.evaluation.incidents score --store <copy>/fieldmind.chdb
"""

import argparse
import json
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from pipeline.config import RESULTS_DIR
from pipeline.evaluation.classification import ratio
from server.incident_routes import INCIDENTS
from server.incident_summary import NEXT_LOGGED, CitedIncident, cite, summary
from server.incidents import Incident, IncidentIndex
from server.question import CIRCULATION_LOSS, MUD_LOSS
from server.settings import settings
from server.store import Entry, Store, split_id

INCIDENTS_EVAL_FILE = RESULTS_DIR / "incidents-eval.json"
SEED = 20261129
SAMPLE_SIZE = 20
PROBLEM_TYPE_GRID = (0.0, 0.1, 0.25, 0.5, 1.0)
MEAN_DECIMALS = 3
SAME_EVENT_DAYS = 3
KINDS = {MUD_LOSS: CIRCULATION_LOSS}
VERDICTS = ("relevant", "supported")
# A summary sentence: its opening (the incident's date and wellbore, or what the report logged
# next), the quoted entry text and that entry's citation.
QUOTE = re.compile(rf"(?:On [^:]+: |{re.escape(NEXT_LOGGED)} )(.*?) \[(\d+)\]\.(?= |$)", re.DOTALL)
CITATION = re.compile(r"\[(\d+)\]")


@dataclass(frozen=True)
class KindScore:
    kind: str
    queries: int
    same_kind: int


def kind(problem_type: str) -> str:
    return KINDS.get(problem_type, problem_type)


def _report(entry: Entry) -> str:
    return split_id(entry.id)[0]


def judged_sample(entries: Sequence[Entry], size: int = SAMPLE_SIZE,
                  seed: int = SEED) -> list[Entry]:
    """A seeded sample of the crew-flagged entries, in id order."""
    flagged = sorted((e for e in entries if e.problem), key=lambda e: e.id)
    if size > len(flagged):
        raise ValueError(f"asked for {size} entries but only {len(flagged)} are crew-flagged")
    chosen = np.random.default_rng(seed).choice(len(flagged), size=size, replace=False)
    return [flagged[int(i)] for i in sorted(chosen)]


def tuning_queries(entries: Sequence[Entry], judged: Sequence[Entry]) -> list[Entry]:
    left_out = {_report(e) for e in judged}
    return [e for e in entries
            if e.problem and e.problem_type and _report(e) not in left_out]


def same_event(entry: Entry, days: int = SAME_EVENT_DAYS) -> Callable[[Incident], bool]:
    """Whether an incident is on the entry's wellbore within days of its date."""
    day = date.fromisoformat(entry.date)
    window = timedelta(days=days)

    def near(incident: Incident) -> bool:
        return (incident.wellbore == entry.wellbore
                and abs(date.fromisoformat(incident.date) - day) <= window)

    return near


def found_for(index: IncidentIndex, entry: Entry, k: int) -> list[Incident]:
    found = index.search(entry.text, k, skip=same_event(entry))
    if any(incident.report == _report(entry) for incident in found):
        raise RuntimeError(f"{entry.id} found an incident from its own report")
    return found


def same_kind(index: IncidentIndex, queries: Sequence[Entry]) -> list[KindScore]:
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for query in queries:
        top = found_for(index, query, 1)
        wanted = kind(query.problem_type)
        counts[wanted][0] += 1
        counts[wanted][1] += bool(top) and wanted in {kind(t) for t in top[0].problem_types}
    return [KindScore(name, n, hits) for name, (n, hits) in sorted(counts.items())]


def mean_over_kinds(scores: Sequence[KindScore]) -> float:
    return float(np.mean([ratio(s.same_kind, s.queries) for s in scores]))


def choose(table: Sequence[tuple[float, float]]) -> float:
    """The bonus with the largest mean at three decimals; a tie goes to the smaller bonus."""
    return max(table, key=lambda row: (round(row[1], MEAN_DECIMALS), -row[0]))[0]


def quotes_its_entries(said: str, cited: CitedIncident | None) -> bool:
    """Every citation in the summary closes a sentence that is exactly the text of the entry it
    cites, from the incident told."""
    texts = {} if cited is None else {
        c.n: c.entry.text.strip().rstrip(". ") for c in (*cited.happened, *cited.resolved)}
    quotes = QUOTE.findall(said)
    return (len(quotes) == len(CITATION.findall(said))
            and all(texts.get(int(n)) == text for text, n in quotes))


def scored(verdicts: dict[str, Any], expected: Sequence[str]) -> dict[str, Any]:
    """The share of entries whose top incident is relevant and whose summary is supported; the
    file must hold exactly the expected sample, each entry with both verdicts."""
    entries = verdicts["entries"]
    if sorted(e["id"] for e in entries) != sorted(expected):
        raise ValueError(f"{INCIDENTS_EVAL_FILE.name} does not hold the seeded sample")
    unjudged = [e["id"] for e in entries if any(not isinstance(e[v], bool) for v in VERDICTS)]
    if unjudged:
        raise ValueError(f"entries {unjudged} need {' and '.join(VERDICTS)} as true or false")
    return {"judged": len(entries),
            "relevant_top_incident": ratio(sum(e["relevant"] for e in entries), len(entries)),
            "supported_summary": ratio(sum(e["supported"] for e in entries), len(entries))}


def _training_entries(store_path: Path) -> list[Entry]:
    store = Store(store_path, settings.max_field_entries)
    try:
        return store.training_entries()
    finally:
        store.close()


def tune(store_path: Path) -> None:
    entries = _training_entries(store_path)
    queries = tuning_queries(entries, judged_sample(entries))
    print(f"{len(queries)} queries from training wells; mean over kinds of the top incident "
          "having the query's kind of trouble\n\n| Problem type bonus | Mean | Per kind |\n"
          "| --- | --- | --- |")
    table = []
    for bonus in PROBLEM_TYPE_GRID:
        scores = same_kind(IncidentIndex(entries, bonus), queries)
        table.append((bonus, mean_over_kinds(scores)))
        per_kind = ", ".join(f"{s.kind} {s.same_kind}/{s.queries}" for s in scores)
        print(f"| {bonus} | {table[-1][1]:.3f} | {per_kind} |")
    print(f"\nChosen: {choose(table)}")


def _shown(entry: Entry, found: Sequence[CitedIncident]) -> dict[str, Any]:
    said = summary(found)
    return {"id": entry.id, "date": entry.date, "problem_type": entry.problem_type,
            "text": entry.text, "summary": said,
            "quotes_its_entries": quotes_its_entries(said, found[0] if found else None),
            "incidents": [{"report": c.incident.report, "date": c.incident.date,
                           "wellbore": c.incident.wellbore,
                           "happened": [asdict(x) for x in c.happened],
                           "resolved": [asdict(x) for x in c.resolved]} for c in found]}


def sample(store_path: Path) -> None:
    entries = _training_entries(store_path)
    index = IncidentIndex(entries)
    judged = judged_sample(entries)
    print(json.dumps({"seed": SEED, "population": sum(e.problem for e in entries),
                      "sample": len(judged)}))
    for entry in judged:
        print(json.dumps(_shown(entry, cite(found_for(index, entry, INCIDENTS)))))


def score(store_path: Path) -> None:
    verdicts = json.loads(INCIDENTS_EVAL_FILE.read_text())
    expected = [e.id for e in judged_sample(_training_entries(store_path))]
    verdicts["results"] = scored(verdicts, expected)
    INCIDENTS_EVAL_FILE.write_text(json.dumps(verdicts, indent=1) + "\n")
    print(json.dumps(verdicts["results"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("tune", "sample", "score"):
        commands.add_parser(name).add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    {"tune": tune, "sample": sample, "score": score}[args.command](args.store)


if __name__ == "__main__":
    main()
