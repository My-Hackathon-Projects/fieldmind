import asyncio

import httpx
import pytest

from pipeline.data.distil_export import Row
from pipeline.data.labels import PROBLEM_LABELS
from pipeline.evaluation.local_eval import (
    Endpoint,
    Prediction,
    TaskPrompt,
    latency_ms,
    run,
    summary,
    task_prompt,
)

PROMPT = TaskPrompt(system="sys", labels=("problem", "ok"))


def test_run_sends_the_key_and_reads_labels() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        answer = "problem" if b"stuck" in request.content else "ok"
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    examples = [Row("stuck pipe", "problem"), Row("RIH", "ok")]
    endpoint = Endpoint("http://test", "secret", httpx.MockTransport(handler))
    preds = asyncio.run(run(examples, endpoint, PROMPT))
    assert [p.label for p in preds] == ["problem", "ok"]
    assert seen == ["Bearer secret", "Bearer secret"]


def test_a_server_error_is_raised_not_hidden() -> None:
    endpoint = Endpoint("http://test", "k",
                        httpx.MockTransport(lambda request: httpx.Response(503)))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(run([Row("RIH", "ok")], endpoint, PROMPT))


def test_summary_scores_the_labels_and_their_agreement_with_the_platform() -> None:
    examples = [Row("a", "ok"), Row("b", "problem")]
    preds = [Prediction("ok", 10.0), Prediction("problem", 30.0)]
    result = summary(examples, preds, "problem", ["ok", "ok"])
    assert result["accuracy"] == 1.0
    assert result["parity"] == 0.5
    assert result["median_ms"] == 20.0


def test_latency_is_the_median_and_the_nearest_rank_95th_percentile() -> None:
    result = latency_ms([float(ms) for ms in range(100, 0, -10)])
    assert result == {"median": 55.0, "p95": 90.0}


def test_the_problem_prompt_is_the_trained_system_prompt_with_the_two_labels() -> None:
    prompt = task_prompt("problem")
    assert prompt.labels == PROBLEM_LABELS
    assert prompt.system
