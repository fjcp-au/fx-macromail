"""
A microbox: a microspace's mail, its `[mail]` settings read over the whole microspace-kind config chain (`.microspace/config.toml` and `config.local.toml` hold its own),
and `.microspace/mail/`, holding its mail folders and the mover's lock.
"""

import fcntl
import os

from collections.abc import Iterator
from contextlib      import AbstractContextManager, contextmanager, suppress
from dataclasses     import dataclass
from pathlib         import Path
from typing          import Self

from .config     import MAIL_SECTION, MICROSPACE_FORMAT, Address, ConfigError, ConversationID, LocalConfig, MailSettings, MicroboxConfig, NoAddressError, config_data, read_if_any
from .confined   import folder, sweep_parts
from .files      import is_message, replace_whole
from .macrospace import MACROSPACE_DIR, macrospace_root
from .protocol   import Seconds
from .routing    import Conversations, Convo, key_of, same
from .settings   import user_config_dir
from .templates  import shipped
from .tomltext   import with_table


MICROSPACE_DIR    = ".microspace"
MAIL_DIR          = "mail"
CONFIG_NAME       = "config.toml"
LOCAL_CONFIG_NAME = "config.local.toml"
BROAD_NAME        = "microspace.toml"
BROAD_LOCAL_NAME  = "microspace.local.toml"
PART_PATTERN      = ".*.part"
LOCAL_IGNORED     = f"/{LOCAL_CONFIG_NAME}"
LOCK_NAME         = ".lock"
FOLDER_NAMES      = ("inbox", "outbox", "archive")

STALE_PART_SECONDS: Seconds = 60
OUTBOX_WAIT_SECONDS: Seconds = 60


class MicroboxError(Exception): ...  # pragma: no branch


@dataclass(frozen=True)
class Microbox:
    root: Path

    @property
    def space(self) -> Path:
        return self.root / MICROSPACE_DIR

    @property
    def directory(self) -> Path:
        return self.space / MAIL_DIR

    @property
    def config_path(self) -> Path:
        return self.space / CONFIG_NAME

    @property
    def local_config_path(self) -> Path:
        return self.space / LOCAL_CONFIG_NAME

    @property
    def chain_paths(self) -> tuple[Path, ...]:
        """
        The microspace-kind config files, broadest first: the user's `microspace.toml` and its `.local` twin, those of the macrospace above this microspace, if any, then this microspace's own.
        """

        user   = user_config_dir()
        paths  = [user / BROAD_NAME, user / BROAD_LOCAL_NAME]

        if (macrospace := macrospace_root(self.root.parent)) is not None:
            paths += [macrospace / MACROSPACE_DIR / BROAD_NAME, macrospace / MACROSPACE_DIR / BROAD_LOCAL_NAME]

        return tuple(paths) + (self.config_path, self.local_config_path)

    @property
    def space_gitignore_path(self) -> Path:
        return self.space / ".gitignore"

    @property
    def lock_path(self) -> Path:
        return self.directory / LOCK_NAME

    @property
    def gitignore_path(self) -> Path:
        return self.directory / ".gitignore"

    @property
    def inbox(self) -> Path:
        return self.directory / "inbox"

    @property
    def outbox(self) -> Path:
        return self.directory / "outbox"

    @property
    def archive(self) -> Path:
        return self.directory / "archive"

    @property
    def folders(self) -> tuple[Path, ...]:
        return self.inbox, self.outbox, self.archive

    @property
    def part_folders(self) -> tuple[Path, ...]:
        """
        Where part files are written: by delivery into the inbox, by `send` and `reply` into the outbox, and by `recipient` beside the configs.
        """

        return self.inbox, self.outbox, self.space

    def stale_parts(self, now: float) -> Iterator[Path]:
        """
        Part files older than STALE_PART_SECONDS, left by a write that was interrupted; one that vanishes meanwhile is passed over.
        """

        for directory in self.part_folders:
            yield from stale_parts_in(directory, now)

    def sweep_parts(self, now: float) -> None:
        """
        Removes the part files older than STALE_PART_SECONDS, as `stale_parts` finds them, but the mail folders are walked by handle, so a link is refused.
        """

        older_than = now - STALE_PART_SECONDS

        for name in ("inbox", "outbox"):
            with suppress(OSError), self.folder(name) as fd:
                sweep_parts(fd, PART_PATTERN, older_than)

        for part in stale_parts_in(self.space, now):
            with suppress(OSError):
                part.unlink()

    def folder(self, *names: str) -> AbstractContextManager[int]:
        """
        A handle on `.microspace/mail/` and then the names below it, for the mover; raises LinkedFolderError if any is a link.
        """

        return folder(self.space, MAIL_DIR, *names)

    def waiting(self, now: float) -> list[Path]:
        """
        The outbox's messages that have waited longer than OUTBOX_WAIT_SECONDS: the mover delivers within moments, so these are held, or no mover is running; oldest first.
        """

        try:
            with os.scandir(self.outbox) as entries:
                found = sorted((entry.stat(follow_symlinks=False).st_mtime, Path(entry.path)) for entry in entries if is_message(entry))

        except OSError:
            return []

        return [path for moment, path in found if now - moment > OUTBOX_WAIT_SECONDS]

    def exists(self) -> bool:
        return self.directory.is_dir()

    def takes_part(self) -> bool:
        """
        Whether this is a microspace with mail: one with `.microspace/mail/`, or a `[mail]` section in its config.
        """

        return self.exists() or (self.space.is_dir() and has_mail_section(self.config_path))

    def ensure_folders(self) -> None:
        """
        Creates any missing mail folders, but never `.microspace/mail/` itself: mail that has gone stays gone, and a link in its place is refused.
        """

        with self.folder() as mail:
            for name in FOLDER_NAMES:
                with suppress(FileExistsError):
                    os.mkdir(name, dir_fd=mail)

    def init(self, address: Address) -> MicroboxConfig:
        """
        Sets up the mail of a microspace that has none: the folders, then the address, added to its config (created if there is none), last.
        """

        if not self.root.is_dir():
            raise MicroboxError(f"{self.root} is not a directory")

        if not self.space.is_dir():
            raise MicroboxError(f"{self.root} is not a microspace: it has no {MICROSPACE_DIR}/")

        config = MicroboxConfig(address)
        text   = self.config_with_address(config)
        self.directory.mkdir(exist_ok=True)
        self.ensure_folders()
        self.ensure_gitignores()
        replace_whole(text.encode("utf-8"), self.config_path)
        return config

    def config_with_address(self, config: MicroboxConfig) -> str:
        """
        The microspace config's text with the address added; a MicroboxError if it already has mail settings, a ConfigError if it can't be used.
        """

        if (text := read_if_any(self.config_path)) is None:
            return new_config_text(config.to_section())

        try:
            if MAIL_SECTION in config_data(text, MICROSPACE_FORMAT):
                raise MicroboxError(f"{self.config_path} already has a [{MAIL_SECTION}] section")

            return with_table(text, MAIL_SECTION, config.to_section())

        except ConfigError as error:
            raise ConfigError(f"{self.config_path}: {error}") from error

    @property
    def mail_settings(self) -> MailSettings:
        """
        The address of the whole chain, from the narrowest file that sets it, and that file; a ConfigError, naming the file, if one can't be used.
        """

        return MailSettings.from_paths(self.chain_paths)

    @property
    def config(self) -> MicroboxConfig:
        """
        The address, from whichever file of the chain sets it; a ConfigError if none does.
        """

        return self.config_from(self.mail_settings)

    def config_from(self, settings: MailSettings) -> MicroboxConfig:
        if settings.address is None:
            raise NoAddressError(f"{self.config_path}: no address in [{MAIL_SECTION}], here or in a broader config")

        return MicroboxConfig(settings.address)

    @property
    def local_config(self) -> LocalConfig:
        """
        A ConfigError, naming the file, if the local config can't be read; no local config is no recipient.
        The recipient and whether it was nominated are this microspace's own, so no broader file sets them.
        """

        try:
            return LocalConfig.from_path(self.local_config_path)

        except ConfigError as error:
            raise ConfigError(f"{self.local_config_path}: {error}") from error

    @property
    def recipient(self) -> ConversationID | None:
        return self.local_config.recipient

    def is_in_force(self, config: LocalConfig) -> bool:
        """
        Whether the config holds a nomination that still counts: one whose conversation is archived or gone doesn't,
        but one whose stamp names more than one live conversation still does, so an ambiguity never silently drops it.
        """

        return config.nominated and bool(self.conversations.matches(config.recipient))

    @property
    def conversations(self) -> Conversations:
        return Conversations.of_microspace(self.root)

    def set_recipient(self, recipient: ConversationID | None, nominated: bool = False) -> None:
        """
        Writes the local config whole, first making sure git ignores it; no recipient removes the file.
        """

        with self._recipient_lock():
            self._write_local(LocalConfig(recipient, nominated and recipient is not None))

    def nominate(self, recipient: ConversationID) -> Convo:
        """
        Nominates the one live conversation the id names, storing its stamp, and returns it; a MicroboxError if it names none, or more than one.
        """

        match self.conversations.named(recipient):
            case [convo]:
                self.set_recipient(convo.stamp, nominated=True)
                return convo

            case []:
                raise MicroboxError(f"{recipient} names no live conversation in {self.root}")

            case several:
                raise MicroboxError(f"{recipient} names more than one conversation: {', '.join(convo.id for convo in several)}")

    def follow(self, recipient: ConversationID) -> bool:
        """
        Makes the conversation the recipient, followed rather than nominated, unless a nomination is in force; True if that changed anything.
        Stores the key (the stamp).
        """

        with self._recipient_lock():
            config = self.local_config

            if self.is_in_force(config):
                return False

            if config == (followed := LocalConfig(key_of(recipient))):
                return False

            self._write_local(followed)
            return True

    def release(self, recipient: ConversationID) -> bool:
        """
        Drops the nomination if it names the conversation (compared by key), leaving it the recipient; True if that changed anything.
        """

        with self._recipient_lock():
            config = self.local_config

            if not config.nominated or not same(config.recipient, recipient):
                return False

            self._write_local(LocalConfig(key_of(recipient)))
            return True

    @contextmanager
    def _recipient_lock(self) -> Iterator[None]:
        """
        An exclusive `flock` on `.microspace/mail/` itself, so one change to the recipient reads and writes before another starts; it needs no file of its own.
        """

        fd = os.open(self.directory, os.O_RDONLY)

        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield

        finally:
            os.close(fd)

    def _write_local(self, config: LocalConfig) -> None:
        """
        Rewrites only the `[mail]` section of the local config, which other programs share; a local config with nothing else left in it is removed.
        """

        if (text := local_config_text(read_if_any(self.local_config_path), config, self.local_config_path)) is None:
            self.local_config_path.unlink(missing_ok=True)
            return

        self.ensure_gitignores()
        replace_whole(text.encode("utf-8"), self.local_config_path)

    def ensure_gitignores(self) -> None:
        """
        Creates `.microspace/mail/.gitignore` from the shipped one if it is missing, and makes `.microspace/.gitignore` ignore the local config, so neither the mover's files nor the recipient is ever committed.
        """

        if self.directory.is_dir() and not self.gitignore_path.exists():
            self.gitignore_path.write_text(gitignore_text(), encoding="utf-8")

        if not ignores_local_config(text := read_if_any(self.space_gitignore_path) or ""):
            separator = "\n" if text and not text.endswith("\n") else ""
            self.space_gitignore_path.write_text(f"{text}{separator}{LOCAL_IGNORED}\n", encoding="utf-8")


def stale_parts_in(directory: Path, now: float) -> Iterator[Path]:
    for part in sorted(directory.glob(PART_PATTERN)):
        try:
            stale = now - part.stat().st_mtime > STALE_PART_SECONDS

        except OSError:
            continue

        if stale:
            yield part


def missing_mail(microbox: Microbox) -> str:
    """
    Why a directory has no mail, and what sets it up.
    """

    missing = f"{microbox.root} has no {MICROSPACE_DIR}/{MAIL_DIR}/"

    return f"{missing}: run `fx-macromail init --microbox DIR` to set one up"


def local_config_text(text: str | None, config: LocalConfig, path: Path) -> str | None:
    """
    The local config's new text, its `[mail]` section replaced; None if it would be no more than a header.
    """

    section = config.to_section()

    if text is None:
        return new_config_text(section) if section else None

    try:
        config_data(text, MICROSPACE_FORMAT)
        result = with_table(text, MAIL_SECTION, section)

    except ConfigError as error:
        raise ConfigError(f"{path}: {error}") from error

    return None if result == new_config_text("") else result


def new_config_text(section: str) -> str:
    return with_table(shipped("microspace", "header.toml"), MAIL_SECTION, section)


def has_mail_section(path: Path) -> bool:
    """
    Whether the config has a `[mail]` section; one that can't be read or isn't a version 2 microspace config has none.
    """

    try:
        return MAIL_SECTION in config_data(path.read_text(encoding="utf-8"), MICROSPACE_FORMAT)

    except (OSError, UnicodeDecodeError, ConfigError):
        return False


def ignores_local_config(gitignore: str) -> bool:
    return any(line.strip() in (LOCAL_IGNORED, LOCAL_CONFIG_NAME) for line in gitignore.splitlines())


def gitignore_text() -> str:
    return shipped("mail", "gitignore")


@dataclass
class MicroboxLock:
    """
    An exclusive `flock` on a microbox's `.lock`: whoever holds it moves that microbox's outbox.
    """

    fd: int | None

    @classmethod
    def acquire(cls, path: Path | str, dir_fd: int | None = None) -> Self | None:
        """
        With a `dir_fd`, `path` is a name in that folder, and a link in its place is refused.
        """

        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644, dir_fd=dir_fd)

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        except BlockingIOError:
            os.close(fd)
            return None

        return cls(fd)

    def release(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
