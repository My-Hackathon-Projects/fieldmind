"""Ask Travis accuracy on 20 questions about training wells only: the test wells take no part.

draft   a seeded sample of training-well entries, each with the entries around it in its report,
        to read and write questions from. Wells whose questions chose the retrieval settings
        (server.retrieval: 15/9-19 ST2 and the slots F-5, F-7, F-9) are left out of it. The
        questions written from it are frozen in results/ask-eval.json before any run.
run     answers every question with each variant named, on a copy of the store and an answer
        llama-server this command starts on --port, and writes one JSON file per variant. Only
        the store's training-well entries are indexed and the question's wellbore names are read
        against the training wellbores only, so no test-well entry can be a source; every source
        and every line under it is checked to be a training-well entry.
blind   pools the answers of the run files, keeps one item per distinct (question, answer, cited
        sources), gives each a seeded random code and writes the judging sheet (code, question,
        expected kind, the frozen reference note, answer, the text of each cited source and the
        lines under it) and, to a separate file, the key from codes to variants.
score   joins the verdicts to the key and writes the counts, the paired comparison with the
        baseline and the decision for each variant into results/ask-eval.json.

Variants, each one change against the baseline:
  baseline  the current pipeline: server.api.ask_sources over server.retrieval.Retriever.
  rerank    the top RERANK_POOL entries by the current score with no cut-off, reranked by the
            TF-IDF cosine over character n-grams between the question and the entry's text (as
            server.incidents.IncidentIndex.similarity), then the best ASK_SOURCES with the same
            SOURCE_CUTOFF rule applied to the new scores.
  windows   report-day windows instead of single entries: each entry with WINDOW_BEFORE entries
            before and WINDOW_AFTER after it in its report is one retrieval unit, ranked by the
            current scoring over the window's joined text; up to ASK_SOURCES windows that share no
            entry are sent, each as its first entry with the rest as "then:" lines. At most
            ASK_SOURCES * (1 + FOLLOWING_ENTRIES) entries reach the model, the baseline's maximum,
            so the token budget is the same; the prompt tokens of every question are recorded.
  model B   a relevance classifier as the scorer of the rerank variant (Reranked takes any
            Scorer), run only when its model is supplied.

Judging protocol, fixed before any run. The judge (the agent running this experiment, a language
model) sees for each item only the judging sheet: question, expected kind, reference note, answer
and the cited sources' text, never the variant or the code key. The judge writes a verdict and a
one-line reason for every item before the key is read:
  correct   answers the question and every cited claim is supported by the source it cites.
  partial   every claim is supported but the answer misses part of what was asked, or answers
            from sources that only partly match the question (for example another date or event).
  wrong     a claim is not supported by its citation, or the question is not covered and the
            answer still answers it.
  declined  the fixed not-covered sentence, or a reply that only says the entries do not hold the
            information.
  failed    the answer model returned an error; no answer was shown.
A decline is a correct outcome for a not-covered question and a wrong-by-omission outcome for an
answerable one, counted separately from wrong.

Rule for keeping a variant, fixed before any run: keep it only if its correct outcomes (correct
verdicts plus declines on not-covered questions) rise and its wrong verdicts do not rise against
the baseline on the same 20 questions. The counts, the paired difference (questions only one side
gets right) and the exact McNemar p are reported; with 20 questions the result is indicative only.

Run on a copy of the store:
  python -m pipeline.evaluation.ask draft --store <copy>/fieldmind.chdb
  python -m pipeline.evaluation.ask run --store <copy>/fieldmind.chdb --out <dir> --port <port>
      --variants baseline rerank windows
  python -m pipeline.evaluation.ask blind --runs <dir>/*.json --sheet <sheet> --key <key>
  python -m pipeline.evaluation.ask score --runs <dir>/*.json --key <key> --verdicts <verdicts>
"""

import argparse
import asyncio
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Protocol

import httpx
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from pipeline.config import MODELS_DIR, RESULTS_DIR
from pipeline.data.split import well_slot
from pipeline.evaluation.significance import mcnemar
from pipeline.inference.llama_server import new_api_key, open_log, running_server
from server.api import ASK_SOURCES, EntryStore, ask_sources
from server.llm import CITED, LlmClient, ModelError
from server.prompts import Source, answer_input, load_prompts
from server.question import Question, parse_question
from server.retrieval import ANALYZER, NGRAM_RANGE, SOURCE_CUTOFF, Retriever
from server.settings import settings
from server.store import Entry, Store, split_id

ASK_EVAL_FILE = RESULTS_DIR / "ask-eval.json"
ANSWER_MODEL = MODELS_DIR / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
SEED = 20261129
TUNED_WELLBORES = frozenset({"NO 15/9-19 ST2"})
TUNED_SLOTS = frozenset({"NO 15/9-F-5", "NO 15/9-F-7", "NO 15/9-F-9"})
DRAFT_PROBLEMS = 30
DRAFT_ROUTINE = 15
DRAFT_MIN_CHARS = 60
NEIGHBOURS = 2
BASELINE, RERANK, WINDOWS = "baseline", "rerank", "windows"
VARIANTS = (BASELINE, RERANK, WINDOWS)
RERANK_POOL = 30
WINDOW_BEFORE = 1
WINDOW_AFTER = 1
ANSWERABLE, UNCOVERED = "answerable", "not covered"
CORRECT, PARTIAL, WRONG, DECLINED, FAILED = "correct", "partial", "wrong", "declined", "failed"
VERDICTS = (CORRECT, PARTIAL, WRONG, DECLINED, FAILED)
TOKENIZE_PATH = "/tokenize"
TOKENIZE_TIMEOUT_S = 30.0
CODE_SPACE = 10_000
P_DECIMALS = 3


class Scorer(Protocol):
    def __call__(self, question: Question, entries: Sequence[Entry]) -> Sequence[float]: ...


class CharSimilarity:
    """The TF-IDF cosine over character n-grams between the question and each entry's text."""

    def __init__(self, entries: Sequence[Entry]) -> None:
        self._vectorizer = TfidfVectorizer(analyzer=ANALYZER, ngram_range=NGRAM_RANGE,
                                           sublinear_tf=True)
        self._vectorizer.fit_transform(e.text for e in entries)

    def __call__(self, question: Question, entries: Sequence[Entry]) -> Sequence[float]:
        if not entries:
            return []
        query = self._vectorizer.transform([question.text]).T
        texts = self._vectorizer.transform([e.text for e in entries])
        return [float(score) for score in (texts @ query).toarray().ravel()]


class Reranked:
    """An entry search whose ask reranks the base retriever's top pool by a scorer."""

    def __init__(self, base: Retriever, scorer: Scorer, pool: int = RERANK_POOL) -> None:
        self._base = base
        self._scorer = scorer
        self._pool = pool

    def similar(self, text: str, k: int,
                wellbore: str | None = None) -> list[tuple[Entry, float]]:
        return self._base.similar(text, k, wellbore)

    def add(self, entry: Entry) -> None:
        self._base.add(entry)

    def ask(self, question: Question, k: int,
            wellbore: str | None = None) -> list[tuple[Entry, float]]:
        pool = [entry for entry, _ in self._base.ask(question, self._pool, wellbore, cutoff=0.0)]
        scores = self._scorer(question, pool)
        ranked = sorted(zip(pool, scores, strict=True), key=lambda hit: -hit[1])[:k]
        if not ranked:
            return ranked
        floor = SOURCE_CUTOFF * ranked[0][1]
        return [(entry, float(score)) for entry, score in ranked if score >= floor]


def by_report(entries: Sequence[Entry]) -> dict[str, list[Entry]]:
    reports: dict[str, list[Entry]] = {}
    for entry in sorted(entries, key=lambda e: split_id(e.id)):
        reports.setdefault(split_id(entry.id)[0], []).append(entry)
    return reports


def joined(centre: Entry, window: Sequence[Entry]) -> Entry:
    """The window as one entry to rank: the centre entry's place and the window's words."""
    kinds = dict.fromkeys(e.problem_type for e in window if e.problem_type)
    return replace(centre, hours=sum(e.hours for e in window),
                   text=" ".join(e.text for e in window),
                   problem=any(e.problem for e in window), problem_type=" ".join(kinds))


class Windows:
    """Report-day windows of training entries, ranked as one entry each."""

    def __init__(self, entries: Sequence[Entry]) -> None:
        self._windows: dict[str, tuple[Entry, ...]] = {}
        units: list[Entry] = []
        for rows in by_report(entries).values():
            for i, centre in enumerate(rows):
                window = tuple(rows[max(0, i - WINDOW_BEFORE):i + WINDOW_AFTER + 1])
                self._windows[centre.id] = window
                units.append(joined(centre, window))
        self._retriever = Retriever(units)

    def sources(self, question: Question, wellbore: str | None) -> list[Source]:
        window_rows = WINDOW_BEFORE + 1 + WINDOW_AFTER
        found = self._retriever.ask(question, ASK_SOURCES * window_rows, wellbore)
        kept: list[tuple[Entry, ...]] = []
        used: set[str] = set()
        for unit, _ in found:
            window = self._windows[unit.id]
            ids = {e.id for e in window}
            if ids & used:
                continue
            kept.append(window)
            used |= ids
            if len(kept) == ASK_SOURCES:
                break
        kept.sort(key=lambda w: (w[0].date, split_id(w[0].id)))
        return [Source(w[0], w[1:]) for w in kept]


def draftable(entry: Entry) -> bool:
    return (entry.wellbore not in TUNED_WELLBORES and well_slot(entry.wellbore) not in TUNED_SLOTS
            and len(entry.text) >= DRAFT_MIN_CHARS)


def draft_sample(entries: Sequence[Entry], seed: int = SEED) -> list[Entry]:
    """DRAFT_PROBLEMS crew-flagged and DRAFT_ROUTINE other entries, in id order."""
    rng = np.random.default_rng(seed)
    chosen: list[Entry] = []
    for flagged, size in ((True, DRAFT_PROBLEMS), (False, DRAFT_ROUTINE)):
        pool = sorted((e for e in entries if draftable(e) and e.problem == flagged),
                      key=lambda e: e.id)
        chosen.extend(pool[int(i)] for i in rng.choice(len(pool), size=size, replace=False))
    return sorted(chosen, key=lambda e: e.id)


def _training_entries(store: Store) -> list[Entry]:
    return store.training_entries()


def draft(store_path: Path) -> None:
    store = Store(store_path, settings.max_field_entries)
    try:
        entries = _training_entries(store)
    finally:
        store.close()
    reports = by_report(entries)
    for entry in draft_sample(entries):
        rows = reports[split_id(entry.id)[0]]
        at = rows.index(entry)
        around = rows[max(0, at - NEIGHBOURS):at + NEIGHBOURS + 1]
        print(json.dumps({"id": entry.id, "around": [asdict(e) for e in around]}))


def questions() -> list[dict[str, Any]]:
    asked: list[dict[str, Any]] = json.loads(ASK_EVAL_FILE.read_text())["questions"]
    return asked


ContextBuilder = Callable[[Question, str | None], list[Source]]


def builders(store: EntryStore,
             entries: Sequence[Entry]) -> dict[str, Callable[[], ContextBuilder]]:
    """Each variant's context builder, built only when the variant runs."""
    def baseline() -> ContextBuilder:
        retriever = Retriever(entries)
        return lambda question, wellbore: ask_sources(store, retriever, question, wellbore)

    def rerank() -> ContextBuilder:
        search = Reranked(Retriever(entries), CharSimilarity(entries))
        return lambda question, wellbore: ask_sources(store, search, question, wellbore)

    def windows() -> ContextBuilder:
        return Windows(entries).sources

    return {BASELINE: baseline, RERANK: rerank, WINDOWS: windows}


def require_training(sources: Sequence[Source], wellbores: frozenset[str]) -> None:
    outside = [e.id for s in sources for e in (s.entry, *s.following)
               if e.wellbore not in wellbores]
    if outside:
        raise RuntimeError(f"entries {outside} are not training-well entries")


def _source_out(n: int, source: Source) -> dict[str, Any]:
    return {"n": n, **asdict(source.entry), "following": [asdict(e) for e in source.following]}


def prompt_tokens(client: httpx.Client, url: str, text: str) -> int:
    response = client.post(f"{url}{TOKENIZE_PATH}", json={"content": text},
                           timeout=TOKENIZE_TIMEOUT_S)
    response.raise_for_status()
    return len(response.json()["tokens"])


async def _answers(variant: str, build: ContextBuilder, url: str, api_key: str,
                   wellbores: frozenset[str]) -> list[dict[str, Any]]:
    prompts = load_prompts(settings.data_dir)
    config = replace(settings, answer_url=url, llm_key=api_key)
    rows = []
    headers = {"Authorization": f"Bearer {api_key}"}
    async with LlmClient(config, prompts) as llm:
        with httpx.Client(headers=headers) as client:
            for asked in questions():
                question = parse_question(asked["question"], sorted(wellbores))
                sources = build(question, asked["wellbore"])
                require_training(sources, wellbores)
                user = answer_input(asked["question"], sources, prompts.glossary)
                row: dict[str, Any] = {
                    "id": asked["id"], "variant": variant,
                    "prompt_tokens": prompt_tokens(client, url, user),
                    "sources": [_source_out(n, s) for n, s in enumerate(sources, start=1)]}
                try:
                    row["answer"] = await llm.answer(asked["question"], sources)
                except ModelError as error:
                    row["answer"], row["error"] = None, str(error)
                rows.append(row)
                print(json.dumps({"variant": variant, "id": asked["id"],
                                  "error": row.get("error")}))
    return rows


def run(store_path: Path, out: Path, port: int, variants: Sequence[str]) -> None:
    store = Store(store_path, settings.max_field_entries)
    try:
        entries = _training_entries(store)
        wellbores = frozenset(e.wellbore for e in entries)
        built = builders(store, entries)
        api_key = new_api_key()
        out.mkdir(parents=True, exist_ok=True)
        with running_server(ANSWER_MODEL, port, api_key, out / "answer-server.log") as url:
            for variant in variants:
                rows = asyncio.run(_answers(variant, built[variant](), url, api_key, wellbores))
                with open_log(out / f"{variant}.json") as handle:
                    handle.write(json.dumps(rows, indent=1) + "\n")
    finally:
        store.close()


def _read_runs(paths: Sequence[Path]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in paths:
        rows.extend(json.loads(path.read_text()))
    return rows


def cited(row: dict[str, Any]) -> list[dict[str, Any]]:
    numbers = {int(n) for n in CITED.findall(row["answer"] or "")}
    return [s for s in row["sources"] if s["n"] in numbers]


def _item_key(row: dict[str, Any]) -> str:
    shown = [(s["n"], s["text"], [f["text"] for f in s["following"]]) for s in cited(row)]
    return json.dumps([row["id"], row["answer"], row.get("error"), shown])


@dataclass(frozen=True)
class Item:
    code: str
    rows: tuple[dict[str, Any], ...]


def blinded(rows: Sequence[dict[str, Any]], seed: int = SEED) -> list[Item]:
    """One item per distinct answer to a question, each with a seeded random code."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(_item_key(row), []).append(row)
    rng = np.random.default_rng(seed)
    codes = rng.choice(CODE_SPACE, size=len(groups), replace=False)
    return sorted((Item(f"{int(code):04d}", tuple(group))
                   for code, group in zip(codes, groups.values(), strict=True)),
                  key=lambda item: (item.rows[0]["id"], item.code))


def _shown_source(source: dict[str, Any]) -> dict[str, Any]:
    keep = ("n", "date", "wellbore", "hours", "problem", "problem_type", "text")
    return {**{k: source[k] for k in keep},
            "then": [{k: f[k] for k in ("hours", "problem", "problem_type", "text")}
                     for f in source["following"]]}


def blind(runs: Sequence[Path], sheet: Path, key: Path) -> None:
    asked = {q["id"]: q for q in questions()}
    items = blinded(_read_runs(runs))
    sheet_text = json.dumps([
        {"code": item.code, "question_id": item.rows[0]["id"],
         "question": asked[item.rows[0]["id"]]["question"],
         "expected": asked[item.rows[0]["id"]]["expected"],
         "reference": asked[item.rows[0]["id"]]["reference"],
         "answer": item.rows[0]["answer"], "error": item.rows[0].get("error"),
         "cited": [_shown_source(s) for s in cited(item.rows[0])]} for item in items],
        indent=1) + "\n"
    with open_log(sheet) as handle:
        handle.write(sheet_text)
    key_text = json.dumps({item.code: [[r["variant"], r["id"]] for r in item.rows]
                           for item in items}, indent=1) + "\n"
    with open_log(key) as handle:
        handle.write(key_text)
    print(f"{len(items)} items to judge in {sheet}")


def outcome(verdict: str, expected: str) -> str:
    """correct, wrong or other: a decline is right for a not-covered question."""
    if verdict == CORRECT or (verdict == DECLINED and expected == UNCOVERED):
        return CORRECT
    return WRONG if verdict == WRONG else "other"


def tally(verdicts: Sequence[tuple[str, str]]) -> dict[str, int]:
    """(verdict, expected kind) pairs counted as the variants table shows them."""
    return {"correct": sum(v == CORRECT for v, _ in verdicts),
            "declined_right": sum(v == DECLINED and e == UNCOVERED for v, e in verdicts),
            "partial": sum(v == PARTIAL for v, _ in verdicts),
            "wrong": sum(v == WRONG for v, _ in verdicts),
            "declined_omission": sum(v == DECLINED and e == ANSWERABLE for v, e in verdicts),
            "failed": sum(v == FAILED for v, _ in verdicts),
            "correct_outcomes": sum(outcome(v, e) == CORRECT for v, e in verdicts)}


def compared(base: dict[str, str], other: dict[str, str],
             expected: dict[str, str]) -> dict[str, Any]:
    """The paired comparison of a variant with the baseline and the keep decision."""
    ids = sorted(expected)
    base_right = [outcome(base[i], expected[i]) == CORRECT for i in ids]
    other_right = [outcome(other[i], expected[i]) == CORRECT for i in ids]
    test = mcnemar(other_right, base_right)
    correct_diff = sum(other_right) - sum(base_right)
    wrong_diff = (sum(other[i] == WRONG for i in ids) - sum(base[i] == WRONG for i in ids))
    return {"only_variant_right": test.a_only, "only_baseline_right": test.b_only,
            "mcnemar_p": round(test.p_value, P_DECIMALS), "correct_outcomes_diff": correct_diff,
            "wrong_diff": wrong_diff, "kept": correct_diff > 0 and wrong_diff <= 0}


def score(runs: Sequence[Path], key: Path, verdicts_path: Path) -> None:
    asked = {q["id"]: q for q in questions()}
    expected = {i: q["expected"] for i, q in asked.items()}
    rows = {(r["variant"], r["id"]): r for r in _read_runs(runs)}
    judged: dict[str, dict[str, str]] = json.loads(verdicts_path.read_text())
    codes: dict[str, list[list[str]]] = json.loads(key.read_text())
    if set(judged) != set(codes):
        raise ValueError("the verdicts must judge exactly the coded items")
    bad = [c for c, v in judged.items() if v["verdict"] not in VERDICTS or not v["reason"]]
    if bad:
        raise ValueError(f"items {bad} need a verdict from {VERDICTS} and a reason")
    per: dict[str, dict[str, dict[str, Any]]] = {}
    for code, members in codes.items():
        for variant, qid in members:
            row = rows[(variant, qid)]
            per.setdefault(variant, {})[qid] = {
                "id": qid, "code": code, **judged[code],
                "sources": [s["id"] for s in row["sources"]],
                "cited": sorted({int(n) for n in CITED.findall(row["answer"] or "")}),
                "prompt_tokens": row["prompt_tokens"]}
    missing = [(v, i) for v in per for i in asked if i not in per[v]]
    if missing:
        raise ValueError(f"no verdict for {missing}")
    verdict_of = {v: {i: per[v][i]["verdict"] for i in asked} for v in per}
    results = {"variants": {v: {
        "counts": tally([(verdict_of[v][i], expected[i]) for i in asked]),
        "prompt_tokens_mean": round(float(np.mean([per[v][i]["prompt_tokens"] for i in asked])),
                                    1),
        "prompt_tokens_max": max(per[v][i]["prompt_tokens"] for i in asked),
        "questions": [per[v][i] for i in sorted(asked)]} for v in sorted(per)},
        "against_baseline": {v: compared(verdict_of[BASELINE], verdict_of[v], expected)
                             for v in sorted(per) if v != BASELINE}}
    frozen = json.loads(ASK_EVAL_FILE.read_text())
    frozen["results"] = results
    ASK_EVAL_FILE.write_text(json.dumps(frozen, indent=1, ensure_ascii=False) + "\n")
    for v, table in results["variants"].items():
        print(v, json.dumps(table["counts"]), table["prompt_tokens_mean"])
    print(json.dumps(results["against_baseline"], indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    drafting = commands.add_parser("draft")
    drafting.add_argument("--store", type=Path, required=True, help="a copy of the chDB store")
    running = commands.add_parser("run")
    running.add_argument("--store", type=Path, required=True, help="a copy of the chDB store")
    running.add_argument("--out", type=Path, required=True)
    running.add_argument("--port", type=int, required=True, help="a free port for the answer model")
    running.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS))
    blinding = commands.add_parser("blind")
    blinding.add_argument("--runs", type=Path, nargs="+", required=True)
    blinding.add_argument("--sheet", type=Path, required=True)
    blinding.add_argument("--key", type=Path, required=True)
    scoring = commands.add_parser("score")
    scoring.add_argument("--runs", type=Path, nargs="+", required=True)
    scoring.add_argument("--key", type=Path, required=True)
    scoring.add_argument("--verdicts", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "draft":
        draft(args.store)
    elif args.command == "run":
        run(args.store, args.out, args.port, args.variants)
    elif args.command == "blind":
        blind(args.runs, args.sheet, args.key)
    else:
        score(args.runs, args.key, args.verdicts)


if __name__ == "__main__":
    main()
