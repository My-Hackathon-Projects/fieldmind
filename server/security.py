from fastapi import FastAPI, Request, Response
from starlette.middleware.base import RequestResponseEndpoint

# media-src blob: lets the page play back its own recording and the spoken answer.
# The on-device classifier compiles WebAssembly and runs it in workers made from blob: URLs.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self' blob:; "
    "media-src 'self' blob:; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
    # Cross-origin isolation enables SharedArrayBuffer, which multi-threaded WebAssembly needs.
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
}
# Without it a phone may reuse a stale cached file next to a fresh one, and the app fails to start
# when the two disagree. Unchanged files still answer with a short 304 through their ETag.
REVALIDATE = "no-cache"


def add_security_headers(app: FastAPI) -> None:
    @app.middleware("http")
    async def security_headers(request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.update(HEADERS)
        response.headers.setdefault("Cache-Control", REVALIDATE)
        return response
