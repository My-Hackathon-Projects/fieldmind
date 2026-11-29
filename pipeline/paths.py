import os
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path

ROOT_UID = 0
WRITABLE_BY_OTHERS = stat.S_IWGRP | stat.S_IWOTH
CLOSED_TO_OTHERS = stat.S_IRWXG | stat.S_IRWXO


def inside(path: Path, folder: Path) -> Path:
    """The resolved path, refused when it (or a symlink in it) leads outside the allowed folder."""
    resolved = path.resolve()
    allowed = folder.resolve()
    if not resolved.is_relative_to(allowed):
        raise ValueError(f"{path} is outside {folder}")
    return resolved


def _private_folder(info: os.stat_result) -> bool:
    return (stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and not info.st_mode & CLOSED_TO_OTHERS)


def owner_only(path: Path) -> Path:
    """The resolved path, refused when another account could replace it or a folder above it.

    Each of them must belong to this account or root and be writable by neither group nor others.
    Others may plant a name in a folder they can write, even a sticky one, so the only such
    folder that passes is a sticky one such as /tmp right above a folder of this account that
    only it can open: the sticky bit stops others from renaming that folder.
    """
    resolved = path.resolve(strict=True)
    below: os.stat_result | None = None
    for part in (resolved, *resolved.parents):
        info = part.stat()
        if info.st_uid not in (os.getuid(), ROOT_UID):
            raise PermissionError(f"{part} belongs to another account, so {path} is not trusted")
        guards_private_folder = (stat.S_ISDIR(info.st_mode) and info.st_mode & stat.S_ISVTX
                                 and below is not None and _private_folder(below))
        if info.st_mode & WRITABLE_BY_OTHERS and not guards_private_folder:
            raise PermissionError(f"{part} is writable by other accounts, so {path} is not "
                                  "trusted; run chmod go-w on it")
        below = info
    return resolved


def replace_atomically(path: Path, write: Callable[[Path], object]) -> None:
    """Have write fill a new file beside path, then rename it over path, so a reader never sees
    half a file; the new file is removed when write fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    os.close(descriptor)
    partial = Path(name)
    try:
        write(partial)
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
