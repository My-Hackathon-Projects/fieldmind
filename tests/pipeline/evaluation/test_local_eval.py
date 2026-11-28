import asyncio

import httpx
import pytest

from pipeline.data.distil_export import Row
from pipeline.evaluation.local_eval import Prediction, latency_ms, parity, run, summary


def test_run_sends_the_key_and_reads_labels() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        answer = "problem" if b"stuck" in request.content else "ok"
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    examples = [Row("stuck pipe", "problem"), Row("RIH", "ok")]
    preds = asyncio.run(run(examples, "http://test", "sys", ["problem", "ok"], "secret",
                            transport=httpx.MockTransport(handler)))
    assert [p.label for p in preds] == ["problem", "ok"]
    assert seen == ["Bearer secret", "Bearer secret"]


def test_a_server_error_is_raised_not_hidden() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(503))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(run([Row("RIH", "ok")], "http://test", "sys", ["ok"], "k",
                        transport=transport))


def test_parity_and_summary() -> None:
    assert parity(["ok", "problem", "ok"], ["ok", "ok", "ok"]) == round(2 / 3, 4)
    with pytest.raises(ValueError, match="row counts differ"):
        parity(["ok"], ["ok", "ok"])
    examples = [Row("a", "ok"), Row("b", "problem")]
    preds = [Prediction("ok", 10.0), Prediction("problem", 30.0)]
    result = summary(examples, preds, "problem", ["ok", "ok"])
    assert result["accuracy"] == 1.0 and result["parity"] == 0.5 and result["median_ms"] == 20.0


def test_latency_is_the_median_and_the_nearest_rank_95th_percentile() -> None:
    result = latency_ms([float(ms) for ms in range(100, 0, -10)])
    assert result == {"median": 55.0, "p95": 90.0}
