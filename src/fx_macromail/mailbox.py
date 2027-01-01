"""
Mailboxes: a folder per address under the post office's `mailboxes/`, registered by its `mailbox.toml`; registering one, and aliases.
"""

import logging
import os

from dataclasses import dataclass
from datetime    import datetime
from pathlib     import Path

from .address  import RESERVED, Address, AddressError, folder, from_folder, validate
from .config   import Registration
from .files    import link_new
from .identity import Identity


REGISTRATION = "mailbox.toml"
PRESENCE     = "presence.toml"
MAIL_FOLDERS = ("inbox", "sent", "archive")

logger = logging.getLogger(__name__)


class MailboxError(Exception): ...  # pragma: no branch


@dataclass(frozen=True)
class Mailbox:
    mailboxes: Path
    address:   Address

    @property
    def folder(self) -> Path:
        return folder(self.mailboxes, self.address)

    @property
    def registration_path(self) -> Path:
        return self.folder / REGISTRATION

    @property
    def presence_path(self) -> Path:
        return self.folder / PRESENCE

    @property
    def inbox(self) -> Path:
        return self.folder / "inbox"

    @property
    def sent(self) -> Path:
        return self.folder / "sent"

    @property
    def archive(self) -> Path:
        return self.folder / "archive"

    def is_registered(self) -> bool:
        return self.registration_path.is_file()

    def registration(self) -> Registration:
        if not self.is_registered():
            raise MailboxError(f"{self.address} is not a registered address")

        if (registration := Registration.from_path(self.registration_path)).address != self.address:
            raise MailboxError(f"{self.registration_path} registers {registration.address}, not {self.address}")

        return registration

    def owner(self) -> Mailbox:
        """
        The mailbox this address stands for: itself, or the one it is an alias of.
        """

        alias_of = self.registration().alias_of
        return self if alias_of is None else Mailbox(self.mailboxes, alias_of)

    def check_links(self) -> None:
        """
        Refuses a mailbox reached through a symbolic link: every folder from `mailboxes/` down, and its mail folders.
        """

        parts = self.address.split("/")
        paths = [self.mailboxes.joinpath(*parts[:end]) for end in range(1, len(parts) + 1)] + [self.folder / name for name in MAIL_FOLDERS]

        if linked := next((path for path in paths if path.is_symlink()), None):
            raise MailboxError(f"{linked} is a symbolic link, which a mailbox may not be")

    def claim(self, registration: Registration) -> None:
        """
        Makes the address registered, or raises MailboxError if someone has it: linking `mailbox.toml` in never replaces one, so of two at once, exactly one wins.
        """

        try:
            link_new(registration.to_text().encode(), self.registration_path)

        except FileExistsError:
            raise MailboxError(f"{self.address} is taken") from None


def register(mailboxes: Path, name: str, identity: Identity) -> Mailbox:
    """
    Makes the mailbox, claims its name last, then writes the identity file; if that fails, the name is released, so it is never taken with no identity to use it,
    and the empty folders this call made are removed, so none is left a stray. A lost claim removes nothing: the folders are the winner's now.
    """

    mailbox = Mailbox(mailboxes, _valid(name))

    if mailbox.is_registered():
        raise MailboxError(f"{mailbox.address} is taken")

    if identity.path.exists() or identity.path.is_symlink():
        raise MailboxError(f"{identity.path} already exists: an identity file is never replaced")

    if not os.access(identity.path.parent, os.W_OK):
        raise MailboxError(f"{identity.path.parent} can't be written, so the identity file can't go there")

    mailbox.check_links()
    made = _make_folders(mailbox)
    mailbox.claim(Registration(mailbox.address, _now()))

    try:
        identity.write_new()

    except OSError as error:
        _remove_empty(made)  # the mail folders go while the name is still held, so no new owner loses them
        mailbox.registration_path.unlink()
        _remove_empty(made)
        raise MailboxError(f"{identity.path} can't be written ({error}), so {mailbox.address} is free again") from error

    logger.info("registered %s, identity %s", mailbox.address, identity.path)
    return mailbox


def alias(mailboxes: Path, name: str, owner: Mailbox) -> Mailbox:
    """
    Registers `name` as another name for the owner's own address: a `mailbox.toml` with `alias-of`, and no mail folders.
    """

    if owner.registration().alias_of is not None:
        raise MailboxError(f"{owner.address} is an alias, so it can't have one")

    if (address := _valid(name)) == owner.address:
        raise MailboxError(f"{address} is already your address")

    mailbox = Mailbox(mailboxes, address)
    mailbox.check_links()
    mailbox.folder.mkdir(parents=True, exist_ok=True)
    mailbox.claim(Registration(address, _now(), alias_of=owner.address))

    logger.info("registered %s as an alias of %s", address, owner.address)
    return mailbox


def mailboxes_in(mailboxes: Path) -> list[Mailbox]:
    """
    Every folder under `mailboxes/` holding a `mailbox.toml` that is not a link, sorted, never following a link nor entering a mail folder.
    """

    found: list[Mailbox] = []

    for top, folders, files in os.walk(mailboxes):
        here       = Path(top)
        folders[:] = sorted(name for name in folders if name not in RESERVED and not (here / name).is_symlink())

        if REGISTRATION in files and here != mailboxes and not (here / REGISTRATION).is_symlink():
            found.append(Mailbox(mailboxes, from_folder(mailboxes, here)))

    return sorted(found, key=lambda mailbox: mailbox.address)


def _make_folders(mailbox: Mailbox) -> list[Path]:
    """
    Makes the mailbox's folders, from `mailboxes/` down, and returns those that were not there before.
    """

    parts   = mailbox.address.split("/")
    folders = [mailbox.mailboxes.joinpath(*parts[:end]) for end in range(1, len(parts) + 1)] + [mailbox.folder / name for name in MAIL_FOLDERS]
    made    = [path for path in folders if not path.exists()]

    for path in folders:
        path.mkdir(parents=True, exist_ok=True)

    return made


def _remove_empty(folders: list[Path]) -> None:
    """
    Removes each folder that is still empty, deepest first; one another register has filled meanwhile stays.
    """

    for path in reversed(folders):
        try:
            path.rmdir()

        except OSError:
            continue


def _valid(name: str) -> Address:
    try:
        return validate(name)

    except AddressError as error:
        raise MailboxError(str(error)) from None


def _now() -> datetime:
    return datetime.now().astimezone().replace(microsecond=0)
