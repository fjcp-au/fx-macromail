"""
`doctor`: the user's config, the post office's settings, its mailboxes and aliases, stray folders, presence files, messages, part files and the identity file in use, reported rather than acted on.
Each check carries on past the problems it finds, so one run shows everything it can; nothing is created or changed.
"""

import os

from collections.abc import Iterator
from dataclasses     import dataclass
from enum            import StrEnum
from pathlib         import Path
from typing          import Self

from .address    import PART, RESERVED
from .config     import ConfigError, user_config_path
from .envelope   import Envelope, EnvelopeError
from .files      import is_message
from .identity   import Identity
from .mailbox    import MAIL_FOLDERS, REGISTRATION, Mailbox, MailboxError
from .postoffice import PostOffice, PostOfficeError
from .presence   import Presence
from .userconfig import log_settings


PART_SUFFIX = ".part"


class Level(StrEnum):
    OK      = "ok"
    WARNING = "warning"
    ERROR   = "error"


LABEL_WIDTH = max(len(level) for level in Level) + 2


@dataclass(frozen=True)
class Finding:
    level:   Level
    message: str

    @classmethod
    def ok(cls, message: str) -> Self:
        return cls(Level.OK, message)

    @classmethod
    def warning(cls, message: str) -> Self:
        return cls(Level.WARNING, message)

    @classmethod
    def error(cls, message: str) -> Self:
        return cls(Level.ERROR, message)

    def to_line(self) -> str:
        return f"{self.level + ':':<{LABEL_WIDTH}}{self.message}"


@dataclass(frozen=True)
class Doctor:
    office:   PostOffice
    identity: Path | None

    def examine(self) -> Iterator[Finding]:
        yield _user_config()

        if not self.office.mailboxes.is_dir():
            yield Finding.error(f"{self.office.root} is not a post office: run `macromail init` to make one")
            return

        yield from self._settings()
        yield from _parts(self.office.root)

        mailboxes = self.office.all_mailboxes()

        for mailbox in mailboxes:
            yield from self._mailbox(mailbox)

        yield from self._strays({mailbox.folder for mailbox in mailboxes})
        yield from self._identity()

    def _settings(self) -> Iterator[Finding]:
        try:
            self.office.settings()

        except (PostOfficeError, ConfigError) as error:
            yield Finding.error(str(error))
            return

        yield Finding.ok(f"{self.office.config_path}: every setting is there")

    def _mailbox(self, mailbox: Mailbox) -> Iterator[Finding]:
        try:
            registration = mailbox.registration()

        except (ConfigError, MailboxError) as error:
            yield Finding.error(str(error))
            return

        yield from _parts(mailbox.folder)

        if registration.alias_of is not None:
            yield from self._alias(mailbox, registration.alias_of)
            return

        problems = [*_folders(mailbox), *_presence(mailbox), *_messages(mailbox), *(part for name in MAIL_FOLDERS for part in _parts(mailbox.folder / name))]
        yield from problems

        if not problems:
            yield Finding.ok(f"{mailbox.address}: registered, with its folders and mail in order")

    def _alias(self, mailbox: Mailbox, alias_of: str) -> Iterator[Finding]:
        owner = Mailbox(mailbox.mailboxes, alias_of)

        try:
            if owner.registration().alias_of is not None:
                yield Finding.error(f"{mailbox.address} is an alias of {alias_of}, which is an alias too, so mail for it can't be delivered")
                return

        except (ConfigError, MailboxError) as error:
            yield Finding.error(f"{mailbox.address} is an alias of {alias_of}, which can't be used: {error}")
            return

        yield Finding.ok(f"{mailbox.address}: an alias of {alias_of}")

    def _strays(self, registered: set[Path]) -> Iterator[Finding]:
        """
        Every folder under `mailboxes/` is a mailbox, on the way to one, or a mailbox's mail folder; anything else is a stray, which no command uses.
        """

        on_the_way = {parent for folder in registered for parent in folder.parents}

        for top, folders, _ in os.walk(self.office.mailboxes):
            here    = Path(top)
            descend = []

            for name in sorted(folders):
                path = here / name

                if path.is_symlink():
                    yield Finding.warning(f"{path} is a symbolic link, which no mailbox may be")

                elif name in RESERVED:
                    if here not in registered:
                        yield Finding.warning(f"{path} is a stray: {name!r} is reserved for a mailbox's mail, and {here} is no mailbox")

                elif path in registered or path in on_the_way:
                    descend.append(name)

                elif not PART.fullmatch(name):
                    yield Finding.warning(f"{path} is a stray: {name!r} can't be part of an address")

                elif (path / REGISTRATION).is_symlink():
                    yield Finding.warning(f"{path / REGISTRATION} is a symbolic link, which no registration may be, so {path} is no mailbox")

                else:
                    yield Finding.warning(f"{path} is a stray: no mailbox is in it")

            folders[:] = descend

    def _identity(self) -> Iterator[Finding]:
        if self.identity is None:
            yield Finding.ok("no identity file is in use")
            return

        try:
            identity = Identity.from_path(self.identity)
            self.office.mailbox(identity.address).registration()

        except (ConfigError, MailboxError) as error:
            yield Finding.error(f"the identity file {self.identity} can't be used: {error}")
            return

        if identity.post_office is not None and identity.post_office != self.office.root:
            yield Finding.warning(f"the identity file {self.identity} names the post office {identity.post_office}, not {self.office.root}")

        yield Finding.ok(f"the identity file {self.identity}: {identity.address}")


def _user_config() -> Finding:
    try:
        log_settings()

    except ConfigError as error:
        return Finding.error(str(error))

    return Finding.ok(f"{user_config_path()}: every setting is there")


def _folders(mailbox: Mailbox) -> Iterator[Finding]:
    for name in MAIL_FOLDERS:
        folder = mailbox.folder / name

        if not folder.is_dir():
            yield Finding.error(f"{folder}/ is missing, so {mailbox.address} can't get or file mail")

        elif not os.access(folder, os.R_OK | os.W_OK | os.X_OK):
            yield Finding.error(f"{folder}/ can't be listed or written, so {mailbox.address} can't get, read or file mail")


def _presence(mailbox: Mailbox) -> Iterator[Finding]:
    """
    One in another format is an error, since the mail commands refuse to start on it; one that can't be opened is left to them, so it is a warning.
    """

    try:
        mailbox.presence_path.read_bytes()

    except FileNotFoundError:
        return

    except OSError as error:
        yield Finding.warning(f"{mailbox.presence_path} can't be read ({error}): {mailbox.address}'s presence isn't known")
        return

    try:
        Presence.from_path(mailbox.presence_path)

    except ConfigError as error:
        yield Finding.error(f"{error}: the mail commands refuse to start for {mailbox.address} until it is set again")


def _messages(mailbox: Mailbox) -> Iterator[Finding]:
    for name in MAIL_FOLDERS:
        try:
            with os.scandir(mailbox.folder / name) as entries:
                paths = sorted(Path(entry.path) for entry in entries if is_message(entry))

        except OSError:
            continue

        for path in paths:
            try:
                Envelope.from_bytes(path.read_bytes())

            except FileNotFoundError:
                continue  # filed away since the folder was listed

            except (OSError, EnvelopeError) as error:
                yield Finding.error(f"{path} can't be read: {error}")


def _parts(folder: Path) -> Iterator[Finding]:
    """
    Dot-named part files are removed by the write that made them, so one still there is left from an interrupted write, or is a write in progress.
    """

    try:
        with os.scandir(folder) as entries:
            parts = sorted(entry.path for entry in entries if entry.name.startswith(".") and entry.name.endswith(PART_SUFFIX) and entry.is_file(follow_symlinks=False))

    except OSError:
        return

    for part in parts:
        yield Finding.warning(f"{part} is left from an interrupted write, or a write is in progress; if it stays, it can be removed")
