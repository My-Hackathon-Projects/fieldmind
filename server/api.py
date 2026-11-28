"""The API routes and the services they share, injected once per app."""

import asyncio
import time
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from typing import Annotated, Any, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from starlette.concurrency import run_in_threadpool

from pipeline.data.labels import PROBLEM
from server.auth import require_token
from server.llm import MS_PER_S, Answer, Classification
from server.prompts import Source
from server.schemas import (
    AskRequest,
    AskResponse,
    ClassifyRequest,
    ClassifyResponse,
    EntryOut,
    HealthResponse,
    SourceOut,
    SpeakRequest,
    StatsResponse,
    StatsRow,
    TranscriptResponse,
    WellboresResponse,
)
from server.settings import Settings
from server.store import ID_SEPARATOR, Entry, split_id
from server.upload import read_audio
from server.voice.base import SpeechToText, TextToSpeech
from server.voice.select import backend_name

SIMILAR_ENTRIES = 3
# Five entries give the answer model several past occurrences to compare. What was done about a
# problem is logged in the entries right after it. The five problem entries whose comment and two
# following comments are longest (9063 characters) measured 3120 prompt tokens with the answer
# model's tokenizer, which leaves room for the answer in the server's 4096 tokens.
ASK_SOURCES = 5
FOLLOWING_ENTRIES = 2
FIELD_DOC_PREFIX = "field-"
# A field entry is the only row of its own report, and the request carries no duration.
FIELD_ROW = 1
FIELD_HOURS = 0.0
# The crew's problem type comes from the report system, which a spoken field entry never passes.
FIELD_PROBLEM_TYPE = ""
WAV_MEDIA_TYPE = "audio/wav"


class EntryStore(Protocol):
    def wellbores(self) -> list[str]: ...
    def require_wellbore(self, wellbore: str) -> str: ...
    def stats(self) -> list[dict[str, Any]]: ...
    def insert(self, entry: Entry) -> None: ...
    def following(self, entry_id: str, count: int) -> list[Entry]: ...


class EntrySearch(Protocol):
    def similar(self, text: str, k: int,
                wellbore: str | None = None) -> list[tuple[Entry, float]]: ...
    def add(self, entry: Entry) -> None: ...


class Models(Protocol):
    async def classify_activity(self, text: str, earlier: Sequence[str]) -> Classification: ...
    async def classify_problem(self, text: str, earlier: Sequence[str]) -> Classification: ...
    async def answer(self, question: str, entries: Sequence[Source]) -> Answer: ...
    async def health(self) -> dict[str, bool]: ...


@dataclass(frozen=True)
class Services:
    settings: Settings
    store: EntryStore
    retriever: EntrySearch
    llm: Models
    stt: SpeechToText
    tts: TextToSpeech


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(get_services)]
public = APIRouter(prefix="/api")


def _elapsed_ms(start: float) -> float:
    return (time.perf_counter() - start) * MS_PER_S


def _wellbore(store: EntryStore, wellbore: str | None) -> str | None:
    if wellbore is None:
        return None
    try:
        return store.require_wellbore(wellbore)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err


def _with_following(store: EntryStore, entries: Sequence[Entry]) -> list[Source]:
    return [Source(entry, tuple(store.following(entry.id, FOLLOWING_ENTRIES))) if entry.problem
            else Source(entry) for entry in entries]


def _record(services: Services, entry: Entry) -> None:
    services.store.insert(entry)
    services.retriever.add(entry)


@public.get("/health")
async def health(services: ServicesDep) -> HealthResponse:
    servers = await services.llm.health()
    return HealthResponse(ok=all(servers.values()), servers=servers,
                          voice=backend_name(services.settings))


def protected(token: str) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(require_token(token))])

    @router.get("/wellbores")
    def wellbores(services: ServicesDep) -> WellboresResponse:
        return WellboresResponse(wellbores=services.store.wellbores())

    @router.get("/stats")
    def stats(services: ServicesDep) -> StatsResponse:
        return StatsResponse(rows=[StatsRow(**row) for row in services.store.stats()])

    @router.post("/classify")
    async def classify(body: ClassifyRequest, services: ServicesDep) -> ClassifyResponse:
        start = time.perf_counter()
        wellbore = _wellbore(services.store, body.wellbore)
        activity, problem, similar = await asyncio.gather(
            services.llm.classify_activity(body.text, body.earlier),
            services.llm.classify_problem(body.text, body.earlier),
            run_in_threadpool(services.retriever.similar, body.text, SIMILAR_ENTRIES, wellbore))
        is_problem = problem.label == PROBLEM
        if wellbore is not None:
            entry_id = f"{FIELD_DOC_PREFIX}{uuid.uuid4().hex}{ID_SEPARATOR}{FIELD_ROW}"
            await run_in_threadpool(_record, services, Entry(
                id=entry_id, wellbore=wellbore, date=date.today().isoformat(),
                hours=FIELD_HOURS, text=body.text, activity=activity.label, problem=is_problem,
                problem_type=FIELD_PROBLEM_TYPE))
        return ClassifyResponse(activity=activity.label, problem=is_problem,
                                ms=_elapsed_ms(start),
                                similar=[EntryOut.of(entry) for entry, _ in similar])

    @router.post("/ask")
    async def ask(body: AskRequest, services: ServicesDep) -> AskResponse:
        start = time.perf_counter()
        wellbore = _wellbore(services.store, body.wellbore)
        hits = await run_in_threadpool(services.retriever.similar, body.question, ASK_SOURCES,
                                       wellbore)
        # Numbered oldest first, so the model tells events in the order they happened.
        entries = sorted((entry for entry, _ in hits),
                         key=lambda entry: (entry.date, split_id(entry.id)))
        context = await run_in_threadpool(_with_following, services.store, entries)
        answer = await services.llm.answer(body.question, context)
        sources = [SourceOut(n=n, **asdict(entry))
                   for n, entry in enumerate(entries, start=1)]
        return AskResponse(answer=answer.text, sources=sources, ms=_elapsed_ms(start))

    @router.post("/tts")
    async def tts(body: SpeakRequest, services: ServicesDep) -> Response:
        wav = await run_in_threadpool(services.tts.speak, body.text)
        return Response(wav, media_type=WAV_MEDIA_TYPE)

    @router.post("/stt")
    async def stt(request: Request, services: ServicesDep) -> TranscriptResponse:
        audio, suffix = await read_audio(request, services.settings.max_audio_bytes)
        transcript = await run_in_threadpool(services.stt.transcribe, audio, suffix)
        return TranscriptResponse(text=transcript.text, ms=transcript.ms)

    return router
