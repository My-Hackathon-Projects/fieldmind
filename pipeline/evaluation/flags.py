"""FieldMind's problem decision for every report entry, written for the Hidden problems tab.

Run: python -m pipeline.evaluation.flags --port PORT [--out FILE] [--recompute]   (make flags)
Starts its own llama-server on PORT with the problem model the server settings name, asks it for
P(problem) of each entry of data/activities.parquet as problem_alerts does, and applies the
threshold and safety terms of server/safety.py. The test-well probabilities in logs/evaluation
are reused when the model record problem_alerts.predict writes after them names the same model
file (by sha256) and still matches them, unless --recompute is given. Writes
<data_dir>/flags.parquet (server/flags.py) and prints the entries the crew logged as ok that
FieldMind flags, by split and reason.
"""

import argparse
import asyncio
import json
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.config import ACTIVITIES_NAME
from pipeline.data.labels import PROBLEM
from pipeline.data.split import TEST
from pipeline.digest import sha256_file
from pipeline.evaluation.local_eval import Endpoint
from pipeline.evaluation.local_runs import DEFAULT_OUT
from pipeline.evaluation.problem_alerts import (
    model_record_path,
    probabilities,
    read_model_record,
)
from pipeline.inference.llama_server import new_api_key, running_server
from server.flags import FLAGS_NAME, flags_source, reason_of, write_flags
from server.prompts import load_prompts
from server.safety import ProblemRules, decide, load_rules
from server.settings import settings
from server.store import ID_SEPARATOR

TEST_PROBABILITIES = "test-probabilities.jsonl"
SERVER_LOG = "flags-llama-server.log"
# One request at a time: parallel requests on the Metal path move P(problem) by up to about 0.006
# between runs, enough to flip an entry that sits at the 0.25 threshold.
SEQUENTIAL = 1


@dataclass(frozen=True)
class Reuse:
    """Test-well probabilities taken from an earlier run, or None, and why."""

    probabilities: tuple[float, ...] | None
    note: str


def store_ids(entries: pd.DataFrame) -> list[str]:
    """The id the store gives each entry: its report and its row in file order, from 1."""
    rows = entries.groupby("doc", sort=False).cumcount() + 1
    return [f"{doc}{ID_SEPARATOR}{row}" for doc, row in zip(entries["doc"], rows, strict=True)]


def reusable_test_probabilities(folder: Path, model_sha256: str, test_rows: int) -> Reuse:
    """The probabilities of the earlier test-well run when its model record vouches that they
    came from this very model file."""
    path = folder / TEST_PROBABILITIES
    if not (path.is_file() and model_record_path(path).is_file()):
        return Reuse(None, f"no {path.name} with its model record in {folder}")
    record = read_model_record(path)
    if record.model_sha256 != model_sha256:
        return Reuse(None, f"{path} was made with another problem model")
    if record.predictions_sha256 != sha256_file(path):
        return Reuse(None, f"{path} changed after its model record was written")
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    if len(lines) != test_rows:
        return Reuse(None, f"{path} has {len(lines)} rows, the test wells {test_rows}")
    return Reuse(tuple(float(line["p_problem"]) for line in lines), f"reused {path}")


async def score(inputs: Sequence[str], endpoint: Endpoint, system: str) -> list[float]:
    return [p for p, _ in await probabilities(inputs, endpoint, system, SEQUENTIAL)]


def entry_probabilities(entries: pd.DataFrame, endpoint: Endpoint, system: str,
                        reused: Sequence[float] | None) -> list[float]:
    """P(problem) of every entry in file order; reused, when given, covers the test wells in
    file order and the model scores the rest."""
    asked = np.ones(len(entries), dtype=bool)
    found = np.zeros(len(entries))
    if reused is not None:
        test = (entries["split"] == TEST).to_numpy()
        found[test] = reused
        asked = ~test
    inputs = list(entries["input"].to_numpy()[asked])
    if inputs:
        found[asked] = asyncio.run(score(inputs, endpoint, system))
    return [float(p) for p in found]


def flag_frame(entries: pd.DataFrame, p_problem: Sequence[float],
               rules: ProblemRules) -> pd.DataFrame:
    decisions = [decide(p, text, rules) for p, text in zip(p_problem, entries["comment"],
                                                           strict=True)]
    return pd.DataFrame({
        "id": store_ids(entries), "split": entries["split"].to_numpy(),
        "wellbore": entries["wellbore"].to_numpy(),
        "date": pd.to_datetime(entries["date"]).dt.strftime("%Y-%m-%d").to_numpy(),
        "crew_problem": (entries["problem"] == PROBLEM).to_numpy(),
        "p_problem": [decision.confidence for decision in decisions],
        "reasons": [decision.reasons for decision in decisions],
        "terms": [decision.terms for decision in decisions]})


def hidden_counts(frame: pd.DataFrame) -> Counter[tuple[str, str]]:
    """Entries the crew logged as ok that FieldMind flags, by split and reason."""
    counts: Counter[tuple[str, str]] = Counter()
    for split, crew, reasons in zip(frame["split"], frame["crew_problem"], frame["reasons"],
                                    strict=True):
        reason = reason_of(list(reasons))
        if reason is not None and not crew:
            counts[str(split), str(reason)] += 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--out", type=Path, default=settings.data_dir / FLAGS_NAME)
    parser.add_argument("--reuse-from", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--recompute", action="store_true",
                        help="ask the model for the test wells too")
    args = parser.parse_args()
    start = time.perf_counter()
    reports = settings.data_dir / ACTIVITIES_NAME
    reports_sha256 = sha256_file(reports)
    entries = pd.read_parquet(reports)
    model, rules = settings.problem_model, load_rules()
    model_sha256 = sha256_file(model)
    test_rows = int((entries["split"] == TEST).sum())
    reuse = (Reuse(None, "--recompute given") if args.recompute
             else reusable_test_probabilities(args.reuse_from, model_sha256, test_rows))
    print(f"test wells: {reuse.note}")
    key = new_api_key()
    with running_server(model, args.port, key, settings.logs_dir / SERVER_LOG) as url:
        p_problem = entry_probabilities(entries, Endpoint(url, key),
                                        load_prompts(settings.data_dir).problem_system,
                                        reuse.probabilities)
    frame = flag_frame(entries, p_problem, rules)
    write_flags(frame, flags_source(model_sha256, reports_sha256, rules), args.out)
    for (split, reason), count in sorted(hidden_counts(frame).items()):
        print(f"crew ok, FieldMind flags: {split} {reason}: {count}")
    print(f"wrote {len(frame)} entries to {args.out} for {model.name} (sha256 {model_sha256}) "
          f"in {time.perf_counter() - start:.0f} s")


if __name__ == "__main__":
    main()
