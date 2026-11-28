"""Chat requests to a local llama-server (OpenAI API, started with --jinja) and their replies."""

from collections.abc import Sequence
from typing import Any

from pipeline.data.distil_export import message_text

CHAT_PATH = "/v1/chat/completions"
REPLY_EXCERPT_CHARS = 200


def grammar(labels: Sequence[str]) -> str:
    """GBNF that only lets the model emit one of the labels."""
    return "root ::= " + " | ".join(f'"{label}"' for label in labels)


def chat_body(system: str, user: str, temperature: float, max_tokens: int) -> dict[str, Any]:
    """A system and a user message with thinking off, as distil prompts the trained models."""
    return {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature, "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False}}


def request_body(system: str, user: str, labels: Sequence[str],
                 temperature: float = 0.0) -> dict[str, Any]:
    longest = max(len(label) for label in labels)
    return {**chat_body(system, user, temperature, longest), "grammar": grammar(labels)}


def reply_text(payload: Any) -> str:
    """The text of the first choice of a chat completion."""
    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as error:
        excerpt = str(payload)[:REPLY_EXCERPT_CHARS]
        raise ValueError(f"chat reply has no choices: {excerpt}") from error
    return message_text(message)
