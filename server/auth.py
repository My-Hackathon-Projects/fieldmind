"""The pairing token check that every API route except health runs before anything else."""

import secrets
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request, status

SCHEME = "bearer"


def require_token(token: str) -> Callable[[Request], Awaitable[None]]:
    expected = token.encode()

    async def check(request: Request) -> None:
        scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != SCHEME or not secrets.compare_digest(supplied.encode(), expected):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing or wrong pairing token",
                                headers={"WWW-Authenticate": "Bearer"})

    return check
