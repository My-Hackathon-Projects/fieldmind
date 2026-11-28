"""Chat requests to a local llama-server (OpenAI API, started with --jinja) and their replies."""

import math
from collections.abc import Sequence
from typing import Any

from pipeline.data.distil_export import message_text

CHAT_PATH = "/v1/chat/completions"
REPLY_EXCERPT_CHARS = 200
# llama-server reports these from the logits before the grammar, so both labels' first tokens are
# among them even when the grammar forces one label; 20 is the most it returns.
TOP_LOGPROBS = 20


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


def scored_request_body(system: str, user: str, labels: Sequence[str]) -> dict[str, Any]:
    """The label request, also asking for the first token's most likely alternatives."""
    return {**request_body(system, user, labels), "logprobs": True, "top_logprobs": TOP_LOGPROBS}


def label_probability(payload: Any, label: str, labels: Sequence[str]) -> float:
    """P(label) among the labels, from the first token: each candidate token counts towards the
    first label it starts, so a label split into several tokens still gets its probability."""
    try:
        top = payload["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
        candidates = [(str(item["token"]), float(item["logprob"])) for item in top]
    except (KeyError, IndexError, TypeError, ValueError) as error:
        excerpt = str(payload)[:REPLY_EXCERPT_CHARS]
        raise ValueError(f"chat reply has no first-token logprobs: {excerpt}") from error
    mass = dict.fromkeys(labels, 0.0)
    for token, logprob in candidates:
        owner = next((name for name in labels if token and name.startswith(token)), None)
        if owner is not None:
            mass[owner] += math.exp(logprob)
    total = sum(mass.values())
    if total == 0:
        raise ValueError(f"no first-token candidate starts any of the labels {list(labels)}")
    return mass[label] / total


def reply_text(payload: Any) -> str:
    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as error:
        excerpt = str(payload)[:REPLY_EXCERPT_CHARS]
        raise ValueError(f"chat reply has no choices: {excerpt}") from error
    return message_text(message)
