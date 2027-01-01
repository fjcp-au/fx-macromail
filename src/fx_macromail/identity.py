"""
The identity file: which address a caller is, and the post office it uses; found as git finds `.git`, by walking up from the current folder.
"""

from dataclasses import dataclass
from pathlib     import Path
from typing      import Self

from .address import Address
from .config  import IdentityFile
from .files   import link_new


IDENTITY_NAME = ".macromail"


@dataclass(frozen=True)
class Identity:
    path:        Path
    address:     Address
    post_office: Path | None = None

    @classmethod
    def from_path(cls, path: Path) -> Self:
        file = IdentityFile.from_path(path)
        return cls(path, file.address, file.post_office)

    @classmethod
    def locate(cls, option: Path | None, start: Path) -> Self | None:
        """
        The identity `--identity` names, else the first found walking up from `start`, else none.
        """

        path = option or find(start)
        return None if path is None else cls.from_path(path)

    def write_new(self) -> None:
        """
        Writes the identity file whole, or raises FileExistsError rather than replace one.
        """

        link_new(IdentityFile(self.address, self.post_office).to_text().encode(), self.path)


def find(start: Path) -> Path | None:
    return next((candidate for folder in (start, *start.parents) if (candidate := folder / IDENTITY_NAME).is_file() and not candidate.is_symlink()), None)
