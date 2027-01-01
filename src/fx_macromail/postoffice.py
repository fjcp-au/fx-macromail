"""
The post office: which one a command uses, making or upgrading one with `init`, its settings, and its mailboxes.
"""

import logging
import os

from dataclasses import dataclass
from enum        import StrEnum
from pathlib     import Path
from typing      import Self

from .address   import validate
from .config    import CONFIG, POSTOFFICE_FORMAT, Settings
from .identity  import Identity
from .install   import install
from .log       import PROGRAM
from .mailbox   import Mailbox, mailboxes_in
from .templates import shipped


MAILBOXES = "mailboxes"

logger = logging.getLogger(__name__)


class PostOfficeError(Exception): ...  # pragma: no branch


class Source(StrEnum):
    OPTION   = "--post-office"
    IDENTITY = "the identity file"
    DEFAULT  = "the default"


@dataclass(frozen=True)
class PostOffice:
    root:   Path
    source: Source

    @classmethod
    def locate(cls, option: Path | None, identity: Identity | None) -> Self:
        """
        `--post-office`, else the identity file's `post-office`, else the default under the XDG data folder.
        """

        if option is not None:
            return cls(option.absolute(), Source.OPTION)

        if identity is not None and identity.post_office is not None:
            return cls(identity.post_office, Source.IDENTITY)

        return cls(default_root(), Source.DEFAULT)

    @property
    def config_path(self) -> Path:
        return self.root / CONFIG

    @property
    def mailboxes(self) -> Path:
        return self.root / MAILBOXES

    def settings(self) -> Settings:
        """
        The settings, once the folder is a post office: every other command than `init` refuses one that isn't.
        """

        if not self.config_path.is_file() or not self.mailboxes.is_dir():
            raise PostOfficeError(f"{self.root} is not a post office: run `macromail init` to make one")

        return Settings.from_path(self.config_path)

    def mailbox(self, address: str) -> Mailbox:
        """
        The mailbox of a valid address, so a name like `../x` never reaches outside `mailboxes/`.
        """

        return Mailbox(self.mailboxes, validate(address))

    def all_mailboxes(self) -> list[Mailbox]:
        return mailboxes_in(self.mailboxes)

    def init(self) -> list[str]:
        """
        Makes the post office, or adds to an existing one's `config.toml` each setting the shipped one has and it lacks; returns what it did, a line each.
        """

        text = shipped(CONFIG)
        Settings.from_text(text, Path("shipped", CONFIG))
        self.root.mkdir(parents=True, exist_ok=True)
        installed = install(self.config_path, text, POSTOFFICE_FORMAT)
        self.mailboxes.mkdir(exist_ok=True)

        if installed.made:
            logger.info("made the post office %s", self.root)
            return [f"made the post office {self.root}"]

        return installed.added_lines() or [f"{self.root} is already a post office, with every setting"]


def default_root() -> Path:
    data = os.environ.get("XDG_DATA_HOME", "")
    base = Path(data) if Path(data).is_absolute() else Path.home() / ".local" / "share"
    return base / PROGRAM / "postoffice"
