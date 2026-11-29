import math
from typing import Any

import pytest

from pipeline.inference.chat import (
    chat_body,
    grammar,
    label_probability,
    reply_text,
    request_body,
    scored_request_body,
)

LABELS = ["problem", "ok"]


def scored_reply(top: list[tuple[str, float]]) -> dict[str, Any]:
    candidates = [{"token": token, "logprob": math.log(p)} for token, p in top]
    return {"choices": [{"message": {"content": "ok"},
                         "logprobs": {"content": [{"top_logprobs": candidates}]}}]}


def test_grammar_allows_only_the_labels() -> None:
    assert grammar(["problem", "ok"]) == 'root ::= "problem" | "ok"'


def test_request_turns_thinking_off_and_caps_tokens() -> None:
    body = request_body("system prompt", "entry", ["problem", "ok"])
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["max_tokens"] == len("problem")
    assert body["messages"][0] == {"role": "system", "content": "system prompt"}
    assert body["messages"][1] == {"role": "user", "content": "entry"}
    assert body["temperature"] == 0
    assert body["grammar"] == grammar(["problem", "ok"])


def test_a_free_text_body_has_no_grammar() -> None:
    body = chat_body("system", "question", temperature=0.2, max_tokens=64)
    assert "grammar" not in body
    assert body["max_tokens"] == 64
    assert body["temperature"] == 0.2
    assert body["chat_template_kwargs"] == {"enable_thinking": False}


def test_reply_text_reads_the_first_choice() -> None:
    assert reply_text({"choices": [{"message": {"content": " ok \n"}}]}) == "ok"


def test_reply_text_rejects_a_reply_without_choices() -> None:
    with pytest.raises(ValueError, match="no choices"):
        reply_text({"error": "boom"})


def test_a_scored_request_keeps_the_grammar_and_asks_for_first_token_alternatives() -> None:
    body = scored_request_body("system prompt", "entry", LABELS)
    assert body["grammar"] == grammar(LABELS)
    assert body["logprobs"] is True
    assert body["top_logprobs"] > 0


def test_label_probability_renormalises_over_the_two_labels() -> None:
    reply = scored_reply([("ok", 0.6), ("problem", 0.2), ("md", 0.1)])
    assert label_probability(reply, "problem", LABELS) == pytest.approx(0.25)


def test_tokens_that_start_a_label_count_towards_it_and_other_tokens_do_not() -> None:
    reply = scored_reply([("pro", 0.1), ("problem", 0.3), ("o", 0.1), ("ok", 0.3), ("OK", 0.2)])
    assert label_probability(reply, "problem", LABELS) == pytest.approx(0.5)


def test_a_reply_without_logprobs_raises() -> None:
    with pytest.raises(ValueError, match="no first-token logprobs"):
        label_probability({"choices": [{"message": {"content": "ok"}}]}, "problem", LABELS)


def test_a_reply_with_no_label_among_the_candidates_raises() -> None:
    with pytest.raises(ValueError, match="starts any of the labels"):
        label_probability(scored_reply([("md", 0.9)]), "problem", LABELS)
