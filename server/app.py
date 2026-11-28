"""The FieldMind app: API routes, error mapping, security headers and the static PWA.

create_app takes its services so tests can pass fakes; the module-level app builds the real ones
once at start-up.
"""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from server.api import EntrySearch, EntryStore, Models, Services, model_files, protected, public
from server.llm import LlmClient, ModelError, ModelUnavailable
from server.pairing import pairing_banner
from server.prompts import load_prompts
from server.retrieval import Retriever
from server.security import add_security_headers
from server.settings import Settings, settings
from server.store import Store
from server.voice.base import SpeechToText, TextToSpeech, VoiceError
from server.voice.select import voice_backends

log = logging.getLogger(__name__)

Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


def _add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ModelUnavailable)
    async def model_unavailable(request: Request, err: ModelUnavailable) -> JSONResponse:
        log.warning("%s", err, extra={"server": err.server, "path": request.url.path})
        return JSONResponse({"detail": f"{err.server} model server is not reachable"},
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE)

    @app.exception_handler(ModelError)
    async def model_error(request: Request, err: ModelError) -> JSONResponse:
        log.warning("%s", err, extra={"server": err.server, "path": request.url.path})
        return JSONResponse({"detail": str(err)}, status_code=status.HTTP_502_BAD_GATEWAY)

    @app.exception_handler(VoiceError)
    async def voice_error(request: Request, err: VoiceError) -> JSONResponse:
        log.warning("%s", err, extra={"path": request.url.path})
        return JSONResponse({"detail": str(err)},
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE)


def build_app(settings: Settings, lifespan: Lifespan | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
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
        store = Store(settings.chdb_path)
        try:
            retriever = Retriever(store.entries())
            stt, tts = voice_backends(settings)
            async with LlmClient(settings, load_prompts(settings.data_dir)) as llm:
                app.state.services = Services(settings, store, retriever, llm, stt, tts)
                print(pairing_banner(settings), flush=True)
                yield
        finally:
            store.close()

    return lifespan


app = build_app(settings, serving(settings))
