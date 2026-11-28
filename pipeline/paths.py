from pathlib import Path


def inside(path: Path, folder: Path) -> Path:
    """The resolved path, refused when it (or a symlink in it) leads outside the allowed folder."""
    resolved = path.resolve()
    allowed = folder.resolve()
    if not resolved.is_relative_to(allowed):
        raise ValueError(f"{path} is outside {folder}")
    return resolved
