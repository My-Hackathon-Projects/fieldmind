"""The API routes and the services they share, injected once per app."""

import asyncio
import time
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from starlette.concurrency import run_in_threadpool

from pipeline.data.labels import PROBLEM
from server.auth import require_token
from server.incidents import IncidentIndex
from server.modelfiles import ModelFiles, model_router
from server.prompts import ACTIVITY, Source, load_prompts
from server.question import Question, parse_question
from server.safety import ProblemRules, decide, load_rules
from server.schemas import (
    AskRequest,
    AskResponse,
    ClassifyRequest,
    ClassifyResponse,
    EntryOut,
    FieldEntryRequest,
    FieldEntryResponse,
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
# A phone left away from the laptop longer than this, or with a wrong clock, sends dates that no
# report covers; the phone keeps such an entry and shows why it was refused.
SYNC_WINDOW_DAYS = 30
# The phone and the laptop set their clocks from different sources.
CLOCK_TOLERANCE = timedelta(minutes=5)
MODELS_PATH = "/models"
GGUF_SUFFIX = ".gguf"
# make gguf writes the laptop's fm-<task>-q8_0.gguf; make phone-gguf writes the phone's copy
# fm-<task>-phone-q4_k_m.gguf beside it.
LAPTOP_SUFFIX = "-q8_0.gguf"
PHONE_SUFFIX = "-phone-q4_k_m.gguf"
UNKNOWN_WELLBORE = "unknown wellbore"


class EntryStore(Protocol):
    def wellbores(self) -> list[str]: ...
    def require_wellbore(self, wellbore: str) -> str: ...
    def require_room(self) -> None: ...
    def stats(self) -> list[dict[str, Any]]: ...
    def insert(self, entry: Entry) -> None: ...
    def entry(self, entry_id: str) -> Entry | None: ...
    def add_once(self, entry: Entry) -> tuple[Entry, bool]: ...
    def following(self, entry_id: str, count: int) -> list[Entry]: ...
    def wellbore_entries(self, wellbore: str) -> list[Entry]: ...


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
class FieldDraft:
    """A field entry before the models label it."""

    id: str
    wellbore: str
    date: str
    text: str

    def labelled(self, activity: str, *, problem: bool) -> Entry:
        return Entry(id=self.id, wellbore=self.wellbore, date=self.date, hours=FIELD_HOURS,
                     text=self.text, activity=activity, problem=problem,
                     problem_type=FIELD_PROBLEM_TYPE)


@dataclass(frozen=True)
class Services:
    settings: Settings
    store: EntryStore
    retriever: EntrySearch
    llm: Models
    stt: SpeechToText
    tts: TextToSpeech
    rules: ProblemRules = field(default_factory=load_rules)
    incidents: IncidentIndex | None = None


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


ServicesDep = Annotated[Services, Depends(get_services)]
public = APIRouter(prefix="/api")


def known_wellbore(store: EntryStore, wellbore: str) -> str:
    try:
        return store.require_wellbore(wellbore)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNKNOWN_WELLBORE) from err


def requested_wellbore(store: EntryStore, wellbore: str | None) -> str | None:
    """No wellbore, or one the store holds; 422 for any other."""
    return None if wellbore is None else known_wellbore(store, wellbore)


def _logged_date(logged_at: datetime, now: datetime) -> str:
    """The calendar day on the phone when the entry was logged, if that time is plausible."""
    if logged_at > now + CLOCK_TOLERANCE:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "the entry's time is in the future")
    if logged_at < now - timedelta(days=SYNC_WINDOW_DAYS):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"the entry was logged more than {SYNC_WINDOW_DAYS} days ago")
    return logged_at.date().isoformat()


def _field_entry_id(name: str) -> str:
    return f"{FIELD_DOC_PREFIX}{name}{ID_SEPARATOR}{FIELD_ROW}"


def _with_following(store: EntryStore, entries: Sequence[Entry]) -> list[Source]:
    return [Source(entry, tuple(store.following(entry.id, FOLLOWING_ENTRIES))) if entry.problem
            else Source(entry) for entry in entries]


def ask_sources(store: EntryStore, retriever: EntrySearch, question: Question,
                wellbore: str | None) -> list[Source]:
    """What the answer model is shown for a question: the best ASK_SOURCES entries numbered
    oldest first, so the model tells events in the order they happened, each problem entry with
    what its report logged next."""
    hits = retriever.ask(question, ASK_SOURCES, wellbore)
    entries = sorted((entry for entry, _ in hits),
                     key=lambda entry: (entry.date, split_id(entry.id)))
    return _with_following(store, entries)


def _record(services: Services, entry: Entry) -> None:
    services.store.insert(entry)
    services.retriever.add(entry)


def _record_once(services: Services, entry: Entry) -> tuple[Entry, bool]:
    stored, recorded = services.store.add_once(entry)
    if recorded:
        services.retriever.add(stored)
    return stored, recorded


async def _labelled(services: Services, draft: FieldDraft, earlier: Sequence[str]) -> Entry:
    activity, probability = await asyncio.gather(
        services.llm.classify_activity(draft.text, earlier),
        services.llm.problem_probability(draft.text, earlier))
    decision = decide(probability, draft.text, services.rules)
    return draft.labelled(activity, problem=decision.problem)


def _model_file(task: str) -> str:
    return f"{task}{GGUF_SUFFIX}"


def model_url(task: str, served: ModelFiles) -> str:
    """The phone caches a model by its URL, so the URL changes whenever the file is replaced.

    The file must still be the one start-up recorded, so the URL never names a file the server
    would refuse to send.
    """
    identity = served.identity(_model_file(task))
    return f"{MODELS_PATH}/{_model_file(task)}?v={identity.size:x}-{identity.mtime_ns:x}"


def phone_file(laptop: Path) -> Path:
    """The phone's 4-bit copy beside the laptop's file when make phone-gguf built it, else the
    laptop's file: both 8-bit files do not fit an iPhone tab together."""
    phone = laptop.with_name(laptop.name.removesuffix(LAPTOP_SUFFIX) + PHONE_SUFFIX)
    return phone if phone.is_file() else laptop


def classifier_files(settings: Settings) -> ModelFiles:
    """Exactly the two classifier files, for the phone to run them; nothing else in models/."""
    return ModelFiles(settings.models_dir, {
        _model_file(ACTIVITY): phone_file(settings.activity_model),
        _model_file(PROBLEM): phone_file(settings.problem_model)})


def model_files(served: ModelFiles) -> APIRouter:
    return model_router(MODELS_PATH, served)


@public.get("/health")
async def health(services: ServicesDep) -> HealthResponse:
    servers = await services.llm.health()
    return HealthResponse(ok=all(servers.values()), servers=servers,
                          voice=backend_name(services.settings))


def protected(token: str, served: ModelFiles) -> APIRouter:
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
        return OnDeviceResponse(
            problem=OnDeviceModel(url=model_url(PROBLEM, served),
                                  system=prompts.problem_system,
                                  labels=list(prompts.problem_labels)),
            activity=OnDeviceModel(url=model_url(ACTIVITY, served),
                                   system=prompts.activity_system,
                                   labels=list(prompts.activity_labels)),
            alert=OnDeviceAlert(threshold=services.rules.threshold,
                                safety_terms=services.rules.terms_source))

    @router.post("/classify")
    async def classify(body: ClassifyRequest, services: ServicesDep) -> ClassifyResponse:
        start = time.perf_counter()
        wellbore = requested_wellbore(services.store, body.wellbore)
        if wellbore is not None:
            services.store.require_room()
        activity, probability, similar = await asyncio.gather(
            services.llm.classify_activity(body.text, body.earlier),
            services.llm.problem_probability(body.text, body.earlier),
            run_in_threadpool(services.retriever.similar, body.text, SIMILAR_ENTRIES, wellbore))
        decision = decide(probability, body.text, services.rules)
        if wellbore is not None:
            today = datetime.now(UTC).astimezone().date().isoformat()
            draft = FieldDraft(_field_entry_id(uuid.uuid4().hex), wellbore, today, body.text)
            await run_in_threadpool(_record, services,
                                    draft.labelled(activity, problem=decision.problem))
        return ClassifyResponse(activity=activity, problem=decision.problem,
                                problem_confidence=decision.confidence,
                                problem_reasons=decision.reasons, safety_terms=decision.terms,
                                ms=elapsed_ms(start),
                                similar=[EntryOut.of(entry) for entry, _ in similar])

    @router.post("/entries")
    async def field_entry(body: FieldEntryRequest, services: ServicesDep) -> FieldEntryResponse:
        """An entry logged on the phone while the laptop was away. The laptop labels it with its
        own models, as /api/classify would have; a resent id is answered from the store."""
        wellbore = known_wellbore(services.store, body.wellbore)
        day = _logged_date(body.logged_at, datetime.now(UTC))
        entry_id = _field_entry_id(body.id)
        similar = await run_in_threadpool(services.retriever.similar, body.text,
                                          SIMILAR_ENTRIES, wellbore)
        known = await run_in_threadpool(services.store.entry, entry_id)
        if known is None:
            services.store.require_room()
            draft = FieldDraft(entry_id, wellbore, day, body.text)
            entry = await _labelled(services, draft, body.earlier)
            stored, recorded = await run_in_threadpool(_record_once, services, entry)
        else:
            stored, recorded = known, False
        return FieldEntryResponse(entry=EntryOut.of(stored), recorded=recorded,
                                  similar=[EntryOut.of(entry) for entry, _ in similar
                                           if entry.id != entry_id])

    @router.post("/ask")
    async def ask(body: AskRequest, services: ServicesDep) -> AskResponse:
        start = time.perf_counter()
        wellbore = requested_wellbore(services.store, body.wellbore)
        question = parse_question(body.question, services.store.wellbores())
        context = await run_in_threadpool(ask_sources, services.store, services.retriever,
                                          question, wellbore)
        answer = await services.llm.answer(body.question, context)
        sources = [SourceOut(n=n, **asdict(source.entry))
                   for n, source in enumerate(context, start=1)]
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
