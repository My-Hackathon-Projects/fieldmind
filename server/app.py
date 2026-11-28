"""The FieldMind app: request limits, API routes, error mapping, security headers and the PWA.

create_app takes its services so tests can pass fakes; the module-level app builds the real ones
once at start-up.
"""

import logging
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from server.api import EntrySearch, EntryStore, Models, Services, model_files, protected, public
from server.limits import RequestLimits
from server.llm import LlmClient, ModelError, ModelUnavailable
from server.pairing import startup_banner
from server.prompts import load_prompts
from server.retrieval import Retriever
from server.security import add_security_headers
from server.settings import Settings, settings
from server.store import FieldLogFull, Store
from server.voice.base import SpeechToText, TextToSpeech, UnusableRecording, VoiceError
from server.voice.select import voice_backends

log = logging.getLogger(__name__)

Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]
# The submitted value and the rule's context are left out, so a 422 never echoes the request.
VALIDATION_ERROR_FIELDS = ("type", "loc", "msg")
VOICE_FAILED = "the speech service failed"
FIELD_LOG_FULL = "the field log is full; clear it with make db on the laptop"


def _add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, err: RequestValidationError) -> JSONResponse:
        errors = [{field: error[field] for field in VALIDATION_ERROR_FIELDS}
                  for error in err.errors()]
        return JSONResponse({"detail": errors},
                            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)

    @app.exception_handler(FieldLogFull)
    async def field_log_full(request: Request, err: FieldLogFull) -> JSONResponse:
        log.warning("%s", err, extra={"path": request.url.path})
        return JSONResponse({"detail": FIELD_LOG_FULL},
                            status_code=status.HTTP_507_INSUFFICIENT_STORAGE)

    @app.exception_handler(ModelUnavailable)
    async def model_unavailable(request: Request, err: ModelUnavailable) -> JSONResponse:
        log.warning("%s", err, extra={"server": err.server, "path": request.url.path})
        return JSONResponse({"detail": f"{err.server} model server is not reachable"},
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE)

    @app.exception_handler(ModelError)
    async def model_error(request: Request, err: ModelError) -> JSONResponse:
        log.warning("%s", err, extra={"server": err.server, "path": request.url.path})
        return JSONResponse({"detail": f"the {err.server} model server returned an error"},
                            status_code=status.HTTP_502_BAD_GATEWAY)

    # The more specific handler wins: no speech is for the user to redo, not an outage.
    @app.exception_handler(UnusableRecording)
    async def unusable_recording(request: Request, err: UnusableRecording) -> JSONResponse:
        log.info("%s", err, extra={"path": request.url.path})
        return JSONResponse({"detail": err.reason},
                            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)

    @app.exception_handler(VoiceError)
    async def voice_error(request: Request, err: VoiceError) -> JSONResponse:
        log.warning("%s", err, extra={"path": request.url.path})
        return JSONResponse({"detail": VOICE_FAILED},
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE)


def build_app(settings: Settings, lifespan: Lifespan | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    # Added first so it runs inside the security headers, and its refusals carry them too.
    app.add_middleware(RequestLimits, settings=settings)
    add_security_headers(app)
    _add_error_handlers(app)
    app.include_router(public)
    app.include_router(protected(settings.token))
    app.include_router(model_files(settings))
    app.mount("/", StaticFiles(directory=str(settings.web_dir), html=True), name="web")
    return app


def create_app(settings: Settings, store: EntryStore, retriever: EntrySearch, llm: Models,
               stt: SpeechToText, tts: TextToSpeech) -> FastAPI:
    app = build_app(settings)
    app.state.services = Services(settings, store, retriever, llm, stt, tts)
    return app


def serving(settings: Settings) -> Lifespan:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store = Store(settings.chdb_path, settings.max_field_entries)
        try:
            retriever = Retriever(store.entries())
            stt, tts = voice_backends(settings)
            async with LlmClient(settings, load_prompts(settings.data_dir)) as llm:
                app.state.services = Services(settings, store, retriever, llm, stt, tts)
                print(startup_banner(settings, sys.stdout.isatty()), flush=True)
                yield
        finally:
            store.close()

    return lifespan


app = build_app(settings, serving(settings))
