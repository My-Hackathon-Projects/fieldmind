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

from server.api import Services, classifier_files, model_files, protected, public
from server.hidden import flags_file, hidden_router
from server.incident_routes import incident_router
from server.incidents import IncidentIndex, NoIncidentsError
from server.limits import RequestLimits
from server.llm import LlmClient, ModelError, ModelUnavailableError
from server.pairing import startup_banner
from server.prompts import load_prompts
from server.retrieval import Retriever
from server.security import add_security_headers
from server.settings import Settings
from server.settings import settings as default_settings
from server.shift_brief_routes import brief_router
from server.store import FieldLogFullError, Store
from server.voice.base import UnusableRecordingError, VoiceError
from server.voice.select import voice_backends

log = logging.getLogger(__name__)

Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]
# The submitted value and the rule's context are left out, so a 422 never echoes the request.
VALIDATION_ERROR_FIELDS = ("type", "loc", "msg")
VOICE_FAILED = "the speech service failed"
FIELD_LOG_FULL = "the field log is full; clear it with make db on the laptop"


def _add_error_handlers(application: FastAPI) -> None:
    @application.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, err: RequestValidationError) -> JSONResponse:
        errors = [{field: error[field] for field in VALIDATION_ERROR_FIELDS}
                  for error in err.errors()]
        return JSONResponse({"detail": errors},
                            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)

    @application.exception_handler(FieldLogFullError)
    async def field_log_full(request: Request, err: FieldLogFullError) -> JSONResponse:
        log.warning("%s", err, extra={"path": request.url.path})
        return JSONResponse({"detail": FIELD_LOG_FULL},
                            status_code=status.HTTP_507_INSUFFICIENT_STORAGE)

    @application.exception_handler(ModelUnavailableError)
    async def model_unavailable(request: Request, err: ModelUnavailableError) -> JSONResponse:
        log.warning("%s", err, extra={"server": err.server, "path": request.url.path})
        return JSONResponse({"detail": f"{err.server} model server is not reachable"},
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE)

    @application.exception_handler(ModelError)
    async def model_error(request: Request, err: ModelError) -> JSONResponse:
        log.warning("%s", err, extra={"server": err.server, "path": request.url.path})
        return JSONResponse({"detail": f"the {err.server} model server returned an error"},
                            status_code=status.HTTP_502_BAD_GATEWAY)

    # The more specific handler wins: no speech is for the user to redo, not an outage.
    @application.exception_handler(UnusableRecordingError)
    async def unusable_recording(request: Request, err: UnusableRecordingError) -> JSONResponse:
        log.info("%s", err, extra={"path": request.url.path})
        return JSONResponse({"detail": err.reason},
                            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)

    @application.exception_handler(VoiceError)
    async def voice_error(request: Request, err: VoiceError) -> JSONResponse:
        log.warning("%s", err, extra={"path": request.url.path})
        return JSONResponse({"detail": VOICE_FAILED},
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE)


def build_app(config: Settings, lifespan: Lifespan | None = None) -> FastAPI:
    application = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    # Added first so it runs inside the security headers, and its refusals carry them too.
    application.add_middleware(RequestLimits, settings=config)
    add_security_headers(application)
    _add_error_handlers(application)
    application.include_router(public)
    served = classifier_files(config)
    application.include_router(protected(config.token, served))
    flags = flags_file(config)
    application.include_router(hidden_router(config.token, flags))
    application.include_router(brief_router(config.token, flags))
    application.include_router(incident_router(config.token))
    application.include_router(model_files(served))
    application.mount("/", StaticFiles(directory=str(config.web_dir), html=True), name="web")
    return application


def create_app(services: Services) -> FastAPI:
    application = build_app(services.settings)
    application.state.services = services
    return application


def _incident_index(store: Store) -> IncidentIndex | None:
    """None when the store has no crew-flagged training event; /api/incidents then says past
    incidents are not loaded, and everything else still serves."""
    try:
        return IncidentIndex(store.training_entries())
    except NoIncidentsError as err:
        log.warning("past incidents are not loaded: %s", err, extra={"reason": str(err)})
        return None


def serving(config: Settings) -> Lifespan:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        store = Store(config.chdb_path, config.max_field_entries)
        try:
            retriever = Retriever(store.entries())
            index = _incident_index(store)
            stt, tts = voice_backends(config)
            async with LlmClient(config, load_prompts(config.data_dir)) as llm:
                application.state.services = Services(config, store, retriever, llm, stt, tts,
                                                      incidents=index)
                print(startup_banner(config, terminal=sys.stdout.isatty()), flush=True)
                yield
        finally:
            store.close()

    return lifespan


app = build_app(default_settings, serving(default_settings))
