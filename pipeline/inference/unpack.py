"""Unpack a downloaded `distil slm download` archive into its models/ folder, checked first.

Run: python -m pipeline.inference.unpack <archive> <dest>
The archive's SHA-256 is printed and written next to it as <archive>.sha256.
"""

import argparse
import hashlib
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from pipeline.inference.merge_lora import MODELS_DIR
from pipeline.paths import inside, owner_only

ADAPTER_CONFIG = PurePosixPath("model-adapter") / "adapter_config.json"
DIGEST_SUFFIX = ".sha256"


def sha256(archive: Path) -> str:
    with archive.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_members(archive: tarfile.TarFile, path: Path) -> list[tarfile.TarInfo]:
    """Every member, refused unless each is a plain file or folder that stays inside dest."""
    members = archive.getmembers()
    for member in members:
        if not (member.isfile() or member.isdir()):
            raise ValueError(f"{member.name} in {path} is not a regular file or folder")
        name = PurePosixPath(member.name)
        if name.is_absolute() or ".." in name.parts:
            raise ValueError(f"{member.name} in {path} leaves the folder it is unpacked into")
    return members


def unpack(archive_path: Path, dest: Path, models_dir: Path = MODELS_DIR) -> str:
    """Extract into a fresh folder next to dest, check the layout, move it into dest and record
    the archive digest; a refused archive leaves dest as it was."""
    folder = owner_only(inside(dest, models_dir))
    archive_path = owner_only(inside(archive_path, models_dir))
    digest = sha256(archive_path)
    staging = Path(tempfile.mkdtemp(prefix=".unpack-", dir=folder.parent))
    try:
        extracted = staging / "new"
        with tarfile.open(archive_path) as archive:
            archive.extractall(extracted, members=checked_members(archive, archive_path),
                               filter="data")
        if not (extracted / ADAPTER_CONFIG).is_file():
            raise ValueError(f"{archive_path} has no {ADAPTER_CONFIG}")
        replaced = staging / "old"
        replaced.mkdir()
        for entry in extracted.iterdir():
            target = folder / entry.name
            if target.exists() or target.is_symlink():
                target.replace(replaced / entry.name)
            entry.replace(target)
    finally:
        shutil.rmtree(staging)
    archive_path.with_name(archive_path.name + DIGEST_SUFFIX).write_text(
        f"{digest}  {archive_path.name}\n")
    return digest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    print(f"{args.archive} sha256 {unpack(args.archive, args.dest)}")


if __name__ == "__main__":
    main()
