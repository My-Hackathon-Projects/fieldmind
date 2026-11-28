import os
import stat
from pathlib import Path

ROOT_UID = 0
WRITABLE_BY_OTHERS = stat.S_IWGRP | stat.S_IWOTH


def inside(path: Path, folder: Path) -> Path:
    """The resolved path, refused when it (or a symlink in it) leads outside the allowed folder."""
    resolved = path.resolve()
    allowed = folder.resolve()
    if not resolved.is_relative_to(allowed):
        raise ValueError(f"{path} is outside {folder}")
    return resolved


def owner_only(path: Path) -> Path:
    """The resolved path, refused when another account could replace it or a folder above it.

    Each of them must belong to this account or root and be writable by neither group nor others.
    A folder such as /tmp passes: its sticky bit stops others from renaming what is in it.
    """
    resolved = path.resolve(strict=True)
    for part in (resolved, *resolved.parents):
        info = part.stat()
        if info.st_uid not in (os.getuid(), ROOT_UID):
            raise PermissionError(f"{part} belongs to another account, so {path} is not trusted")
        sticky_folder = stat.S_ISDIR(info.st_mode) and info.st_mode & stat.S_ISVTX
        if info.st_mode & WRITABLE_BY_OTHERS and not sticky_folder:
            raise PermissionError(f"{part} is writable by other accounts, so {path} is not "
                                  "trusted; run chmod go-w on it")
    return resolved
