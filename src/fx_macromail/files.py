"""
File primitives shared by the mover and the mail commands: what counts as a message, and writing a file whole, as a new file or over an old one.
"""

import os

from pathlib import Path


MESSAGE_SUFFIX = ".md"


def is_message(entry: os.DirEntry[str]) -> bool:
    return entry.name.endswith(MESSAGE_SUFFIX) and not entry.name.startswith(".") and entry.is_file(follow_symlinks=False)


def link_new(data: bytes, target: Path) -> None:
    """
    Writes to a dot-named part file first and links it into place, so the target appears whole or not at all; raises FileExistsError rather than overwrite.
    """

    part = target.with_name(f".{target.name}.{os.getpid()}.part")

    try:
        with part.open("wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())

        os.link(part, target)

    finally:
        part.unlink(missing_ok=True)


def replace_whole(data: bytes, target: Path) -> None:
    """
    Writes to a dot-named part file first and renames it over the target, so a reader sees the old file or the new one, never half of either.
    """

    part = target.with_name(f".{target.name}.{os.getpid()}.part")

    try:
        with part.open("wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())

        os.replace(part, target)

    finally:
        part.unlink(missing_ok=True)
