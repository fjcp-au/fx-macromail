"""
`doctor`: every check a start would make and a few more, reported rather than acted on; nothing is created or changed.
Each check carries on past the problems it finds, so one run shows everything it can.
"""

import os
import time

from collections.abc import Generator, Iterator
from dataclasses     import dataclass
from enum            import StrEnum
from pathlib         import Path
from typing          import Self

from .config    import Address, ConfigError, NoAddressError
from .discovery import AddressBook, Walk, address_book, unreadable_warning
from .envelope  import Envelope, EnvelopeError
from .files     import MESSAGE_SUFFIX
from .microbox  import Microbox, MicroboxLock, gitignore_text, ignores_local_config, missing_mail
from .settings  import Settings, SettingsSource
from .templates import patterns


class Level(StrEnum):
    OK      = "ok"
    WARNING = "warning"
    ERROR   = "error"
    HINT    = "hint"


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

    @classmethod
    def hint(cls, message: str) -> Self:
        return cls(Level.HINT, message)

    def to_line(self) -> str:
        return f"{self.level + ':':<{LABEL_WIDTH}}{self.message}"


def examine_settings(source: SettingsSource) -> Iterator[Finding]:
    """
    `doctor` alone: the settings only, with a hint about checking microboxes too.
    """

    yield from check_settings(source)
    yield Finding.hint("run `fx-macromail doctor --microbox DIR` to check the mail of the microspace in DIR too, or `--root DIR` for every one in or under it")


def examine_microbox(source: SettingsSource, root: Path) -> Iterator[Finding]:
    """
    `doctor --microbox`: the settings, then the mail of the one microspace in the directory.
    """

    yield from check_settings(source)
    yield from check_microbox(root)


def examine_tree(source: SettingsSource, root: Path) -> Iterator[Finding]:
    """
    `doctor --root`: the walk's settings, then every microbox `run --root` would find, with the addresses checked across them.
    """

    yield from check_settings(source)

    if not root.is_dir():
        yield Finding.error(f"{root} is not a directory")
        return

    try:
        settings = source.load()

    except ConfigError:
        settings = Settings.shipped()
        yield Finding.warning(f"walking {root} with the shipped exclude patterns instead: {', '.join(settings.exclude)}")

    walk = Walk.from_root(root, settings)

    for path in walk.unreadable:
        yield Finding.warning(unreadable_warning(path))

    if not (roots := walk.found):
        yield Finding.warning(f"no microspaces with mail in or under {root}: run `fx-macromail init --microbox DIR` to set one up")
        return

    yield Finding.ok(f"{root}: found {len(roots)} microspace{'' if len(roots) == 1 else 's'} with mail")
    book = address_book(roots)

    for found in roots:
        yield from check_microbox(found, book)


def check_settings(source: SettingsSource) -> Iterator[Finding]:
    try:
        settings = source.load()

    except ConfigError as error:
        yield Finding.error(str(error))
        return

    yield Finding.ok(f"settings: {settings.describe()}")


def check_microbox(root: Path, book: AddressBook | None = None) -> Iterator[Finding]:
    """
    One microbox; with an address book (from a walk), also its address's uniqueness and its outbox's recipients.
    """

    microbox = Microbox(root)

    if not root.is_dir():
        yield Finding.error(f"{root} is not a directory")
        return

    if not microbox.directory.exists():
        yield Finding.error(missing_mail(microbox))
        return

    if not microbox.exists():
        yield Finding.error(f"{microbox.directory} is not a directory")
        return

    yield from _check_writable(microbox.directory)
    address = yield from _check_config(microbox, book)
    yield from _check_folders(microbox)
    yield from _check_gitignore(microbox)
    yield from _check_parts(microbox)
    yield from _check_outbox(microbox, address, book)
    yield from _check_waiting(microbox)
    yield from _check_lock(microbox)


def _check_writable(directory: Path) -> Iterator[Finding]:
    if not os.access(directory, os.W_OK | os.X_OK):
        yield Finding.error(f"{directory} is not writable: the mover cannot use it")


def _check_config(microbox: Microbox, book: AddressBook | None) -> Generator[Finding, None, Address | None]:
    """
    Yields the config's findings, and returns its address if it has a valid one.
    """

    path = microbox.config_path

    try:
        settings = microbox.mail_settings
        address  = microbox.config_from(settings).address

    except NoAddressError as error:
        yield Finding.error(f"{path} is missing, so the microspace has no address: run `fx-macromail init --microbox {microbox.root}` to add one" if not path.exists() else str(error))
        return None

    except ConfigError as error:
        yield Finding.error(str(error))
        return None

    yield Finding.ok(f"{settings.source}: address {address}")
    yield from _check_local_config(microbox)

    if book is not None and (others := [str(other) for other in book[address] if other != microbox.root]):
        yield Finding.error(f"the address {address} is also claimed by {', '.join(others)}: none of them can send or receive")

    return address


def _check_local_config(microbox: Microbox) -> Iterator[Finding]:
    try:
        recipient = microbox.recipient

    except ConfigError as error:
        yield Finding.warning(f"{error}: the microspace has no recipient until it is fixed, e.g. with `fx-macromail recipient --set ID`")
        return

    if recipient:
        yield Finding.ok(f"{microbox.local_config_path}: recipient {recipient}")


def _check_folders(microbox: Microbox) -> Iterator[Finding]:
    for folder in microbox.folders:
        if not folder.exists():
            yield Finding.warning(f"{folder}/ is missing: the mover or a mail command will create it")

        elif not folder.is_dir():
            yield Finding.error(f"{folder} is not a directory: the mover cannot use the mail")

        else:
            yield from _check_writable(folder)


def _check_gitignore(microbox: Microbox) -> Iterator[Finding]:
    path   = microbox.gitignore_path
    wanted = patterns(gitignore_text())

    match _text_or_error(path):
        case FileNotFoundError():
            yield Finding.warning(f"{path} is missing: it should ignore {_listing(wanted)}, so the mover's lock and part files are never committed")

        case OSError() | UnicodeDecodeError() as error:
            yield Finding.warning(f"cannot read {path}: {error}")

        case str() as text if missing := [pattern for pattern in wanted if pattern not in text.splitlines()]:
            yield Finding.warning(f"{path} should also ignore {_listing(missing)}, so the mover's lock and part files are never committed")

    space = microbox.space_gitignore_path

    match _text_or_error(space):
        case str() as text if ignores_local_config(text):
            pass

        case OSError() | UnicodeDecodeError() as error if not isinstance(error, FileNotFoundError):
            yield Finding.warning(f"cannot read {space}: {error}")

        case _:
            yield Finding.warning(f"{space} should ignore /{microbox.local_config_path.name}, so the recipient, local to this checkout, is never committed")


def _text_or_error(path: Path) -> str | OSError | UnicodeDecodeError:
    try:
        return path.read_text(encoding="utf-8")

    except (OSError, UnicodeDecodeError) as error:
        return error


def _check_parts(microbox: Microbox) -> Iterator[Finding]:
    for part in microbox.stale_parts(time.time()):
        yield Finding.warning(f"{part} is left from an interrupted write: the mover removes it when it starts")


def _check_outbox(microbox: Microbox, address: Address | None, book: AddressBook | None) -> Iterator[Finding]:
    try:
        entries = sorted(microbox.outbox.iterdir())

    except OSError:
        return

    for entry in entries:
        if not entry.name.startswith("."):
            yield from _check_outgoing(entry, address, book)


def _check_outgoing(path: Path, address: Address | None, book: AddressBook | None) -> Iterator[Finding]:
    if not path.name.endswith(MESSAGE_SUFFIX) or path.is_symlink() or not path.is_file():
        yield Finding.warning(f"{path} is not a message (a regular .md file), so the mover ignores it")
        return

    try:
        envelope = Envelope.from_bytes(path.read_bytes())

    except OSError as error:
        yield Finding.warning(f"cannot read {path}: {error}")
        return

    except EnvelopeError as error:
        yield Finding.warning(f"{path} will be held: bad envelope: {error}")
        return

    if address is None:
        return

    if envelope.sender != address:
        yield Finding.warning(f"{path} will be held: from is {envelope.sender!r}, but this outbox belongs to {address!r}")

    elif envelope.recipient == address and not envelope.to_conversation:
        yield Finding.warning(f"{path} will be held: it is addressed to its own sender")

    elif book is not None and not book.get(envelope.recipient):
        yield Finding.warning(f"{path} will be held: no microspace found has the address {envelope.recipient!r}")


def _check_waiting(microbox: Microbox) -> Iterator[Finding]:
    for path in microbox.waiting(time.time()):
        yield Finding.warning(f"{path} has waited in the outbox for over a minute, so it is not being delivered: it is held (a finding above says why), or no mover is running")


def _check_lock(microbox: Microbox) -> Iterator[Finding]:
    # Only an existing lock file is tried, so that doctor never creates one.
    if not microbox.lock_path.exists():
        yield Finding.ok(f"{microbox.directory}: no mover has run here yet")
        return

    try:
        lock = MicroboxLock.acquire(microbox.lock_path)

    except OSError as error:
        yield Finding.warning(f"cannot check {microbox.lock_path}: {error}")
        return

    if lock is None:
        yield Finding.ok(f"{microbox.directory}: a mover is running here")

    else:
        lock.release()
        yield Finding.ok(f"{microbox.directory}: no mover is running here")


def _listing(items: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(items[:-1]), items[-1]]))
