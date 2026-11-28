"""The API routes and the services they share, injected once per app."""

import asyncio
import time
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from pipeline.data.labels import PROBLEM
from pipeline.paths import inside, owner_only
from server.auth import require_token
from server.prompts import ACTIVITY, Source, load_prompts
from server.question import Question, parse_question
from server.safety import ProblemRules, decide, load_rules
from server.schemas import (
    AskRequest,
    AskResponse,
    ClassifyRequest,
    ClassifyResponse,
    EntryOut,
    HealthResponse,
    OnDeviceAlert,
    OnDeviceModel,
    OnDeviceResponse,
    SourceOut,
    SpeakRequest,
    StatsResponse,
    StatsRow,
    TranscriptResponse,
    WellboresResponse,
)
from server.settings import Settings
from server.store import ID_SEPARATOR, Entry, split_id
from server.timing import elapsed_ms
from server.upload import read_audio
from server.voice.base import WAV_MEDIA_TYPE, SpeechToText, TextToSpeech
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
MODELS_PATH = "/models"
GGUF_SUFFIX = ".gguf"
GGUF_MEDIA_TYPE = "application/octet-stream"
UNKNOWN_WELLBORE = "unknown wellbore"
NOT_SERVED = "not served"


class EntryStore(Protocol):
    def wellbores(self) -> list[str]: ...
    def require_wellbore(self, wellbore: str) -> str: ...
    def require_room(self) -> None: ...
    def stats(self) -> list[dict[str, Any]]: ...
    def insert(self, entry: Entry) -> None: ...
    def following(self, entry_id: str, count: int) -> list[Entry]: ...


class EntrySearch(Protocol):
    def similar(self, text: str, k: int,
                wellbore: str | None = None) -> list[tuple[Entry, float]]: ...
    def ask(self, question: Question, k: int,
            wellbore: str | None = None) -> list[tuple[Entry, float]]: ...
    def add(self, entry: Entry) -> None: ...


class Models(Protocol):
    async def classify_activity(self, text: str, earlier: Sequence[str]) -> str: ...
    async def problem_probability(self, text: str, earlier: Sequence[str]) -> float: ...
    async def answer(self, question: str, entries: Sequence[Source]) -> str: ...
    async def health(self) -> dict[str, bool]: ...


@dataclass(frozen=True)
class Services:
    settings: Settings
    store: EntryStore
    retriever: EntrySearch
    llm: Models
    stt: SpeechToText
    tts: TextToSpeech
    rules: ProblemRules = field(default_factory=load_rules)


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(get_services)]
public = APIRouter(prefix="/api")


def _wellbore(store: EntryStore, wellbore: str | None) -> str | None:
    if wellbore is None:
        return None
    try:
        return store.require_wellbore(wellbore)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNKNOWN_WELLBORE) from err


def _with_following(store: EntryStore, entries: Sequence[Entry]) -> list[Source]:
    return [Source(entry, tuple(store.following(entry.id, FOLLOWING_ENTRIES))) if entry.problem
            else Source(entry) for entry in entries]


def _record(services: Services, entry: Entry) -> None:
    services.store.insert(entry)
    services.retriever.add(entry)


def _model_file(task: str) -> str:
    return f"{task}{GGUF_SUFFIX}"


def model_url(task: str, path: Path) -> str:
    """The phone caches a model by its URL, so the URL changes whenever the file is replaced."""
    stat = path.stat()
    return f"{MODELS_PATH}/{_model_file(task)}?v={stat.st_size:x}-{stat.st_mtime_ns:x}"


def _served_file(path: Path, folder: Path) -> Path:
    """The resolved path, refused when it leads outside folder or when another account could
    replace it or, while it is missing, create it."""
    resolved = inside(path, folder)
    owner_only(next(part for part in (resolved, *resolved.parents) if part.exists()))
    return resolved


def model_files(settings: Settings) -> APIRouter:
    """Exactly the two classifier files, for the phone to run them; nothing else in models/."""
    files = {_model_file(ACTIVITY): _served_file(settings.activity_model, settings.models_dir),
             _model_file(PROBLEM): _served_file(settings.problem_model, settings.models_dir)}
    # Public on the LAN like the app shell: wllama sizes the download with a HEAD request that
    # carries no headers, so it cannot send the pairing token.
    router = APIRouter(prefix=MODELS_PATH)

    @router.api_route("/{name}", methods=["GET", "HEAD"])
    def model_file(name: str) -> FileResponse:
        path = files.get(name)
        if path is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_SERVED)
        return FileResponse(path, media_type=GGUF_MEDIA_TYPE)

    return router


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

    @router.get("/ondevice")
    def ondevice(services: ServicesDep) -> OnDeviceResponse:
        prompts = load_prompts(services.settings.data_dir)
        settings = services.settings
        return OnDeviceResponse(
            problem=OnDeviceModel(url=model_url(PROBLEM, settings.problem_model),
                                  system=prompts.problem_system,
                                  labels=list(prompts.problem_labels)),
            activity=OnDeviceModel(url=model_url(ACTIVITY, settings.activity_model),
                                   system=prompts.activity_system,
                                   labels=list(prompts.activity_labels)),
            alert=OnDeviceAlert(threshold=services.rules.threshold,
                                safety_terms=services.rules.terms_source))

    @router.post("/classify")
    async def classify(body: ClassifyRequest, services: ServicesDep) -> ClassifyResponse:
        start = time.perf_counter()
        wellbore = _wellbore(services.store, body.wellbore)
        if wellbore is not None:
            services.store.require_room()
        activity, probability, similar = await asyncio.gather(
            services.llm.classify_activity(body.text, body.earlier),
            services.llm.problem_probability(body.text, body.earlier),
            run_in_threadpool(services.retriever.similar, body.text, SIMILAR_ENTRIES, wellbore))
        decision = decide(probability, body.text, services.rules)
        if wellbore is not None:
            entry_id = f"{FIELD_DOC_PREFIX}{uuid.uuid4().hex}{ID_SEPARATOR}{FIELD_ROW}"
            await run_in_threadpool(_record, services, Entry(
                id=entry_id, wellbore=wellbore, date=date.today().isoformat(),
                hours=FIELD_HOURS, text=body.text, activity=activity,
                problem=decision.problem, problem_type=FIELD_PROBLEM_TYPE))
        return ClassifyResponse(activity=activity, problem=decision.problem,
                                problem_confidence=decision.confidence,
                                problem_reasons=decision.reasons, safety_terms=decision.terms,
                                ms=elapsed_ms(start),
                                similar=[EntryOut.of(entry) for entry, _ in similar])

    @router.post("/ask")
    async def ask(body: AskRequest, services: ServicesDep) -> AskResponse:
        start = time.perf_counter()
        wellbore = _wellbore(services.store, body.wellbore)
        question = parse_question(body.question, services.store.wellbores())
        hits = await run_in_threadpool(services.retriever.ask, question, ASK_SOURCES, wellbore)
        # Numbered oldest first, so the model tells events in the order they happened.
        entries = sorted((entry for entry, _ in hits),
                         key=lambda entry: (entry.date, split_id(entry.id)))
        context = await run_in_threadpool(_with_following, services.store, entries)
        answer = await services.llm.answer(body.question, context)
        sources = [SourceOut(n=n, **asdict(entry)) for n, entry in enumerate(entries, start=1)]
        return AskResponse(answer=answer, sources=sources, ms=elapsed_ms(start))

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
