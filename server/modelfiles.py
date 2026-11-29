"""Serve the classifier files to the phone from descriptors checked against what start-up saw.

The paths are checked once at start-up (inside the models folder, changeable only by this
account). Each request then opens the file relative to the models folder opened at start-up,
following no symbolic link on the way, and serves it only when the open file is still the one
start-up recorded; anything else gets a fixed 503 and a logged reason.
"""

import logging
import os
import re
import stat
import weakref
from collections.abc import AsyncIterator, Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from email.utils import formatdate
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.types import Receive, Scope, Send

from pipeline.paths import inside, owner_only

log = logging.getLogger(__name__)

GGUF_MEDIA_TYPE = "application/octet-stream"
NOT_SERVED = "not served"
UNAVAILABLE = "the model file is unavailable; restart the server"
CHUNK_BYTES = 1024 * 1024
NANOSECONDS_PER_SECOND = 1_000_000_000
FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
# O_NONBLOCK keeps a FIFO put at the path from blocking the open before the identity check.
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
SINGLE_RANGE = re.compile(r"bytes=(\d*)-(\d*)")


@dataclass(frozen=True)
class FileIdentity:
    device: int
    inode: int
    size: int
    mtime_ns: int

    @classmethod
    def of(cls, info: os.stat_result) -> "FileIdentity":
        return cls(info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)

    @property
    def etag(self) -> str:
        return f'"{self.size:x}-{self.mtime_ns:x}"'


@dataclass(frozen=True)
class ServedFile:
    """A served file: its path components below the models folder and what start-up saw."""

    parts: tuple[str, ...]
    identity: FileIdentity | None


class UnsatisfiableRangeError(Exception):
    pass


def byte_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Start and end (exclusive) of a single byte range, or None to send the whole file.

    A header that is not one valid byte range is ignored, as RFC 9110 allows; the downloader
    the phone uses only asks for single ranges.
    """
    match = SINGLE_RANGE.fullmatch(header.strip()) if header else None
    if match is None or not any(match.groups()):
        return None
    first, last = match.groups()
    if first and last and int(last) < int(first):
        return None
    if first:
        start, end = int(first), min(int(last) + 1, size) if last else size
    else:
        start, end = max(size - int(last), 0), size
    if start >= end:
        raise UnsatisfiableRangeError
    return start, end


def open_beneath(folder: int, parts: tuple[str, ...]) -> int:
    """A descriptor for folder/parts, refused when any part is a symbolic link."""
    current = folder
    try:
        for part in parts[:-1]:
            child = os.open(part, FOLDER_FLAGS, dir_fd=current)
            if current != folder:
                os.close(current)
            current = child
        return os.open(parts[-1], FILE_FLAGS, dir_fd=current)
    finally:
        if current != folder:
            os.close(current)


class DescriptorResponse(StreamingResponse):
    """Bytes start to end of an open file, closed when the response ends, however it ends.

    pread keeps concurrent requests from sharing a file position.
    """

    def __init__(self, descriptor: int, start: int, end: int, status_code: int,
                 headers: Mapping[str, str]) -> None:
        self.descriptor = descriptor
        super().__init__(self._chunks(start, end), status_code, headers, GGUF_MEDIA_TYPE)

    async def _chunks(self, start: int, end: int) -> AsyncIterator[bytes]:
        position = start
        while position < end:
            chunk = await run_in_threadpool(os.pread, self.descriptor,
                                            min(CHUNK_BYTES, end - position), position)
            if not chunk:
                raise RuntimeError(f"the model file ended at byte {position} of {end}")
            position += len(chunk)
            yield chunk

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            os.close(self.descriptor)


class ModelFiles:
    def __init__(self, folder: Path, files: Mapping[str, Path]) -> None:
        resolved = {name: self._checked(path, folder) for name, path in files.items()}
        self._folder: int | None = None
        if folder.is_dir():
            self._folder = os.open(folder.resolve(strict=True), FOLDER_FLAGS)
            weakref.finalize(self, os.close, self._folder)
        allowed = folder.resolve()
        self._files = {name: self._recorded(path.relative_to(allowed).parts)
                       for name, path in resolved.items()}

    @staticmethod
    def _checked(path: Path, folder: Path) -> Path:
        """The resolved path, refused when it leads outside folder or when another account
        could replace it or, while it is missing, create it."""
        resolved = inside(path, folder)
        owner_only(next(part for part in (resolved, *resolved.parents) if part.exists()))
        return resolved

    def _recorded(self, parts: tuple[str, ...]) -> ServedFile:
        if self._folder is None:
            return ServedFile(parts, None)
        try:
            descriptor = open_beneath(self._folder, parts)
        except FileNotFoundError:
            return ServedFile(parts, None)
        except OSError as err:
            raise OSError(err.errno, f"{Path(*parts)} in the models folder could not be opened "
                                     f"at start-up: {err.strerror}") from err
        try:
            info = os.fstat(descriptor)
        finally:
            os.close(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{Path(*parts)} in the models folder is not a regular file")
        return ServedFile(parts, FileIdentity.of(info))

    def _refuse(self, served: ServedFile, reason: str) -> HTTPException:
        log.warning("model file %s refused: %s", Path(*served.parts), reason,
                    extra={"model_file": str(Path(*served.parts)), "reason": reason})
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE)

    def _open(self, name: str) -> tuple[int, FileIdentity]:
        served = self._files.get(name)
        if served is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_SERVED)
        if self._folder is None or served.identity is None:
            raise self._refuse(served, "it was missing at start-up")
        try:
            descriptor = open_beneath(self._folder, served.parts)
        except OSError as err:
            raise self._refuse(served, f"it could not be opened: {err.strerror}") from err
        with ExitStack() as cleanup:
            cleanup.callback(os.close, descriptor)
            identity = FileIdentity.of(os.fstat(descriptor))
            if identity != served.identity:
                raise self._refuse(served, f"it changed since start-up ({served.identity} "
                                           f"became {identity})")
            os.set_blocking(descriptor, True)
            cleanup.pop_all()
        return descriptor, identity

    def identity(self, name: str) -> FileIdentity:
        """What start-up recorded for the file, once it is checked to be still the same file."""
        descriptor, identity = self._open(name)
        os.close(descriptor)
        return identity

    def response(self, name: str, request: Request) -> Response:
        descriptor, identity = self._open(name)
        with ExitStack() as cleanup:
            cleanup.callback(os.close, descriptor)
            headers = {"accept-ranges": "bytes", "etag": identity.etag,
                       "last-modified": formatdate(identity.mtime_ns / NANOSECONDS_PER_SECOND,
                                                   usegmt=True)}
            try:
                span = self._span(request.headers, identity)
            except UnsatisfiableRangeError:
                return Response(status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
                                headers={**headers, "content-range": f"bytes */{identity.size}"})
            start, end = span or (0, identity.size)
            if span is not None:
                headers["content-range"] = f"bytes {start}-{end - 1}/{identity.size}"
            headers["content-length"] = str(end - start)
            code = status.HTTP_206_PARTIAL_CONTENT if span else status.HTTP_200_OK
            if request.method == "HEAD":
                return Response(status_code=code, headers=headers, media_type=GGUF_MEDIA_TYPE)
            reply = DescriptorResponse(descriptor, start, end, code, headers)
            cleanup.pop_all()
            return reply

    @staticmethod
    def _span(headers: Headers, identity: FileIdentity) -> tuple[int, int] | None:
        if_range = headers.get("if-range")
        if if_range is not None and if_range != identity.etag:
            return None
        return byte_range(headers.get("range"), identity.size)


def model_router(prefix: str, served: ModelFiles) -> APIRouter:
    """Exactly the files served knows, under prefix; nothing else in their folder."""
    # Public on the LAN like the app shell: wllama sizes the download with a HEAD request that
    # carries no headers, so it cannot send the pairing token.
    router = APIRouter(prefix=prefix)

    @router.api_route("/{name}", methods=["GET", "HEAD"])
    def model_file(name: str, request: Request) -> Response:
        return served.response(name, request)

    return router
