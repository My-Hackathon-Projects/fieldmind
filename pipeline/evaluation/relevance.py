"""Incident relevance: a classifier trained on distil labs scores each incident the index finds for
a crew-flagged entry; the incidents are reranked by it and the top one is shown only past a
threshold. The definition of relevant is the one under "gate" > "about" in
results/incidents-eval.json; distil/relevance/job_description.json states it for the models.

Splits, by whole wells. Validation: the four validation slots (problem_alerts.VALIDATION_SLOTS).
Train: every other training well. Test wells: only test-predict, test-sample and test-score, once.
Candidates: the CANDIDATES incidents the index finds for an entry, its own report and the same
event left out as in pipeline.evaluation.incidents. A train-well entry's candidates also leave out
incidents on validation wells, so no validation-well text is in any training row.

export     into --out: judged/test.jsonl, the judged training-well pairs with their verdicts
           (the entries under "entries" and "gate" > "entries", each with its top incident);
           seeds.jsonl, those whose entry is on a train well, as train rows;
           validation/traces.jsonl and validation/pairs.jsonl, every candidate of a seeded
           sample of VALIDATION_QUERIES crew-flagged validation-well entries (queries.json) and
           which entry and incident each pair is; train/traces.jsonl, every candidate of every
           crew-flagged train-well entry, without the seed pairs.
spot-sample  a seeded sample of SPOT_SAMPLE validation pairs the teacher labelled, as text with no
           label, to judge blind.
agreement  joins the blind verdicts (--verdicts, a JSON list of {"n", "relevant", "reason"}) to
           the teacher's labels and records both under "relevance" > "teacher_check".
predict    P(relevant) of every pair of a pairs file, from a local llama-server running a student
           GGUF, in the pairs' order, with a record of the model file.
select     chooses the student and the gate on the validation pairs with the teacher's labels,
           before any test-well entry is scored. Each validation query's incidents are reranked by
           P(relevant), ties kept in the index's order, and the top one is shown when its
           P(relevant) is at least the threshold, for thresholds 0.01 to 0.99 in steps of 0.01.
           Precision: the share of shown top incidents the teacher labelled relevant. Coverage: the
           share of validation queries shown; a query with a candidate the relabelling dropped is
           left out. Rule, written before any student was scored: a student's gate is the smallest
           threshold with at least MIN_SHOWN shown and precision of at least MIN_PRECISION; the
           student whose gate shows the most queries wins, and a tie goes to the smaller student.
           A student with a gate beats one without. With no gate for either, the student and
           threshold with the highest precision at MIN_SHOWN or more shown are taken (ties to more
           coverage, then to the smaller student) only so the test wells are scored once for the
           record; that gate is not adopted.
test-predict  the chosen student's P(relevant) for every candidate of every crew-flagged
           test-well entry; incidents still come from training wells only. Refused when the model
           file is not the chosen student's or the test wells were scored already.
test-sample  a seeded sample of up to TEST_SAMPLE_SIZE test-well entries whose reranked top
           incident passes the chosen gate, as text to judge blind, with no probability.
test-score  coverage over every crew-flagged test-well entry and precision over the judged sample,
           each with its Wilson 95% interval, next to the earlier gate and the earlier 20-case
           check, under "relevance" > "test_wells". The reranker is adopted only when the judged
           precision is at least ADOPTION_PRECISION.

Run on a copy of the store:
  python -m pipeline.evaluation.relevance export --store <copy>/fieldmind.chdb --out <folder>
  python -m pipeline.evaluation.relevance spot-sample --pairs <folder>/validation/pairs.jsonl \
      --labelled <relabelled test.jsonl>
  python -m pipeline.evaluation.relevance agreement --pairs ... --labelled ... --verdicts <file> \
      --commit <sha>
  python -m pipeline.evaluation.relevance predict --pairs ... --model <gguf> --port <port> \
      --out <predictions.jsonl>
  python -m pipeline.evaluation.relevance select --pairs ... --labelled ... \
      --queries <folder>/validation/queries.json --student <name>=<predictions.jsonl> \
      (smallest first) --commit <sha>
  python -m pipeline.evaluation.relevance test-predict --store ... --model <gguf> --port <port> \
      --out <test folder>
  python -m pipeline.evaluation.relevance test-sample --store ... --out <test folder>
  python -m pipeline.evaluation.relevance test-score --store ... --out <test folder> \
      --verdicts <file> --commit <sha>
"""

import argparse
import asyncio
import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from pipeline.config import DISTIL_DIR
from pipeline.data.distil_export import message_row, read_rows
from pipeline.data.relevance import RELEVANCE_LABELS, RELEVANT, label, pair_text
from pipeline.data.split import well_slot
from pipeline.digest import sha256_file
from pipeline.evaluation.classification import ratio
from pipeline.evaluation.incidents import (
    GRID,
    INCIDENTS_EVAL_FILE,
    MEAN_DECIMALS,
    SEED,
    TEST_SAMPLE_SIZE,
    _interval,
    _read,
    _training_entries,
    _write,
    judged_sample,
    same_event,
)
from pipeline.evaluation.local_eval import Endpoint, client
from pipeline.evaluation.problem_alerts import (
    VALIDATION_SLOTS,
    read_model_record,
    write_model_record,
)
from pipeline.inference.chat import CHAT_PATH, label_probability, scored_request_body
from pipeline.inference.llama_server import new_api_key, open_log, running_server
from server.incidents import Incident, IncidentIndex, incidents
from server.store import Entry, Store, split_id

CANDIDATES = 10
EARLIER_ENTRIES = 2
VALIDATION_QUERIES = 200
SPOT_SAMPLE = 50
RESULTS_KEY = "relevance"
JOB_DESCRIPTION = DISTIL_DIR / "relevance" / "job_description.json"
MIN_PRECISION = 0.70
# A gate must show at least a tenth of the 200 validation queries, so its precision is not read
# off a handful of incidents.
MIN_SHOWN = 20
ADOPTION_PRECISION = 0.70
# Thresholds kept in the results file; the full grid is printed.
RECORDED_STEP = 5
# One request at a time: the server's CONTEXT_TOKENS of key-value cache is shared by its slots,
# and four pairs of up to about 1,300 tokens each at once overflowed it.
SCORING_CONCURRENCY = 1
PREDICTIONS = "predictions.jsonl"
PAIRS = "pairs.jsonl"
QUERIES = "queries.json"


@dataclass(frozen=True)
class Pair:
    """One entry and one incident found for it; rank is the index's order, from 1."""
    query: str
    rank: int
    incident: str
    report: str
    text: str


def incident_key(incident: Incident) -> str:
    return incident.happened[0].id


def earlier_texts(entries: Iterable[Entry], n: int = EARLIER_ENTRIES) -> dict[str, list[str]]:
    """The texts of up to n entries before each entry in its report, oldest first."""
    reports: dict[str, list[Entry]] = defaultdict(list)
    for entry in entries:
        reports[split_id(entry.id)[0]].append(entry)
    earlier: dict[str, list[str]] = {}
    for rows in reports.values():
        rows.sort(key=lambda e: split_id(e.id)[1])
        for i, entry in enumerate(rows):
            earlier[entry.id] = [e.text for e in rows[max(0, i - n):i]]
    return earlier


def on_validation_well(wellbore: str) -> bool:
    return well_slot(wellbore) in VALIDATION_SLOTS


def candidates(index: IncidentIndex, entry: Entry, earlier: Sequence[str],
               skip: Callable[[Incident], bool] | None = None) -> list[Pair]:
    """The incidents found for the entry, best first, as pairs; the same event is left out and
    skip leaves out more."""
    near = same_event(entry)
    found = index.search(entry.text, CANDIDATES,
                         skip=near if skip is None else lambda i: near(i) or skip(i))
    if any(incident.report == split_id(entry.id)[0] for incident in found):
        raise RuntimeError(f"{entry.id} found an incident from its own report")
    return [Pair(entry.id, rank, incident_key(incident), incident.report,
                 pair_text(entry.text, earlier, [e.text for e in incident.happened],
                           [e.text for e in incident.resolved]))
            for rank, incident in enumerate(found, start=1)]


def train_candidates(index: IncidentIndex, entry: Entry, earlier: Sequence[str]) -> list[Pair]:
    return candidates(index, entry, earlier, skip=lambda i: on_validation_well(i.wellbore))


def judged_pairs(index: IncidentIndex, entries: Sequence[Entry], earlier: Mapping[str, list[str]],
                 verdicts: Mapping[str, Any]) -> list[tuple[Pair, bool, str]]:
    """Each judged entry's top incident as a pair, with the verdict and the entry's wellbore. The
    verdict must be on the top incident the index finds now; an entry without one is left out."""
    by_id = {e.id: e for e in entries}
    judged = [*verdicts["entries"], *verdicts["gate"]["entries"]]
    out = []
    for verdict in judged:
        if verdict["top_incident"] is None:
            continue
        entry = by_id[verdict["id"]]
        top = candidates(index, entry, earlier[entry.id])[0]
        if top.report != verdict["top_incident"]:
            raise ValueError(f"{entry.id} was judged on {verdict['top_incident']}, "
                             f"but its top incident is now {top.report}")
        out.append((top, bool(verdict["relevant"]), entry.wellbore))
    return out


def _jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(row, ensure_ascii=False) + "\n" for row in rows]
    with open_log(path) as handle:
        handle.write("".join(lines))
    return len(lines)


def labelled_row(pair: Pair, *, relevant: bool) -> dict[str, Any]:
    return message_row(pair.text, label(relevant=relevant))


def trace(text: str) -> dict[str, Any]:
    """An unlabelled trace that ends on the user's turn, for the teacher to answer."""
    return {"messages": [{"role": "user", "content": text}]}


def validation_queries(entries: Sequence[Entry]) -> list[Entry]:
    pool = [e for e in entries if on_validation_well(e.wellbore)]
    return judged_sample(pool, VALIDATION_QUERIES, seed=SEED)


def export(store_path: Path, out: Path) -> None:
    entries = _training_entries(store_path)
    index = IncidentIndex(entries)
    earlier = earlier_texts(entries)
    verdicts = json.loads(INCIDENTS_EVAL_FILE.read_text())
    judged = judged_pairs(index, entries, earlier, verdicts)
    counts = {"judged": _jsonl(out / "judged" / "test.jsonl",
                               (labelled_row(p, relevant=r) for p, r, _ in judged))}
    seeds = [(p, r) for p, r, wellbore in judged if not on_validation_well(wellbore)]
    counts["seeds"] = _jsonl(out / "seeds.jsonl", (labelled_row(p, relevant=r) for p, r in seeds))
    queries = validation_queries(entries)
    validation = [p for e in queries for p in candidates(index, e, earlier[e.id])]
    (out / "validation").mkdir(parents=True, exist_ok=True)
    with open_log(out / "validation" / "queries.json") as handle:
        handle.write(json.dumps([e.id for e in queries]) + "\n")
    counts["validation_queries"] = len(queries)
    counts["validation_pairs"] = _jsonl(out / "validation" / "pairs.jsonl", map(asdict, validation))
    _jsonl(out / "validation" / "traces.jsonl", (trace(p.text) for p in validation))
    seeded = {p.text for p, _ in seeds}
    train = [p for e in entries if e.problem and not on_validation_well(e.wellbore)
             for p in train_candidates(index, e, earlier[e.id]) if p.text not in seeded]
    counts["train_pairs"] = _jsonl(out / "train" / "traces.jsonl", (trace(p.text) for p in train))
    print(json.dumps(counts))


def read_pairs(path: Path) -> list[Pair]:
    return [Pair(**json.loads(line)) for line in path.read_text().splitlines()]


def teacher_labels(pairs: Sequence[Pair], labelled: Path) -> dict[tuple[str, str], bool]:
    """Whether the teacher answered relevant, by entry and incident, joined on the pair text.
    A pair the relabelling dropped has no label."""
    answers = {row.user: row.answer for row in read_rows(labelled)}
    return {(p.query, p.incident): answers[p.text] == RELEVANT for p in pairs if p.text in answers}


def spot_pairs(pairs: Sequence[Pair], labels: Mapping[tuple[str, str], bool]) -> list[Pair]:
    labelled = [p for p in pairs if (p.query, p.incident) in labels]
    rng = np.random.default_rng(SEED)
    chosen = rng.choice(len(labelled), size=min(SPOT_SAMPLE, len(labelled)), replace=False)
    return [labelled[int(i)] for i in sorted(chosen)]


def spot_sample(pairs_path: Path, labelled: Path) -> None:
    pairs = read_pairs(pairs_path)
    for n, pair in enumerate(spot_pairs(pairs, teacher_labels(pairs, labelled)), start=1):
        print(json.dumps({"n": n, "text": pair.text}, ensure_ascii=False))


def cohen_kappa(a: Sequence[bool], b: Sequence[bool]) -> float:
    agree = ratio(sum(x == y for x, y in zip(a, b, strict=True)), len(a))
    p_a, p_b = ratio(sum(a), len(a)), ratio(sum(b), len(b))
    chance = p_a * p_b + (1 - p_a) * (1 - p_b)
    return ratio(agree - chance, 1 - chance)


def agreement_record(spot: Sequence[Pair], labels: Mapping[tuple[str, str], bool],
                     verdicts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The blind verdicts next to the teacher's labels: agreement, kappa, and how often each
    side's relevant is the other's."""
    if sorted(v["n"] for v in verdicts) != list(range(1, len(spot) + 1)):
        raise ValueError(f"need one verdict for each of the {len(spot)} spot-check pairs")
    judge = [bool(v["relevant"]) for v in sorted(verdicts, key=lambda v: v["n"])]
    teacher = [labels[(p.query, p.incident)] for p in spot]
    agree = sum(x == y for x, y in zip(judge, teacher, strict=True))
    both = sum(x and y for x, y in zip(judge, teacher, strict=True))
    return {"pairs": len(spot), "agree": agree,
            "agreement": round(ratio(agree, len(spot)), MEAN_DECIMALS),
            "agreement_wilson": _interval(agree, len(spot)),
            "cohen_kappa": round(cohen_kappa(judge, teacher), MEAN_DECIMALS),
            "judge_relevant": sum(judge), "teacher_relevant": sum(teacher),
            "both_relevant": both,
            "teacher_relevant_judged_relevant": round(ratio(both, sum(teacher)), MEAN_DECIMALS),
            "entries": [{"n": v["n"], "query": p.query, "incident": p.incident,
                         "relevant": bool(v["relevant"]), "teacher": t, "reason": v["reason"]}
                        for v, p, t in zip(sorted(verdicts, key=lambda v: v["n"]), spot,
                                           teacher, strict=True)]}


def agreement(pairs_path: Path, labelled: Path, verdicts_path: Path, commit: str) -> None:
    pairs = read_pairs(pairs_path)
    labels = teacher_labels(pairs, labelled)
    record = agreement_record(spot_pairs(pairs, labels), labels,
                              json.loads(verdicts_path.read_text()))
    results = json.loads(INCIDENTS_EVAL_FILE.read_text())
    results.setdefault(RESULTS_KEY, {})["teacher_check"] = {"commit": commit, **record}
    _write(results)
    print(json.dumps({k: v for k, v in record.items() if k != "entries"}))


def system_prompt() -> str:
    return str(json.loads(JOB_DESCRIPTION.read_text())["task_description"])


async def probabilities(texts: Sequence[str], endpoint: Endpoint, system: str,
                        concurrency: int = SCORING_CONCURRENCY) -> list[float]:
    """P(relevant) of each pair text, in order, with at most concurrency requests in flight."""
    limit = asyncio.Semaphore(concurrency)
    async with client(endpoint) as http:
        async def one(text: str) -> float:
            async with limit:
                body = scored_request_body(system, text, RELEVANCE_LABELS)
                response = await http.post(f"{endpoint.url}{CHAT_PATH}", json=body)
                response.raise_for_status()
                return label_probability(response.json(), RELEVANT, RELEVANCE_LABELS)

        return list(await asyncio.gather(*(one(text) for text in texts)))


def score_pairs(pairs: Sequence[Pair], model: Path, port: int, out: Path) -> None:
    key = new_api_key()
    with running_server(model, port, key, out.with_suffix(".log")) as url:
        scored = asyncio.run(probabilities([p.text for p in pairs], Endpoint(url, key),
                                           system_prompt()))
    _jsonl(out, ({"query": p.query, "incident": p.incident, "p_relevant": x}
                 for p, x in zip(pairs, scored, strict=True)))
    write_model_record(out, model)


def read_probabilities(path: Path, pairs: Sequence[Pair]) -> dict[tuple[str, str], float]:
    """P(relevant) by entry and incident; the file must hold exactly the pairs, in order."""
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if [(r["query"], r["incident"]) for r in rows] != [(p.query, p.incident) for p in pairs]:
        raise ValueError(f"{path} does not hold the pairs in their order")
    return {(r["query"], r["incident"]): float(r["p_relevant"]) for r in rows}


@dataclass(frozen=True)
class Ranked:
    """A query's top incident after reranking and its P(relevant); None when nothing was found."""
    query: str
    top: Pair | None
    p_relevant: float


def reranked(pairs: Sequence[Pair], p: Mapping[tuple[str, str], float],
             queries: Sequence[str]) -> list[Ranked]:
    found: dict[str, list[Pair]] = defaultdict(list)
    for pair in pairs:
        found[pair.query].append(pair)
    out = []
    for query in queries:
        ranked = sorted(found.get(query, []), key=lambda pair: pair.rank)
        if not ranked:
            out.append(Ranked(query, None, 0.0))
            continue
        top = max(ranked, key=lambda pair: p[(pair.query, pair.incident)])
        out.append(Ranked(query, top, p[(top.query, top.incident)]))
    return out


def shown(ranked: Ranked, threshold: float) -> bool:
    return ranked.top is not None and ranked.p_relevant >= threshold


@dataclass(frozen=True)
class Gate:
    threshold: float
    shown: int
    relevant: int
    queries: int

    @property
    def coverage(self) -> float:
        return ratio(self.shown, self.queries)

    @property
    def precision(self) -> float:
        return ratio(self.relevant, self.shown)


def gate_rows(ranked: Sequence[Ranked], labels: Mapping[tuple[str, str], bool]) -> list[Gate]:
    rows = []
    for threshold in GRID:
        tops = [r.top for r in ranked if r.top is not None and shown(r, threshold)]
        rows.append(Gate(threshold, len(tops), sum(labels[(t.query, t.incident)] for t in tops),
                         len(ranked)))
    return rows


def student_gate(rows: Sequence[Gate]) -> Gate | None:
    """The smallest threshold with MIN_SHOWN shown and precision of at least MIN_PRECISION."""
    passing = [r for r in rows if r.shown >= MIN_SHOWN and r.precision >= MIN_PRECISION]
    return min(passing, key=lambda r: r.threshold, default=None)


@dataclass(frozen=True)
class Choice:
    student: str
    gate: Gate
    cleared: bool


def choose_student(tables: Sequence[tuple[str, Sequence[Gate]]]) -> Choice:
    """The rule in the module docstring; tables are given smallest student first."""
    gates = [(i, name, gate) for i, (name, rows) in enumerate(tables)
             if (gate := student_gate(rows)) is not None]
    if gates:
        _, name, gate = max(gates, key=lambda g: (g[2].shown, -g[0]))
        return Choice(name, gate, cleared=True)
    eligible = [(i, name, row) for i, (name, rows) in enumerate(tables) for row in rows
                if row.shown >= MIN_SHOWN]
    if not eligible:
        raise ValueError(f"no student shows {MIN_SHOWN} validation queries at any threshold")
    _, name, row = max(eligible, key=lambda c: (c[2].precision, c[2].coverage, -c[0]))
    return Choice(name, row, cleared=False)


def gate_out(gate: Gate) -> dict[str, Any]:
    return {**asdict(gate), "coverage": round(gate.coverage, MEAN_DECIMALS),
            "precision": round(gate.precision, MEAN_DECIMALS),
            "precision_wilson": _interval(gate.relevant, gate.shown)}


def complete_queries(pairs: Sequence[Pair], queries: Sequence[str],
                     labels: Mapping[tuple[str, str], bool]) -> list[str]:
    """The queries whose every candidate has a teacher label."""
    missing = {p.query for p in pairs if (p.query, p.incident) not in labels}
    return [q for q in queries if q not in missing]


def _print_gates(name: str, rows: Sequence[Gate]) -> None:
    print(f"\n{name}\n| Threshold | Shown | Coverage | Precision | Wilson 95% |\n"
          "| --- | --- | --- | --- | --- |")
    for row in rows:
        print(f"| {row.threshold:.2f} | {row.shown}/{row.queries} | {row.coverage:.3f} | "
              f"{row.relevant}/{row.shown} {row.precision:.3f} | "
              f"{_interval(row.relevant, row.shown)} |")


def select(pairs_path: Path, queries_path: Path, labelled: Path,
           students: Sequence[tuple[str, Path]], commit: str) -> None:
    pairs = read_pairs(pairs_path)
    labels = teacher_labels(pairs, labelled)
    queries = complete_queries(pairs, json.loads(queries_path.read_text()), labels)
    first = [r.top for r in reranked(pairs, {(p.query, p.incident): -p.rank for p in pairs},
                                     queries) if r.top is not None]
    index_relevant = sum(labels[(t.query, t.incident)] for t in first)
    tables = []
    record: dict[str, Any] = {"commit": commit, "queries": len(queries),
                              "left_out": len(json.loads(queries_path.read_text())) - len(queries),
                              "min_precision": MIN_PRECISION, "min_shown": MIN_SHOWN,
                              "index_top_incident": {
                                  "relevant": index_relevant, "found": len(first),
                                  "precision": round(ratio(index_relevant, len(first)),
                                                     MEAN_DECIMALS),
                                  "precision_wilson": _interval(index_relevant, len(first))},
                              "students": {}}
    for name, predictions in students:
        rows = gate_rows(reranked(pairs, read_probabilities(predictions, pairs), queries), labels)
        tables.append((name, rows))
        _print_gates(name, rows)
        gate = student_gate(rows)
        record["students"][name] = {
            "model_sha256": read_model_record(predictions).model_sha256,
            "gate": None if gate is None else gate_out(gate),
            "rows": [gate_out(r) for i, r in enumerate(rows, start=1) if i % RECORDED_STEP == 0]}
    choice = choose_student(tables)
    record["chosen"] = {"student": choice.student, "cleared": choice.cleared,
                        **gate_out(choice.gate)}
    results = json.loads(INCIDENTS_EVAL_FILE.read_text())
    results.setdefault(RESULTS_KEY, {})["selection"] = record
    _write(results)
    print(f"\nIndex top incident: {json.dumps(record['index_top_incident'])}")
    print(f"Chosen: {json.dumps(record['chosen'])}")


def _results() -> dict[str, Any]:
    results: dict[str, Any] = json.loads(INCIDENTS_EVAL_FILE.read_text())
    return results


def _chosen() -> dict[str, Any]:
    selection = _results().get(RESULTS_KEY, {}).get("selection")
    if selection is None:
        raise ValueError(f"{INCIDENTS_EVAL_FILE.name} has no chosen gate; run select first")
    chosen: dict[str, Any] = selection["chosen"]
    return {**chosen, "model_sha256": selection["students"][chosen["student"]]["model_sha256"]}


def test_queries(store_path: Path) -> list[Entry]:
    return [e for e in _read(store_path, Store.test_entries) if e.problem]


def test_predict(store_path: Path, model: Path, port: int, out: Path) -> None:
    if "test_wells" in _results().get(RESULTS_KEY, {}):
        raise ValueError("the test wells were scored already; they are scored once")
    chosen = _chosen()
    if sha256_file(model) != chosen["model_sha256"]:
        raise ValueError(f"{model} is not the chosen student {chosen['student']}")
    index = IncidentIndex(_training_entries(store_path))
    queries = test_queries(store_path)
    earlier = earlier_texts(_read(store_path, Store.test_entries))
    pairs = [p for e in queries for p in candidates(index, e, earlier[e.id])]
    out.mkdir(parents=True, exist_ok=True)
    with open_log(out / QUERIES) as handle:
        handle.write(json.dumps([e.id for e in queries]) + "\n")
    _jsonl(out / PAIRS, map(asdict, pairs))
    score_pairs(pairs, model, port, out / PREDICTIONS)
    print(json.dumps({"queries": len(queries), "pairs": len(pairs)}))


def _test_ranked(out: Path) -> list[Ranked]:
    pairs = read_pairs(out / PAIRS)
    if read_model_record(out / PREDICTIONS).model_sha256 != _chosen()["model_sha256"]:
        raise ValueError(f"{out / PREDICTIONS} is not from the chosen student")
    return reranked(pairs, read_probabilities(out / PREDICTIONS, pairs),
                    json.loads((out / QUERIES).read_text()))


def held_out_judged(queries: Sequence[Entry], ranked: Sequence[Ranked],
                    threshold: float) -> list[Entry]:
    """The seeded sample of the queries whose reranked top incident passes the gate."""
    passing = {r.query for r in ranked if shown(r, threshold)}
    pool = [e for e in queries if e.id in passing]
    return judged_sample(pool, min(TEST_SAMPLE_SIZE, len(pool)))


def test_sample(store_path: Path, out: Path) -> None:
    ranked = {r.query: r for r in _test_ranked(out)}
    found = {incident_key(i): i for i in incidents(_training_entries(store_path))}
    for entry in held_out_judged(test_queries(store_path), list(ranked.values()),
                                 _chosen()["threshold"]):
        top = ranked[entry.id].top
        if top is None:
            raise RuntimeError(f"{entry.id} passed the gate with no incident")
        incident = found[top.incident]
        print(json.dumps({"id": entry.id, "date": entry.date, "problem_type": entry.problem_type,
                          "text": entry.text,
                          "top_incident": {"report": incident.report, "date": incident.date,
                                           "wellbore": incident.wellbore,
                                           "happened": [e.text for e in incident.happened],
                                           "logged_next": [e.text for e in incident.resolved]}},
                         ensure_ascii=False))


def test_score(store_path: Path, out: Path, verdicts_path: Path, commit: str) -> None:
    results = _results()
    chosen = _chosen()
    ranked = _test_ranked(out)
    judged = held_out_judged(test_queries(store_path), ranked, chosen["threshold"])
    tops = {r.query: r.top.report for r in ranked if r.top is not None}
    verdicts = json.loads(verdicts_path.read_text())
    if sorted(v["id"] for v in verdicts) != sorted(e.id for e in judged):
        raise ValueError("the verdicts are not the seeded test-well sample")
    moved = [v["id"] for v in verdicts if v["top_incident"] != tops[v["id"]]]
    if moved:
        raise ValueError(f"entries {moved} were judged on another top incident than they have")
    count = sum(shown(r, chosen["threshold"]) for r in ranked)
    hits = sum(bool(v["relevant"]) for v in verdicts)
    precision = ratio(hits, len(verdicts))
    earlier_gate = results["gate"]["test_wells"]
    record = {"commit": commit, "student": chosen["student"], "threshold": chosen["threshold"],
              "queries": len(ranked), "shown": count,
              "coverage": round(ratio(count, len(ranked)), MEAN_DECIMALS),
              "coverage_wilson": _interval(count, len(ranked)), "judged": len(verdicts),
              "relevant": hits, "precision": round(precision, MEAN_DECIMALS),
              "precision_wilson": _interval(hits, len(verdicts)),
              "adoption_precision": ADOPTION_PRECISION,
              "adopted": precision >= ADOPTION_PRECISION,
              "earlier_gate": {k: earlier_gate[k] for k in (
                  "shown", "queries", "relevant", "judged", "precision", "precision_wilson")},
              "earlier_check": {"relevant": round(results["results"]["relevant_top_incident"]
                                                  * results["results"]["judged"]),
                                "judged": results["results"]["judged"]},
              "entries": [{"id": v["id"], "top_incident": v["top_incident"],
                           "relevant": bool(v["relevant"]), "reason": v["reason"]}
                          for v in sorted(verdicts, key=lambda v: v["id"])]}
    results.setdefault(RESULTS_KEY, {})["test_wells"] = record
    _write(results)
    print(json.dumps({k: v for k, v in record.items() if k != "entries"}))


def _student(value: str) -> tuple[str, Path]:
    name, _, path = value.partition("=")
    if not name or not path:
        raise argparse.ArgumentTypeError(f"expected <name>=<predictions.jsonl>, got {value!r}")
    return name, Path(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    exporting = commands.add_parser("export")
    exporting.add_argument("--store", type=Path, required=True)
    exporting.add_argument("--out", type=Path, required=True)
    for name in ("spot-sample", "agreement", "select"):
        command = commands.add_parser(name)
        command.add_argument("--pairs", type=Path, required=True)
        command.add_argument("--labelled", type=Path, required=True,
                             help="the teacher-labelled test.jsonl of the validation pairs")
        if name != "spot-sample":
            command.add_argument("--commit", required=True)
        if name == "agreement":
            command.add_argument("--verdicts", type=Path, required=True)
        if name == "select":
            command.add_argument("--queries", type=Path, required=True)
            command.add_argument("--student", type=_student, action="append", required=True,
                                 help="<name>=<predictions.jsonl>, smallest student first")
    predicting = commands.add_parser("predict")
    predicting.add_argument("--pairs", type=Path, required=True)
    for name in ("test-predict", "test-sample", "test-score"):
        command = commands.add_parser(name)
        command.add_argument("--store", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True, help="the test-well folder")
        if name == "test-score":
            command.add_argument("--verdicts", type=Path, required=True)
            command.add_argument("--commit", required=True)
    for command in (predicting, commands.choices["test-predict"]):
        command.add_argument("--model", type=Path, required=True)
        command.add_argument("--port", type=int, required=True)
    predicting.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run: dict[str, Callable[[argparse.Namespace], None]] = {
        "export": lambda a: export(a.store, a.out),
        "spot-sample": lambda a: spot_sample(a.pairs, a.labelled),
        "agreement": lambda a: agreement(a.pairs, a.labelled, a.verdicts, a.commit),
        "select": lambda a: select(a.pairs, a.queries, a.labelled, a.student, a.commit),
        "predict": lambda a: score_pairs(read_pairs(a.pairs), a.model, a.port, a.out),
        "test-predict": lambda a: test_predict(a.store, a.model, a.port, a.out),
        "test-sample": lambda a: test_sample(a.store, a.out),
        "test-score": lambda a: test_score(a.store, a.out, a.verdicts, a.commit),
    }
    run[args.command](args)

if __name__ == "__main__":
    main()
