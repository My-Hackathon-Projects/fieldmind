"""Async client for the local llama-servers: the activity and problem classifiers and the answer
model. A server that cannot be reached raises ModelUnavailable, which the API returns as 503.
"""

import asyncio
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self

import httpx

from pipeline.data.context import model_input
from pipeline.data.labels import PROBLEM
from pipeline.inference.chat import CHAT_PATH, chat_body, reply_text, request_body
from server.prompts import ACTIVITY, ANSWER_PROMPT, Prompts, Source, answer_input
from server.settings import Settings

ANSWER = "answer"
HEALTH_PATH = "/health"
HEALTH_TIMEOUT_S = 2.0
ANSWER_TEMPERATURE = 0.0
# Six cited sentences of under 20 words fit well inside this budget.
ANSWER_MAX_TOKENS = 320
ERROR_EXCERPT_CHARS = 200
MS_PER_S = 1000.0
# The answer model groups citations as [1, 2]; the app links each [n] to its source.
GROUPED_CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)+)\]")


class ModelError(RuntimeError):
    def __init__(self, server: str, reason: str) -> None:
        super().__init__(f"{server} model server {reason}")
        self.server = server


class ModelUnavailable(ModelError):
    def __init__(self, server: str) -> None:
        super().__init__(server, "is not reachable")


@dataclass(frozen=True)
class Classification:
    label: str
    ms: float


@dataclass(frozen=True)
class Answer:
    text: str
    ms: float


def _split_citations(text: str) -> str:
    return GROUPED_CITATION.sub(
        lambda match: "".join(f"[{n.strip()}]" for n in match.group(1).split(",")), text)


class LlmClient:
    """One shared connection pool for the three model servers; close it with aclose()."""

    def __init__(self, settings: Settings, prompts: Prompts,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._prompts = prompts
        self._urls = {ACTIVITY: settings.activity_url, PROBLEM: settings.problem_url,
                      ANSWER: settings.answer_url}
        self._http = httpx.AsyncClient(headers={"Authorization": f"Bearer {settings.llm_key}"},
                                       timeout=settings.model_timeout_s, transport=transport)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, kind: type[BaseException] | None, error: BaseException | None,
                        trace: TracebackType | None) -> None:
        await self.aclose()

    async def classify_activity(self, text: str, earlier: Sequence[str]) -> Classification:
        return await self._classify(ACTIVITY, self._prompts.activity_system,
                                    self._prompts.activity_labels, text, earlier)

    async def classify_problem(self, text: str, earlier: Sequence[str]) -> Classification:
        return await self._classify(PROBLEM, self._prompts.problem_system,
                                    self._prompts.problem_labels, text, earlier)

    async def answer(self, question: str, entries: Sequence[Source]) -> Answer:
        user = answer_input(question, entries, self._prompts.glossary)
        body = chat_body(ANSWER_PROMPT, user, ANSWER_TEMPERATURE, ANSWER_MAX_TOKENS)
        text, ms = await self._chat(ANSWER, body, self._settings.answer_timeout_s)
        return Answer(text=_split_citations(text), ms=ms)

    async def health(self) -> dict[str, bool]:
        names = list(self._urls)
        results = await asyncio.gather(*(self._healthy(name) for name in names))
        return dict(zip(names, results, strict=True))

    async def _classify(self, server: str, system: str, labels: Sequence[str], text: str,
                        earlier: Sequence[str]) -> Classification:
        body = request_body(system, model_input(text, list(earlier)), labels)
        label, ms = await self._chat(server, body, self._settings.model_timeout_s)
        if label not in labels:
            raise ModelError(server, f"returned {label!r}, which is not one of its labels")
        return Classification(label=label, ms=ms)

    async def _chat(self, server: str, body: dict[str, Any], timeout_s: float) -> tuple[str, float]:
        start = time.perf_counter()
        try:
            response = await self._http.post(f"{self._urls[server]}{CHAT_PATH}", json=body,
                                             timeout=timeout_s)
        except httpx.TransportError as error:
            raise ModelUnavailable(server) from error
        # llama-server answers 503 while it is still loading the model.
        if response.status_code == httpx.codes.SERVICE_UNAVAILABLE:
            raise ModelUnavailable(server)
        if response.is_error:
            excerpt = response.text[:ERROR_EXCERPT_CHARS]
            raise ModelError(server, f"returned HTTP {response.status_code}: {excerpt}")
        try:
            text = reply_text(response.json())
        except ValueError as error:
            raise ModelError(server, f"sent an unreadable reply: {error}") from error
        return text, (time.perf_counter() - start) * MS_PER_S

    async def _healthy(self, server: str) -> bool:
        try:
            response = await self._http.get(f"{self._urls[server]}{HEALTH_PATH}",
                                            timeout=HEALTH_TIMEOUT_S)
        except httpx.TransportError:
            return False  # a server that cannot be reached is exactly what health reports
        return response.status_code == httpx.codes.OK
