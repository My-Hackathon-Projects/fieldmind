"""The pairing token check: the request limits run it before any body is read, and every API
route except health runs it again as a dependency."""

import secrets
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request, status

SCHEME = "bearer"
UNAUTHORIZED_DETAIL = "missing or wrong pairing token"
CHALLENGE = {"WWW-Authenticate": "Bearer"}


def token_matches(authorization: str, expected: bytes) -> bool:
    scheme, _, supplied = authorization.partition(" ")
    return scheme.lower() == SCHEME and secrets.compare_digest(supplied.encode(), expected)


def require_token(token: str) -> Callable[[Request], Awaitable[None]]:
    expected = token.encode()

    async def check(request: Request) -> None:
        if not token_matches(request.headers.get("authorization", ""), expected):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, UNAUTHORIZED_DETAIL,
                                headers=CHALLENGE)

    return check
