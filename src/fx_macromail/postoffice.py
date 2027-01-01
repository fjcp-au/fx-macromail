"""
The post office: which one a command uses, making or upgrading one with `init`, its settings, and its mailboxes.
"""

import logging
import os
import re
import tomllib

from dataclasses import dataclass
from enum        import StrEnum
from pathlib     import Path
from typing      import Self

from .address   import validate
from .config    import POSTOFFICE_FORMAT, Settings, checked, read
from .files     import link_new, replace_whole
from .identity  import Identity
from .mailbox   import Mailbox, mailboxes_in
from .templates import shipped


CONFIG    = "config.toml"
MAILBOXES = "mailboxes"
SETTING   = re.compile(r"([A-Za-z0-9_-]+)\s*=")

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

        if not self.config_path.exists():
            self.mailboxes.mkdir(parents=True, exist_ok=True)
            link_new(text.encode(), self.config_path)
            logger.info("made the post office %s", self.root)
            return [f"made the post office {self.root}"]

        self.mailboxes.mkdir(exist_ok=True)
        return self._upgrade(text)

    def _upgrade(self, shipped_text: str) -> list[str]:
        """
        Appends each missing setting with the comment lines just above it in the shipped file, which is flat: no tables, each value on one line.
        """

        table   = read(self.config_path, POSTOFFICE_FORMAT)
        missing = [setting for setting in settings_of(shipped_text) if setting.key not in table]

        if not missing:
            return [f"{self.root} is already a post office, with every setting"]

        current = self.config_path.read_text(encoding="utf-8")
        updated = current + ("" if current.endswith("\n") else "\n") + "".join(f"\n{setting.block}" for setting in missing)
        checked(tomllib.loads(updated), self.config_path, POSTOFFICE_FORMAT)
        replace_whole(updated.encode(), self.config_path)

        for setting in missing:
            logger.info("added the setting %r to %s", setting.line, self.config_path)

        return [f"added the setting: {setting.line}" for setting in missing]


@dataclass(frozen=True)
class ShippedSetting:
    key:   str
    line:  str
    block: str


def settings_of(text: str) -> list[ShippedSetting]:
    """
    Each setting line of a flat TOML file, with its block: the comment lines just above it, then the line.
    """

    found:    list[ShippedSetting] = []
    comments: list[str]            = []

    for line in text.splitlines():
        if line.startswith("#"):
            comments.append(line)
            continue

        if match := SETTING.match(line):
            found.append(ShippedSetting(match[1], line, "".join(f"{each}\n" for each in [*comments, line])))

        comments = []

    return found


def default_root() -> Path:
    data = os.environ.get("XDG_DATA_HOME", "")
    base = Path(data) if Path(data).is_absolute() else Path.home() / ".local" / "share"
    return base / "fx-macromail" / "postoffice"
