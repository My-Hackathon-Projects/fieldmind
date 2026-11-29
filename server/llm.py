"""Async client for the local llama-servers: the activity and problem classifiers and the answer
model. A server that cannot be reached raises ModelUnavailableError, which the API returns as 503.
"""

import asyncio
import re
from collections.abc import Sequence
from types import TracebackType
from typing import Any, Self

import httpx

from pipeline.data.context import model_input
from pipeline.data.labels import PROBLEM
from pipeline.inference.chat import (
    CHAT_PATH,
    REPLY_EXCERPT_CHARS,
    chat_body,
    label_probability,
    reply_text,
    request_body,
    scored_request_body,
)
from server.prompts import (
    ACTIVITY,
    ANSWER_PROMPT,
    NOT_COVERED,
    NOT_STOPPED,
    Prompts,
    Source,
    answer_input,
)
from server.settings import Settings

ANSWER = "answer"
HEALTH_PATH = "/health"
HEALTH_TIMEOUT_S = 2.0
ANSWER_TEMPERATURE = 0.0
# Six cited sentences of under 20 words fit well inside this budget.
ANSWER_MAX_TOKENS = 320
# The answer model groups citations as [1, 2]; the app links each [n] to its source.
GROUPED_CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)+)\]")
# The model sometimes copies the prompt's [n] placeholder or cites a number it was not given.
CITATION = re.compile(r"\s*\[([^\]]*)\]")
# A sentence ends at . ! or ? followed by a space or the end, so 7.1 m3 is not an end.
SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
COMPLETE_ENDINGS = (".", "!", "?", "]")
CITED = re.compile(r"\[(\d+)\]")
_FIX_WORDS = r"(?:fixed|solved|resolved|freed|regained|restored|repaired)"
FIX_QUESTION = re.compile(rf"\bwhat {_FIX_WORDS}|\bhow\b[^?]*\b{_FIX_WORDS}\b"
                          rf"|\b(?:was|were)\b[^?]*\b{_FIX_WORDS}\?", re.IGNORECASE)
NOT_STOPPED_SENTENCE = re.compile(
    rf"\s*{re.escape(NOT_STOPPED.rstrip('.'))}[^.!?\[]*(?:\s*\[\d+\])*[.!?]?(?:\s*\[\d+\])*")


class ModelError(RuntimeError):
    def __init__(self, server: str, reason: str) -> None:
        super().__init__(f"{server} model server {reason}")
        self.server = server


class ModelUnavailableError(ModelError):
    def __init__(self, server: str) -> None:
        super().__init__(server, "is not reachable")


def _split_citations(text: str) -> str:
    return GROUPED_CITATION.sub(
        lambda match: "".join(f"[{n.strip()}]" for n in match.group(1).split(",")), text)


def _still_a_problem(source: Source) -> bool:
    return (source.following[-1] if source.following else source.entry).problem


def _without_unshown_not_stopped(text: str, sources: Sequence[Source], question: str) -> str:
    """Drop the closing "no entry shows it stopped" unless the question asks what fixed the
    problem and every source the sentence (or else the answer) cites still ends on a problem."""
    closing = NOT_STOPPED_SENTENCE.search(text)
    if closing is None:
        return text
    cited = CITED.findall(closing.group(0)) or CITED.findall(text)
    if FIX_QUESTION.search(question) and cited and all(
            _still_a_problem(sources[int(n) - 1]) for n in cited):
        return text
    return (text[:closing.start()] + text[closing.end():]).strip() or NOT_COVERED


def tidy_answer(text: str, sources: Sequence[Source], question: str) -> str:
    """Keep only citations of the given sources, drop a closing "no entry shows it stopped" that
    the question or the sources do not call for, and drop a sentence cut off by the token limit."""
    def keep(match: re.Match[str]) -> str:
        number = match.group(1).strip()
        return match.group(0) if number.isdecimal() and 1 <= int(number) <= len(sources) else ""

    tidied = CITATION.sub(keep, _split_citations(text)).strip()
    # The model sometimes declines after it has answered; an answer and a decline contradict.
    if NOT_COVERED in tidied and tidied != NOT_COVERED:
        tidied = tidied.replace(NOT_COVERED, "").strip()
    tidied = _without_unshown_not_stopped(tidied, sources, question)
    if tidied.endswith(COMPLETE_ENDINGS):
        return tidied
    ends = [match.end() for match in SENTENCE_END.finditer(tidied)]
    return tidied[:ends[-1]] if ends else tidied


class LlmClient:
    def __init__(self, settings: Settings, prompts: Prompts,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._prompts = prompts
        self._urls = {ACTIVITY: settings.activity_url, PROBLEM: settings.problem_url,
                      ANSWER: settings.answer_url}
        self._http = httpx.AsyncClient(headers={"Authorization": f"Bearer {settings.llm_key}"},
                                       timeout=settings.model_timeout_s, transport=transport)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, kind: type[BaseException] | None, error: BaseException | None,
                        trace: TracebackType | None) -> None:
        await self._http.aclose()

    async def classify_activity(self, text: str, earlier: Sequence[str]) -> str:
        return await self._classify(ACTIVITY, self._prompts.activity_system,
                                    self._prompts.activity_labels, text, earlier)

    async def problem_probability(self, text: str, earlier: Sequence[str]) -> float:
        """P(problem) from the problem model's first token, with the label grammar on."""
        labels = self._prompts.problem_labels
        body = scored_request_body(self._prompts.problem_system,
                                   model_input(text, list(earlier)), labels)
        payload = await self._post(PROBLEM, body, self._settings.model_timeout_s)
        try:
            return label_probability(payload, PROBLEM, labels)
        except ValueError as error:
            raise ModelError(PROBLEM, f"sent no label probabilities: {error}") from error

    async def answer(self, question: str, entries: Sequence[Source]) -> str:
        user = answer_input(question, entries, self._prompts.glossary)
        body = chat_body(ANSWER_PROMPT, user, ANSWER_TEMPERATURE, ANSWER_MAX_TOKENS)
        text = await self._chat(ANSWER, body, self._settings.answer_timeout_s)
        return tidy_answer(text, entries, question)

    async def health(self) -> dict[str, bool]:
        names = list(self._urls)
        results = await asyncio.gather(*(self._healthy(name) for name in names))
        return dict(zip(names, results, strict=True))

    async def _classify(self, server: str, system: str, labels: Sequence[str], text: str,
                        earlier: Sequence[str]) -> str:
        body = request_body(system, model_input(text, list(earlier)), labels)
        label = await self._chat(server, body, self._settings.model_timeout_s)
        if label not in labels:
            raise ModelError(server, f"returned {label!r}, which is not one of its labels")
        return label

    async def _chat(self, server: str, body: dict[str, Any], timeout_s: float) -> str:
        payload = await self._post(server, body, timeout_s)
        try:
            return reply_text(payload)
        except ValueError as error:
            raise ModelError(server, f"sent an unreadable reply: {error}") from error

    async def _post(self, server: str, body: dict[str, Any], timeout_s: float) -> Any:
        try:
            response = await self._http.post(f"{self._urls[server]}{CHAT_PATH}", json=body,
                                             timeout=timeout_s)
        except httpx.TransportError as error:
            raise ModelUnavailableError(server) from error
        # llama-server answers 503 while it is still loading the model.
        if response.status_code == httpx.codes.SERVICE_UNAVAILABLE:
            raise ModelUnavailableError(server)
        if response.is_error:
            excerpt = response.text[:REPLY_EXCERPT_CHARS]
            raise ModelError(server, f"returned HTTP {response.status_code}: {excerpt}")
        try:
            return response.json()
        except ValueError as error:
            raise ModelError(server, f"sent an unreadable reply: {error}") from error

    async def _healthy(self, server: str) -> bool:
        try:
            response = await self._http.get(f"{self._urls[server]}{HEALTH_PATH}",
                                            timeout=HEALTH_TIMEOUT_S)
        except httpx.TransportError:
            return False  # a server that cannot be reached is exactly what health reports
        return response.status_code == httpx.codes.OK
