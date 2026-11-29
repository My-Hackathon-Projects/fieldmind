import asyncio
import json
import math
from pathlib import Path

import httpx
import pandas as pd
import pytest

from pipeline.data.context import add_model_inputs
from pipeline.data.load_chdb import load
from pipeline.digest import sha256_file
from pipeline.evaluation.flags import (
    TEST_PROBABILITIES,
    entry_probabilities,
    flag_frame,
    hidden_counts,
    reusable_test_probabilities,
    store_ids,
)
from pipeline.evaluation.local_eval import Endpoint
from pipeline.evaluation.local_runs import RUNS_FILE
from pipeline.evaluation.problem_alerts import write_model_record
from server.flags import flags_source, read_flags, write_flags
from server.safety import MODEL_REASON, SAFETY_REASON, load_rules
from server.store import Store

SHA = "a" * 64
REPORTS_SHA = "c" * 64
COLUMNS = ("doc", "wellbore", "t_start", "t_end", "comment", "md_m", "hours", "date", "label",
           "problem", "state_detail", "split")
# P(problem) the fake model server gives each comment.
MODEL_SAYS = {
    "Drilled ahead to 1200 m": 0.02,
    "Top drive failed, repaired it": 0.9,
    "Losses 3 m3/hr while circulating": 0.1,
    "Stuck pipe, jarred free": 0.95,
    "Flow checked, well static": 0.4,
    "Pulled out of hole": 0.01,
}
# (report, wellbore, comment, crew label, split), each report in time order.
ROWS = [
    ("A_2001_01_02", "NO 1/1-A", "Drilled ahead to 1200 m", "ok", "train"),
    ("A_2001_01_02", "NO 1/1-A", "Top drive failed, repaired it", "ok", "train"),
    ("B_2002_05_06", "NO 2/2-B", "Losses 3 m3/hr while circulating", "ok", "test"),
    ("A_2001_01_02", "NO 1/1-A", "Stuck pipe, jarred free", "problem", "train"),
    ("B_2002_05_06", "NO 2/2-B", "Flow checked, well static", "ok", "test"),
    ("B_2002_05_06", "NO 2/2-B", "Pulled out of hole", "ok", "test"),
]
REUSED = (0.3, 0.02, 0.05)


def entries() -> pd.DataFrame:
    rows = []
    for n, (doc, wellbore, comment, crew, split) in enumerate(ROWS):
        day = f"{doc[2:6]}-{doc[7:9]}-{doc[10:12]}"
        rows.append((doc, wellbore, f"{day}T{n:02d}:00:00+00:00", f"{day}T{n + 1:02d}:00:00+00:00",
                     comment, None, 1.0, day, "drilling_drill", crew, "success", split))
    frame = pd.DataFrame(rows, columns=list(COLUMNS))
    return frame.assign(input=add_model_inputs(frame, 2))


class FakeModel:
    """A llama-server that answers each entry with its P(problem) as first-token logprobs."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.in_flight = 0
        self.most_in_flight = 0

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self.in_flight)
        await asyncio.sleep(0)
        self.in_flight -= 1
        user = json.loads(request.content)["messages"][1]["content"]
        comment = user.rsplit("\n", 1)[-1]
        self.asked.append(comment)
        p = MODEL_SAYS[comment]
        top = [{"token": "problem", "logprob": math.log(p)},
               {"token": "ok", "logprob": math.log(1 - p)}]
        return httpx.Response(200, json={"choices": [{
            "message": {"content": "problem" if p > 0.5 else "ok"},
            "logprobs": {"content": [{"top_logprobs": top}]}}]})

    def endpoint(self) -> Endpoint:
        return Endpoint("http://fake-model", "k", httpx.MockTransport(self.handler))


def test_ids_are_the_ones_the_store_gives(tmp_path: Path) -> None:
    frame = entries()
    parquet, chdb = tmp_path / "activities.parquet", tmp_path / "fieldmind.chdb"
    frame.drop(columns="input").to_parquet(parquet)
    load(parquet, chdb)
    store = Store(chdb, 1)
    try:
        stored = {entry.id: entry.text for entry in store.entries()}
    finally:
        store.close()
    assert dict(zip(store_ids(frame), frame["comment"], strict=True)) == stored


def test_every_entry_is_asked_in_file_order_with_its_earlier_entries() -> None:
    model = FakeModel()
    found = entry_probabilities(entries(), model.endpoint(), "system", None)

    assert found == pytest.approx([MODEL_SAYS[row[2]] for row in ROWS])
    assert sorted(model.asked) == sorted(MODEL_SAYS)
    assert model.most_in_flight == 1


def test_reused_test_well_probabilities_are_not_asked_again() -> None:
    model = FakeModel()
    found = entry_probabilities(entries(), model.endpoint(), "system", REUSED)

    assert found == pytest.approx([0.02, 0.9, 0.3, 0.95, 0.02, 0.05])
    assert sorted(model.asked) == sorted(row[2] for row in ROWS if row[4] == "train")


def _probabilities(path: Path, rows: int, shift: float = 0.0) -> None:
    path.write_text("".join(json.dumps(
        {"position": i, "p_problem": REUSED[i % len(REUSED)] + shift, "label": "ok"}) + "\n"
        for i in range(rows)))


def _earlier_run(folder: Path, model: Path, rows: int) -> Path:
    """problem_alerts.predict's output: the probabilities, then the record of their model."""
    folder.mkdir()
    path = folder / TEST_PROBABILITIES
    _probabilities(path, rows)
    write_model_record(path, model)
    return path


def test_the_earlier_test_well_run_is_reused_only_when_its_record_vouches_for_this_model(
        tmp_path: Path) -> None:
    model, other = tmp_path / "fm-problem.gguf", tmp_path / "fm-problem-retrained.gguf"
    model.write_bytes(b"GGUF problem model")
    other.write_bytes(b"GGUF retrained problem model")
    sha = sha256_file(model)
    _earlier_run(tmp_path / "same", model, len(REUSED))
    _earlier_run(tmp_path / "other", other, len(REUSED))
    _earlier_run(tmp_path / "short", model, len(REUSED) - 1)
    # A later run that stopped after writing its probabilities and before its record.
    _probabilities(_earlier_run(tmp_path / "stopped", model, len(REUSED)), len(REUSED), 0.5)
    # A run from before the record existed, vouched for only by runs.json.
    (tmp_path / "unrecorded").mkdir()
    _probabilities(tmp_path / "unrecorded" / TEST_PROBABILITIES, len(REUSED))
    (tmp_path / "unrecorded" / RUNS_FILE).write_text(
        json.dumps([{"name": "problem-q8_0", "model_sha256": sha}]))

    assert reusable_test_probabilities(tmp_path / "same", sha, len(REUSED)).probabilities == REUSED
    for folder in ("other", "short", "stopped", "unrecorded", "missing"):
        reuse = reusable_test_probabilities(tmp_path / folder, sha, len(REUSED))
        assert reuse.probabilities is None, folder
        assert reuse.note


def test_the_decision_is_the_servers_model_threshold_or_safety_term(tmp_path: Path) -> None:
    frame = entries()
    rules = load_rules()
    flags = flag_frame(frame, [MODEL_SAYS[row[2]] for row in ROWS], rules)
    path = tmp_path / "flags.parquet"
    write_flags(flags, flags_source(SHA, REPORTS_SHA, rules), path)
    source, read = read_flags(path)

    assert source == flags_source(SHA, REPORTS_SHA, rules)
    assert list(read["id"]) == store_ids(frame)
    assert [list(reasons) for reasons in read["reasons"]] == [
        [], [MODEL_REASON], [SAFETY_REASON], [MODEL_REASON, SAFETY_REASON], [MODEL_REASON], []]
    assert list(read["terms"][2]) == ["losses"]
    assert list(read["crew_problem"]) == [row[3] == "problem" for row in ROWS]
    assert list(read["date"]) == ["2001-01-02"] * 2 + ["2002-05-06"] + ["2001-01-02"] + [
        "2002-05-06"] * 2
    assert hidden_counts(read) == {("train", "model"): 1, ("test", "term"): 1,
                                   ("test", "model"): 1}
