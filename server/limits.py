"""Limits every /api/ request passes before the app reads its body: the client's request rate,
the pairing token, the number of slow requests in flight, and the size of the body."""

import math

from fastapi import status
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.middleware.body_limit import RequestBodyLimitMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from server.auth import CHALLENGE, UNAUTHORIZED_DETAIL, token_matches
from server.ratelimit import RequestRate, SlowRequests
from server.settings import Settings
from server.upload import upload_body_limit

API_PREFIX = "/api/"
PUBLIC = frozenset({("GET", "/api/health")})
UPLOAD_PATH = "/api/stt"
# Each holds a large model for seconds: the answer model, Whisper or Phonon.
SLOW_PATHS = frozenset({"/api/ask", "/api/tts", UPLOAD_PATH})
# A slow request takes one to seven seconds, so a slot is usually free again within a second.
BUSY_RETRY_AFTER_S = 1
NO_CLIENT = ""


def _refusal(status_code: int, detail: str, headers: dict[str, str]) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status_code, headers=headers)


def _too_many(detail: str, wait_s: float) -> JSONResponse:
    return _refusal(status.HTTP_429_TOO_MANY_REQUESTS, detail,
                    {"Retry-After": str(math.ceil(wait_s))})


class RequestLimits:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.token = settings.token.encode()
        self.rate = RequestRate(settings.rate_limit_requests, settings.rate_limit_window_s)
        self.slow = SlowRequests(settings.max_slow_requests)
        self.json_capped = RequestBodyLimitMiddleware(app, settings.max_json_bytes)
        self.upload_capped = RequestBodyLimitMiddleware(
            app, upload_body_limit(settings.max_audio_bytes))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path: str = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith(API_PREFIX):
            await self.app(scope, receive, send)
            return
        client = scope["client"][0] if scope.get("client") else NO_CLIENT
        wait_s = self.rate.wait_s(client)
        if wait_s:
            await _too_many("too many requests from this address", wait_s)(scope, receive, send)
            return
        authorization = Headers(scope=scope).get("authorization", "")
        if (scope["method"], path) not in PUBLIC and not token_matches(authorization, self.token):
            await _refusal(status.HTTP_401_UNAUTHORIZED, UNAUTHORIZED_DETAIL,
                           CHALLENGE)(scope, receive, send)
            return
        capped = self.upload_capped if path == UPLOAD_PATH else self.json_capped
        if path not in SLOW_PATHS:
            await capped(scope, receive, send)
            return
        if not self.slow.enter(client):
            await _too_many("too many slow requests from this address at once",
                            BUSY_RETRY_AFTER_S)(scope, receive, send)
            return
        try:
            await capped(scope, receive, send)
        finally:
            self.slow.leave(client)
