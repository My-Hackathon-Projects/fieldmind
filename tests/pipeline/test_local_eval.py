import asyncio
import json
from pathlib import Path

import httpx
import pytest

from pipeline.local_eval import (
    Example,
    Prediction,
    grammar,
    parity,
    read_examples,
    request_body,
    run,
    summary,
)


def test_grammar_allows_only_the_labels() -> None:
    assert grammar(["problem", "ok"]) == 'root ::= "problem" | "ok"'


def test_request_turns_thinking_off_and_caps_tokens() -> None:
    body = request_body("system prompt", "entry", ["problem", "ok"])
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["max_tokens"] == len("problem")
    assert body["messages"][0] == {"role": "system", "content": "system prompt"}
    assert body["temperature"] == 0


def test_read_examples_takes_user_text_and_gold(tmp_path: Path) -> None:
    path = tmp_path / "test.jsonl"
    path.write_text(json.dumps({"messages": [{"role": "user", "content": "RIH"},
                                             {"role": "assistant", "content": "ok"}]}) + "\n")
    assert read_examples(path) == [Example(user="RIH", gold="ok")]


def test_run_sends_the_key_and_reads_labels() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        answer = "problem" if b"stuck" in request.content else "ok"
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    examples = [Example("stuck pipe", "problem"), Example("RIH", "ok")]
    preds = asyncio.run(run(examples, "http://test", "sys", ["problem", "ok"], "secret",
                            transport=httpx.MockTransport(handler)))
    assert [p.label for p in preds] == ["problem", "ok"]
    assert seen == ["Bearer secret", "Bearer secret"]


def test_a_server_error_is_raised_not_hidden() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(503))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(run([Example("RIH", "ok")], "http://test", "sys", ["ok"], "k",
                        transport=transport))


def test_parity_and_summary() -> None:
    assert parity(["ok", "problem", "ok"], ["ok", "ok", "ok"]) == round(2 / 3, 4)
    with pytest.raises(ValueError, match="row counts differ"):
        parity(["ok"], ["ok", "ok"])
    examples = [Example("a", "ok"), Example("b", "problem")]
    preds = [Prediction("ok", 10.0), Prediction("problem", 30.0)]
    result = summary(examples, preds, "problem", ["ok", "ok"])
    assert result["accuracy"] == 1.0 and result["parity"] == 0.5 and result["median_ms"] == 20.0
