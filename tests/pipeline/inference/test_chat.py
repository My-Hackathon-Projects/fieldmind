import pytest

from pipeline.inference.chat import chat_body, grammar, reply_text, request_body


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
    assert body["max_tokens"] == 64 and body["temperature"] == 0.2
    assert body["chat_template_kwargs"] == {"enable_thinking": False}


def test_reply_text_reads_the_first_choice() -> None:
    assert reply_text({"choices": [{"message": {"content": " ok \n"}}]}) == "ok"


def test_reply_text_rejects_a_reply_without_choices() -> None:
    with pytest.raises(ValueError, match="no choices"):
        reply_text({"error": "boom"})
