"""Read the one recording of a speech upload without letting the request body grow unbounded."""

from pathlib import Path

from fastapi import HTTPException, Request, status
from starlette.datastructures import UploadFile
from starlette.types import Message, Receive

from server.voice.base import VoiceError, check_suffix

AUDIO_FIELD = "audio"
# Room for the boundary lines and part headers around the single file part.
MULTIPART_OVERHEAD_BYTES = 16 * 1024
MEDIA_SUFFIXES = {"audio/webm": ".webm", "audio/mp4": ".mp4", "audio/wav": ".wav",
                  "audio/x-wav": ".wav", "audio/wave": ".wav"}


def _too_large(max_bytes: int) -> HTTPException:
    return HTTPException(status.HTTP_413_CONTENT_TOO_LARGE,
                         f"the recording is larger than {max_bytes} bytes")


def _capped(receive: Receive, body_limit: int, max_bytes: int) -> Receive:
    received = 0

    async def capped() -> Message:
        nonlocal received
        message = await receive()
        if message["type"] == "http.request":
            received += len(message.get("body", b""))
            if received > body_limit:
                raise _too_large(max_bytes)
        return message

    return capped


def audio_suffix(upload: UploadFile) -> str:
    media_type = (upload.content_type or "").partition(";")[0].strip().lower()
    suffix = MEDIA_SUFFIXES.get(media_type) or Path(upload.filename or "").suffix.lower()
    try:
        check_suffix(suffix)
    except VoiceError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    return suffix


async def read_audio(request: Request, max_bytes: int) -> tuple[bytes, str]:
    """The recording and its file suffix; 413 past max_bytes, 422 when missing or unsupported."""
    body_limit = max_bytes + MULTIPART_OVERHEAD_BYTES
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > body_limit:
        raise _too_large(max_bytes)
    capped = Request(request.scope, _capped(request.receive, body_limit, max_bytes))
    async with capped.form(max_files=1) as form:
        upload = form.get(AUDIO_FIELD)
        if not isinstance(upload, UploadFile):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"multipart field {AUDIO_FIELD!r} with the recording is missing")
        suffix = audio_suffix(upload)
        audio = await upload.read(max_bytes + 1)
    if len(audio) > max_bytes:
        raise _too_large(max_bytes)
    if not audio:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "the recording is empty")
    return audio, suffix
