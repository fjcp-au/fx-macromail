"""
Finds the microspaces with mail under a directory: the directory itself if it is one, otherwise every nearest subdirectory that is.
"""

import os

from collections     import defaultdict
from collections.abc import Iterator
from dataclasses     import dataclass, field
from pathlib         import Path
from typing          import Self

from .config   import Address, ConfigError
from .microbox import Microbox
from .settings import Settings


type AddressBook = dict[Address, list[Path]]


def discover(root: Path, settings: Settings) -> list[Path]:
    """
    The microspaces with mail, in name order; the walk never goes inside one, skips excluded names and never follows symlinks.
    """

    return Walk.from_root(root, settings).found


def takes_part(path: Path) -> bool:
    return Microbox(path).takes_part()


@dataclass
class Walk:
    """
    What `discover` finds, and the directories it was not allowed to look in, whose microboxes, if any, it missed.
    """

    found:      list[Path] = field(default_factory=list)
    unreadable: list[Path] = field(default_factory=list)

    @classmethod
    def from_root(cls, root: Path, settings: Settings) -> Self:
        walk = cls()
        walk.found = [root] if takes_part(root) else list(walk._walk(root, settings))
        return walk

    def _walk(self, directory: Path, settings: Settings) -> Iterator[Path]:
        for path in self._subdirectories(directory, settings):
            if takes_part(path):
                yield path

            else:
                yield from self._walk(path, settings)

    def _subdirectories(self, directory: Path, settings: Settings) -> list[Path]:
        """
        A directory that has gone is skipped quietly; one the walk may not look in (as in a sandbox) is noted.
        """

        try:
            with os.scandir(directory) as entries:
                names = sorted(entry.name for entry in entries if entry.is_dir(follow_symlinks=False) and not settings.excludes(entry.name))

        except PermissionError:
            self.unreadable.append(directory)
            return []

        except OSError:
            return []

        return [directory / name for name in names]


def address_book(roots: list[Path]) -> AddressBook:
    """
    Each valid address, with the directories claiming it; a microbox with a broken config claims none.
    """

    book: AddressBook = defaultdict(list)

    for root in roots:
        try:
            book[Microbox(root).config.address].append(root)

        except ConfigError:
            pass

    return book


def unreadable_warning(path: Path) -> str:
    return f"not allowed to look in {path}, so any microspaces under it are left out (a sandbox may be denying it)"
