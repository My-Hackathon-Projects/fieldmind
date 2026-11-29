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

A match gate would show the top incident as a strong match only past a similarity: the TF-IDF
cosine over character n-grams between the entry and the incident's entry most like it
(server.incidents.IncidentIndex.similarity), from 0 to 1 and comparable across entries. Precision
is the share of shown top incidents judged relevant; coverage, the share of the sample whose top
incident is shown. The gate was measured and not adopted: the app claims no match.
gate-sample  the judged sample extended to GATE_SAMPLE_SIZE entries with the same seed and
        population (the first SAMPLE_SIZE draws stay the judged 20): each new entry with its top
        incident and what the report logged next, and no similarity, so it is judged blind.
sweep   joins the similarities to the verdicts under "gate" in results/incidents-eval.json and
        sweeps thresholds from 0.01 to 0.99 in steps of 0.01, alone and with each second
        condition: the incident's crew problem type is one the entry's words point to
        (same_problem_type, as for the ranking bonus), or the two share an equipment word
        (equipment_word, EQUIPMENT_WORDS). Rule, fixed before the sweep was run: the smallest
        threshold whose precision on the training-well set is at least 0.80 (the Wilson lower
        bound is reported, not used), ties to higher coverage. A second condition is adopted only
        if, at its own threshold so chosen, coverage is at least and precision above the gate
        without one. No threshold of the plain gate reached 0.80, so the rule chose none; the
        user then chose SCORED_GATE from the table.
test-sample  scores SCORED_GATE once on the test wells: the crew-flagged test-well entries are
        the queries, incidents still come from training wells only. Prints a seeded sample of up
        to TEST_SAMPLE_SIZE entries whose top incident passes the gate, without similarities.
test-score  coverage over every crew-flagged test-well entry and precision over the judged
        sample, each with its Wilson 95% interval, under "gate" > "test_wells" in
        results/incidents-eval.json.

When scoring an entry, its own report and every incident of the same wellbore within three days
of its date are left out: the same ongoing event is not "last time".

Run on a copy of the store:
  python -m pipeline.evaluation.incidents tune --store <copy>/fieldmind.chdb
  python -m pipeline.evaluation.incidents sample --store <copy>/fieldmind.chdb
  python -m pipeline.evaluation.incidents score --store <copy>/fieldmind.chdb
  python -m pipeline.evaluation.incidents gate-sample --store <copy>/fieldmind.chdb
  python -m pipeline.evaluation.incidents sweep --store <copy>/fieldmind.chdb --commit <sha>
  python -m pipeline.evaluation.incidents test-sample --store <copy>/fieldmind.chdb
  python -m pipeline.evaluation.incidents test-score --store <copy>/fieldmind.chdb --commit <sha>
"""

import argparse
import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from pipeline.config import RESULTS_DIR
from pipeline.evaluation.classification import ratio
from pipeline.evaluation.significance import wilson
from server.drilltext import tokens
from server.incident_routes import INCIDENTS
from server.incident_summary import NOTHING_FOUND, Cited, CitedIncident, cite
from server.incidents import Incident, IncidentIndex
from server.prompts import written_date
from server.question import CIRCULATION_LOSS, MUD_LOSS, problem_types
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
GATE_SAMPLE_SIZE = 60
TEST_SAMPLE_SIZE = 40
GRID_STEP = 0.01
GRID = tuple(round(GRID_STEP * n, 2) for n in range(1, round(1 / GRID_STEP)))
MIN_PRECISION = 0.80
PLAIN = "none"
SAME_PROBLEM_TYPE = "same_problem_type"
EQUIPMENT_WORD = "equipment_word"
# The gate the user chose from the sweep and that was scored once on the test wells: a similarity
# of at least this and a shared equipment word. Not adopted (results/incidents-eval.json).
SCORED_GATE = 0.38
# Equipment named in the reports, as server.drilltext tokens; written before the sweep was run.
EQUIPMENT_WORDS = frozenset(token for name in (
    "top drive", "iron roughneck", "mud pump", "pump", "drill pipe", "casing", "wireline", "bha",
    "bit", "bits", "motor", "mwd", "lwd", "bop", "riser", "crane", "racker", "shaker", "choke",
    "kelly", "swivel", "elevator", "slips", "tong", "drawworks", "winch", "hose", "valve",
    "packer", "liner", "hanger", "wellhead", "compensator", "jar", "jars", "sensor", "cable",
    "generator", "manifold", "annular", "ram", "rams", "derrick", "standpipe", "seal", "catwalk",
    "fingerboard", "agitator") for token in tokens(name))
NOTHING_NEXT = "Next, the report logged nothing before the next problem."
NEXT_LOGGED = "Next, the report logged:"
# Trailing periods and spaces of an entry, so its citation closes the sentence.
SENTENCE_END = ". "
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
                  seed: int = SEED, more: int = 0) -> list[Entry]:
    """A seeded sample of the crew-flagged entries, in id order. more draws that many further
    entries from the rest with the same generator, so the first size entries stay the same."""
    flagged = sorted((e for e in entries if e.problem), key=lambda e: e.id)
    if size + more > len(flagged):
        raise ValueError(f"asked for {size + more} entries but only {len(flagged)} are "
                         "crew-flagged")
    rng = np.random.default_rng(seed)
    first = rng.choice(len(flagged), size=size, replace=False)
    rest = rng.choice(np.setdiff1d(np.arange(len(flagged)), first), size=more, replace=False)
    return [flagged[int(i)] for i in sorted([*first, *rest])]


def extended_sample(entries: Sequence[Entry]) -> list[Entry]:
    return judged_sample(entries, more=GATE_SAMPLE_SIZE - SAMPLE_SIZE)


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
    asked: Counter[str] = Counter()
    matched: Counter[str] = Counter()
    for query in queries:
        top = found_for(index, query, 1)
        wanted = kind(query.problem_type)
        asked[wanted] += 1
        matched[wanted] += bool(top) and wanted in {kind(t) for t in top[0].problem_types}
    return [KindScore(name, n, matched[name]) for name, n in sorted(asked.items())]


def mean_over_kinds(scores: Sequence[KindScore]) -> float:
    return float(np.mean([ratio(s.same_kind, s.queries) for s in scores]))


def choose(table: Sequence[tuple[float, float]]) -> float:
    """The bonus with the largest mean at three decimals; a tie goes to the smaller bonus."""
    return max(table, key=lambda row: (round(row[1], MEAN_DECIMALS), -row[0]))[0]


def sentence(entry: Entry) -> str:
    """The entry's text as written, without the marks that would end its sentence twice."""
    return entry.text.strip().rstrip(SENTENCE_END)


def quoted(cited: Cited) -> str:
    """The entry's text as written, closed by its citation."""
    return f"{sentence(cited.entry)} [{cited.n}]."


def told(cited: CitedIncident) -> str:
    """The summary the app spoke before it stopped claiming a match: the incident's first
    entry and the first entry its report logged after it, quoted and cited."""
    incident = cited.incident
    opening = (f"On {written_date(incident.date)} on {incident.wellbore}: "
               f"{quoted(cited.happened[0])}")
    following = (f"{NEXT_LOGGED} {quoted(cited.resolved[0])}" if cited.resolved
                 else NOTHING_NEXT)
    return f"{opening} {following}"


def quoted_summary(cited: Sequence[CitedIncident]) -> str:
    return told(cited[0]) if cited else NOTHING_FOUND


def equipment(text: str) -> frozenset[str]:
    return frozenset(tokens(text)) & EQUIPMENT_WORDS


def shares_equipment(text: str, incident: Incident) -> bool:
    return bool(equipment(text) & equipment(incident.text))


def quotes_its_entries(said: str, cited: CitedIncident | None) -> bool:
    """Every citation in the summary closes a sentence that is exactly the text of the entry it
    cites, from the incident told."""
    texts = {} if cited is None else {
        c.n: sentence(c.entry) for c in (*cited.happened, *cited.resolved)}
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


@dataclass(frozen=True)
class Measured:
    """The top incident of an entry and what the gate reads of it; no incident gives 0."""
    id: str
    top_incident: str | None
    similarity: float
    same_problem_type: bool
    equipment_word: bool

    def passes(self, threshold: float, condition: str) -> bool:
        extra = {PLAIN: True, SAME_PROBLEM_TYPE: self.same_problem_type,
                 EQUIPMENT_WORD: self.equipment_word}[condition]
        return self.top_incident is not None and self.similarity >= threshold and extra


@dataclass(frozen=True)
class GateRow:
    threshold: float
    condition: str
    shown: int
    relevant: int
    sample: int

    @property
    def coverage(self) -> float:
        return ratio(self.shown, self.sample)

    @property
    def precision(self) -> float:
        return ratio(self.relevant, self.shown)


def measured(index: IncidentIndex, entry: Entry) -> Measured:
    found = found_for(index, entry, 1)
    if not found:
        return Measured(entry.id, None, 0.0, same_problem_type=False, equipment_word=False)
    top = found[0]
    return Measured(entry.id, top.report, index.similarity(entry.text, top),
                    same_problem_type=bool(set(problem_types(entry.text)) & top.problem_types),
                    equipment_word=shares_equipment(entry.text, top))


def sweep_rows(cases: Sequence[Measured], relevant: dict[str, bool]) -> list[GateRow]:
    rows = []
    for condition in (PLAIN, SAME_PROBLEM_TYPE, EQUIPMENT_WORD):
        for threshold in GRID:
            shown = [c for c in cases if c.passes(threshold, condition)]
            rows.append(GateRow(threshold, condition, len(shown),
                                sum(relevant[c.id] for c in shown), len(cases)))
    return rows


def chosen_row(rows: Sequence[GateRow], condition: str) -> GateRow | None:
    """The smallest threshold reaching MIN_PRECISION, ties to higher coverage."""
    passing = [r for r in rows if r.condition == condition and r.shown
               and r.precision >= MIN_PRECISION]
    return min(passing, key=lambda r: (r.threshold, -r.coverage), default=None)


def choose_gate(rows: Sequence[GateRow]) -> GateRow | None:
    """The plain gate, or a second condition that raises precision at equal or better coverage;
    None when the plain gate reaches MIN_PRECISION at no threshold."""
    plain = chosen_row(rows, PLAIN)
    if plain is None:
        return None
    better = [row for condition in (SAME_PROBLEM_TYPE, EQUIPMENT_WORD)
              if (row := chosen_row(rows, condition)) is not None
              and row.coverage >= plain.coverage and row.precision > plain.precision]
    return max(better, key=lambda r: (r.coverage, r.precision), default=plain)


def relevance(judged: Sequence[dict[str, Any]], cases: Sequence[Measured]) -> dict[str, bool]:
    """Whether each case's top incident was judged relevant. The judged entries must be exactly
    the cases, each judged on the top incident it has now."""
    if sorted(e["id"] for e in judged) != sorted(c.id for c in cases):
        raise ValueError(f"{INCIDENTS_EVAL_FILE.name} does not hold the seeded sample")
    unjudged = [e["id"] for e in judged if not isinstance(e["relevant"], bool)]
    if unjudged:
        raise ValueError(f"entries {unjudged} need relevant as true or false")
    tops = {c.id: c.top_incident for c in cases}
    moved = [e["id"] for e in judged if e["top_incident"] != tops[e["id"]]]
    if moved:
        raise ValueError(f"entries {moved} were judged on another top incident than they have")
    return {e["id"]: e["relevant"] for e in judged}


def _interval(successes: int, trials: int) -> list[float] | None:
    return [round(x, MEAN_DECIMALS) for x in wilson(successes, trials)] if trials else None


def _row_out(row: GateRow) -> dict[str, Any]:
    return {**asdict(row), "coverage": round(row.coverage, MEAN_DECIMALS),
            "precision": round(row.precision, MEAN_DECIMALS),
            "precision_wilson": _interval(row.relevant, row.shown)}


def _read(store_path: Path, split: Callable[[Store], list[Entry]]) -> list[Entry]:
    store = Store(store_path, settings.max_field_entries)
    try:
        return split(store)
    finally:
        store.close()


def _training_entries(store_path: Path) -> list[Entry]:
    return _read(store_path, Store.training_entries)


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
    said = quoted_summary(found)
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


def _write(verdicts: dict[str, Any]) -> None:
    INCIDENTS_EVAL_FILE.write_text(json.dumps(verdicts, indent=1) + "\n")


def score(store_path: Path) -> None:
    verdicts = json.loads(INCIDENTS_EVAL_FILE.read_text())
    expected = [e.id for e in judged_sample(_training_entries(store_path))]
    verdicts["results"] = scored(verdicts, expected)
    _write(verdicts)
    print(json.dumps(verdicts["results"]))


def _to_judge(index: IncidentIndex, entry: Entry) -> dict[str, Any]:
    """The entry and its top incident as text to judge, with no similarity."""
    found = found_for(index, entry, 1)
    top = found[0] if found else None
    return {"id": entry.id, "date": entry.date, "problem_type": entry.problem_type,
            "text": entry.text,
            "top_incident": None if top is None else {
                "report": top.report, "date": top.date, "wellbore": top.wellbore,
                "happened": [e.text for e in top.happened],
                "logged_next": [e.text for e in top.resolved]}}


def gate_sample(store_path: Path) -> None:
    entries = _training_entries(store_path)
    index = IncidentIndex(entries)
    judged = {e.id for e in judged_sample(entries)}
    for entry in extended_sample(entries):
        if entry.id not in judged:
            print(json.dumps(_to_judge(index, entry)))


def _print_rows(rows: Sequence[GateRow]) -> None:
    print("| Condition | Threshold | Shown | Coverage | Precision | Wilson 95% |\n"
          "| --- | --- | --- | --- | --- | --- |")
    for row in rows:
        low_high = _interval(row.relevant, row.shown)
        print(f"| {row.condition} | {row.threshold:.2f} | {row.shown}/{row.sample} | "
              f"{row.coverage:.3f} | {row.relevant}/{row.shown} {row.precision:.3f} | "
              f"{low_high} |")


def sweep(store_path: Path, commit: str) -> None:
    entries = _training_entries(store_path)
    verdicts = json.loads(INCIDENTS_EVAL_FILE.read_text())
    index = IncidentIndex(entries)
    cases = [measured(index, entry) for entry in extended_sample(entries)]
    relevant = relevance([*verdicts["entries"], *verdicts["gate"]["entries"]], cases)
    rows = sweep_rows(cases, relevant)
    _print_rows(rows)
    best = {c: chosen_row(rows, c) for c in (PLAIN, SAME_PROBLEM_TYPE, EQUIPMENT_WORD)}
    gate = verdicts["gate"]
    gate["measured"] = [asdict(c) for c in cases]
    gate["chosen_per_condition"] = {c: None if r is None else _row_out(r) for c, r in best.items()}
    chosen = choose_gate(rows)
    gate["chosen"] = None if chosen is None else {**_row_out(chosen), "commit": commit}
    _write(verdicts)
    print(f"\nChosen: {None if chosen is None else json.dumps(_row_out(chosen))}")


def scored_gate(case: Measured) -> bool:
    """Whether the case passes the gate scored on the test wells."""
    return case.passes(SCORED_GATE, EQUIPMENT_WORD)


def held_out_judged(queries: Sequence[Entry], cases: Sequence[Measured]) -> list[Entry]:
    """The seeded sample of the queries whose top incident passes the gate; all if fewer."""
    shown = {c.id for c in cases if scored_gate(c)}
    passing = [e for e in queries if e.id in shown]
    return judged_sample(passing, min(TEST_SAMPLE_SIZE, len(passing)))


def _held_out(store_path: Path) -> tuple[IncidentIndex, list[Entry], list[Measured]]:
    index = IncidentIndex(_training_entries(store_path))
    queries = [e for e in _read(store_path, Store.test_entries) if e.problem]
    return index, queries, [measured(index, entry) for entry in queries]


def held_out_sample(store_path: Path) -> None:
    index, queries, cases = _held_out(store_path)
    for entry in held_out_judged(queries, cases):
        print(json.dumps(_to_judge(index, entry)))


def held_out_score(store_path: Path, commit: str) -> None:
    verdicts = json.loads(INCIDENTS_EVAL_FILE.read_text())
    _, queries, cases = _held_out(store_path)
    judged = {e.id for e in held_out_judged(queries, cases)}
    test = verdicts["gate"]["test_wells"]
    relevant = relevance(test["entries"], [c for c in cases if c.id in judged])
    shown, hits = sum(scored_gate(c) for c in cases), sum(relevant.values())
    test.update({"commit": commit, "threshold": SCORED_GATE,
                 "second_condition": EQUIPMENT_WORD, "queries": len(cases), "shown": shown,
                 "coverage": round(ratio(shown, len(cases)), MEAN_DECIMALS),
                 "coverage_wilson": _interval(shown, len(cases)), "judged": len(relevant),
                 "relevant": hits, "precision": round(ratio(hits, len(relevant)), MEAN_DECIMALS),
                 "precision_wilson": _interval(hits, len(relevant))})
    _write(verdicts)
    print(json.dumps({k: v for k, v in test.items() if k not in ("entries", "about")}))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    reading = {"tune": tune, "sample": sample, "score": score, "gate-sample": gate_sample,
               "test-sample": held_out_sample}
    recording = {"sweep": sweep, "test-score": held_out_score}
    for name in (*reading, *recording):
        command = commands.add_parser(name)
        command.add_argument("--store", type=Path, required=True)
        if name in recording:
            command.add_argument("--commit", required=True,
                                 help="the commit the result is recorded at")
    args = parser.parse_args()
    if args.command in recording:
        recording[args.command](args.store, args.commit)
    else:
        reading[args.command](args.store)


if __name__ == "__main__":
    main()
