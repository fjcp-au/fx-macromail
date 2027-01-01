"""
The mail commands' work: sending and replying, with copies and threads; and checking, reading, keeping and archiving your inbox.
"""

import fcntl
import logging
import os
import re
import secrets

from collections.abc import Iterator
from contextlib      import contextmanager
from dataclasses     import dataclass, field
from datetime        import UTC, datetime
from pathlib         import Path
from typing          import Self

from .address  import Address, AddressError, validate
from .config   import Settings
from .envelope import FENCE, Envelope, EnvelopeError, Priority, split
from .files    import MESSAGE_SUFFIX, is_message, link_new, replace_whole
from .mailbox  import Mailbox, MailboxError
from .presence import Presence


type MessageID = str

ID_TIME     = "%Y%m%dT%H%M%SZ"
ID_PATTERN  = re.compile(r"[0-9A-Za-z][0-9A-Za-z._-]*")
HEADER_KEY  = re.compile(r"[a-z0-9][a-z0-9-]*")
OWN_KEYS    = frozenset({"from", "to", "created", "priority", "no-reply-needed", "cc", "copy-of", "in-reply-to", "thread-length", "kept"})
KEPT_LINE   = "kept: true"
ID_ATTEMPTS = 20

logger = logging.getLogger(__name__)


class MailError(Exception): ...  # pragma: no branch


@dataclass(frozen=True)
class Options:
    """
    What `send` and `reply` share: copies, priority, whether a reply is needed, a harness's own headers, and the content.
    """

    content:         str
    cc:              tuple[str, ...]             = ()
    priority:        Priority                    = Priority.NORMAL
    no_reply_needed: bool                        = False
    headers:         tuple[tuple[str, str], ...] = ()


@dataclass
class Sent:
    id:        MessageID
    recipient: Address
    copies:    list[Address] = field(default_factory=list)
    failed:    list[str]     = field(default_factory=list)
    notes:     list[str]     = field(default_factory=list)


@dataclass(frozen=True)
class Listed:
    id:       MessageID
    envelope: Envelope | None

    @property
    def needs_no_reply(self) -> bool:
        return self.envelope is not None and self.envelope.no_reply_needed

    @property
    def priority(self) -> Priority:
        return Priority.NORMAL if self.envelope is None else self.envelope.priority

    @property
    def marks(self) -> str:
        """
        The divider's marks: the priority when not normal, then `[no reply needed]` and `[kept]` as they apply.
        """

        kept  = self.envelope is not None and self.envelope.kept
        marks = [f"[{self.priority}]" if self.priority != Priority.NORMAL else "", "[no reply needed]" if self.needs_no_reply else "", "[kept]" if kept else ""]
        return " ".join(mark for mark in marks if mark)


@dataclass(frozen=True)
class Mail:
    mailbox:  Mailbox
    settings: Settings

    @classmethod
    def from_mailbox(cls, mailbox: Mailbox, settings: Settings) -> Self:
        """
        Your mail, once your address is registered and is not an alias.
        """

        if mailbox.registration().alias_of is not None:
            raise MailError(f"{mailbox.address} is an alias, so it has no mail of its own")

        return cls(mailbox, settings)

    def send(self, to: str, options: Options, *, in_reply_to: MessageID | None = None, thread_length: int = 1) -> Sent:
        """
        Checks everything, then writes the recipient's copy, each cc's, and yours in `sent/`, under one id; then notes the recipient's presence when a reply may be slow.
        """

        notes           = []
        recipient, note = self._target(to)
        notes          += [note] if note else []
        copies          = self._copies(options.cc, recipient, notes)
        _check_content(options.content)
        _check_headers(options.headers)

        targets = [recipient, *copies]
        fields  = {"priority": None if options.priority == Priority.NORMAL else str(options.priority), "no-reply-needed": "true" if options.no_reply_needed else None, "cc": ", ".join(copies) or None}
        thread  = {"in-reply-to": in_reply_to, "thread-length": str(thread_length) if in_reply_to else None}

        for _ in range(ID_ATTEMPTS):
            now   = datetime.now(UTC).replace(microsecond=0)
            id    = self._free_id(now, targets)
            text  = message_text({"from": self.mailbox.address, "to": recipient, "created": now.isoformat(), **fields, **thread, **dict(options.headers)}, options.content)

            try:
                link_new(text.encode(), _path(self._mailbox(recipient).inbox, id))
                break

            except FileExistsError:
                continue

            except OSError as error:
                raise MailError(f"can't deliver to {recipient}, so nothing was sent: {error}") from error

        else:
            raise MailError(f"no free message id after {ID_ATTEMPTS} tries")

        sent = Sent(id, recipient, notes=notes)
        logger.info("sent %s from %s to %s, priority %s", id, self.mailbox.address, recipient, options.priority)

        for copy in copies:
            copy_fields = {**fields, "no-reply-needed": "true", "copy-of": recipient}
            copy_text   = message_text({"from": self.mailbox.address, "to": copy, "created": now.isoformat(), **copy_fields, **thread, **dict(options.headers)}, options.content)
            self._deliver(copy_text, self._mailbox(copy).inbox, id, f"the copy to {copy}", sent, copy)

        self._deliver(text, self.mailbox.sent, id, "your copy in sent/", sent, None)

        if (presence := Presence.of(self._mailbox(recipient))) and (note := presence.note(recipient, datetime.now(UTC))):
            sent.notes.append(note)

        return sent

    def reply(self, id: MessageID, to: str | None, options: Options, *, input: Path | None = None, force: bool = False) -> Sent:
        """
        Replies to a message in your inbox, archive or `sent/`: to its sender, or its recipient when you sent it, or `to`.
        """

        original = self.envelope(id)
        length   = original.thread_length + 1

        if length > self.settings.thread_limit:
            raise MailError(f"the thread would reach {length} messages, past the limit of {self.settings.thread_limit}: ask a person to settle it")

        if input is not None and not force and (created := _moment(original.created)) is not None and input.stat().st_mtime < created.timestamp():
            raise MailError(f"{input} was last written before {id} was sent, so it is probably an old reply: --force sends it anyway")

        recipient = to or (original.recipient if original.sender == self.mailbox.address else original.sender)
        return self.send(recipient, options, in_reply_to=_bare(id), thread_length=length)

    def check(self) -> list[Listed]:
        """
        Your inbox, oldest first, with the messages that need no reply last.
        """

        listed = [Listed(entry.name.removesuffix(MESSAGE_SUFFIX), _envelope_or_none(Path(entry.path))) for entry in _entries(self.mailbox.inbox)]
        return sorted(listed, key=lambda item: (item.needs_no_reply, item.id))

    def find(self, id: MessageID) -> Path:
        name = f"{_bare(id)}{MESSAGE_SUFFIX}"

        for folder in (self.mailbox.inbox, self.mailbox.archive, self.mailbox.sent):
            if (path := folder / name).is_file() and not path.is_symlink():
                return path

        raise MailError(f"no message {_bare(id)} in your inbox, archive or sent/")

    def envelope(self, id: MessageID) -> Envelope:
        try:
            return Envelope.from_bytes(self.find(id).read_bytes())

        except EnvelopeError as error:
            raise MailError(f"{_bare(id)} can't be read: {error}") from error

    def read(self, id: MessageID) -> str:
        return self.find(id).read_bytes().decode("utf-8", errors="replace")

    def keep(self, ids: list[MessageID]) -> None:
        with _locked(self.mailbox.inbox):
            paths = [self._in_inbox(id) for id in ids]
            texts = [path.read_text(encoding="utf-8") for path in paths]
            kept  = [_is_kept(path.stem, text) for path, text in zip(paths, texts, strict=True)]

            for path, text, is_kept in zip(paths, texts, kept, strict=True):
                if not is_kept:
                    replace_whole(_with_kept(text).encode(), path)

                logger.info("kept %s in %s", path.stem, self.mailbox.address)

    def archive(self, ids: list[MessageID]) -> list[str]:
        """
        Moves each message to the archive, never over another file; returns a note for each filed under a clash name.
        """

        notes = []

        with _locked(self.mailbox.inbox):
            paths = [self._in_inbox(id) for id in ids]
            self.mailbox.archive.mkdir(exist_ok=True)

            for path in paths:
                if (filed := _file_away(path, self.mailbox.archive)) != self.mailbox.archive / path.name:
                    notes.append(f"{path.stem} was already in the archive, different, so it is filed as {filed.name}")
                    logger.warning("archived %s in %s as %s, a clash", path.stem, self.mailbox.address, filed.name)

                path.unlink()
                logger.info("archived %s in %s", path.stem, self.mailbox.address)

        return notes

    def _in_inbox(self, id: MessageID) -> Path:
        if not (path := _path(self.mailbox.inbox, _bare(id))).is_file() or path.is_symlink():
            raise MailError(f"no message {_bare(id)} in your inbox")

        return path

    def _mailbox(self, address: Address) -> Mailbox:
        return Mailbox(self.mailbox.mailboxes, address)

    def _target(self, name: str) -> tuple[Address, str | None]:
        """
        The address mail for `name` goes to, an alias resolved once, with a note when it was; refused when it isn't a valid address, isn't registered, or is you.
        """

        try:
            registration = self._mailbox(validate(name)).registration()

        except (AddressError, MailboxError) as error:
            raise MailError(str(error)) from error

        address = registration.alias_of or registration.address
        note    = f"note: {name} is an alias of {address}, so it goes there" if registration.alias_of else None

        if registration.alias_of is not None and (not self._mailbox(address).is_registered() or self._mailbox(address).registration().alias_of is not None):
            raise MailError(f"{name} is an alias of {address}, which has no mailbox of its own")

        if address == self.mailbox.address:
            raise MailError(f"{name} is your own address")

        return address, note

    def _copies(self, names: tuple[str, ...], recipient: Address, notes: list[str]) -> list[Address]:
        copies: list[Address] = []

        for name in names:
            address, note = self._target(name)
            notes        += [note] if note else []

            if address != recipient and address not in copies:
                copies.append(address)

        return copies

    def _free_id(self, now: datetime, targets: list[Address]) -> MessageID:
        folders = [folder for target in targets for folder in (self._mailbox(target).inbox, self._mailbox(target).archive)] + [self.mailbox.sent]

        while True:
            id = f"{now.strftime(ID_TIME)}-{secrets.token_hex(2)}"

            if not any(_path(folder, id).exists() for folder in folders):
                return id

    def _deliver(self, text: str, folder: Path, id: MessageID, what: str, sent: Sent, copy: Address | None) -> None:
        try:
            folder.mkdir(exist_ok=True)
            link_new(text.encode(), _path(folder, id))

        except OSError as error:
            sent.failed.append(f"{what}: {error}")
            logger.warning("%s of %s was not made: %s", what, id, error)
            return

        if copy is not None:
            sent.copies.append(copy)


def message_text(fields: dict[str, str | None], content: str) -> str:
    """
    The envelope, its keys in the order given and aligned at the longest, each only when it has a value; then the content, ending in a newline.
    """

    present = {key: value for key, value in fields.items() if value is not None}
    width   = max(len(key) for key in present) + 1
    lines   = "".join(f"{key + ':':<{width}} {value}\n" for key, value in present.items())
    return f"{FENCE}\n{lines}{FENCE}\n\n{content.rstrip(chr(10))}\n"


def parse_header(text: str) -> tuple[str, str]:
    key, equals, value = text.partition("=")

    if not equals:
        raise MailError(f"--header {text!r} is not KEY=VALUE")

    return key, value


def _check_content(content: str) -> None:
    if not content.strip():
        raise MailError("the message is empty")


def _check_headers(headers: tuple[tuple[str, str], ...]) -> None:
    for key, value in headers:
        if not HEADER_KEY.fullmatch(key):
            raise MailError(f"--header {key!r}: a key is lowercase letters, digits and '-', starting with a letter or digit")

        if key in OWN_KEYS:
            raise MailError(f"--header {key!r}: macromail sets that key itself")

        if "\n" in value or "\r" in value:
            raise MailError(f"--header {key!r}: the value must be one line")

        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            raise MailError(f"--header {key!r}: a value in matching quotes would lose them when read back")

    if len(keys := [key for key, _ in headers]) != len(set(keys)):
        raise MailError("--header: a key is given twice")


def _bare(id: MessageID) -> MessageID:
    bare = id.removesuffix(MESSAGE_SUFFIX)

    if not ID_PATTERN.fullmatch(bare):
        raise MailError(f"{id!r} is not a message id")

    return bare


def _path(folder: Path, id: MessageID) -> Path:
    return folder / f"{id}{MESSAGE_SUFFIX}"


def _entries(folder: Path) -> list[os.DirEntry[str]]:
    with os.scandir(folder) as entries:
        return [entry for entry in entries if is_message(entry)]


def _envelope_or_none(path: Path) -> Envelope | None:
    try:
        return Envelope.from_bytes(path.read_bytes())

    except (OSError, EnvelopeError):
        return None


def _moment(created: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(created)

    except ValueError:
        return None

    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


@contextmanager
def _locked(folder: Path) -> Iterator[None]:
    """
    Holds an exclusive lock on the folder, so a `keep` and an `archive` at once never recreate a message the other moved.
    """

    descriptor = os.open(folder, os.O_RDONLY)

    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield

    finally:
        os.close(descriptor)


def _is_kept(id: MessageID, text: str) -> bool:
    try:
        return Envelope.from_text(text).kept

    except EnvelopeError as error:
        raise MailError(f"{id} can't be kept: {error}") from error


def _with_kept(text: str) -> str:
    envelope, body = split(text)
    return "".join([*envelope[:-1], f"{KEPT_LINE}\n", envelope[-1], *body])


def _without_kept(text: str) -> str:
    try:
        envelope, body = split(text)

    except EnvelopeError:
        return text

    return "".join([line for line in envelope if line.replace(" ", "").strip() != KEPT_LINE.replace(" ", "")] + body)


def _file_away(path: Path, archive: Path) -> Path:
    """
    Links the message into the archive under its own name, or finds it already there (the same, or differing only by `kept`), or links it under the first free clash name.
    """

    target = archive / path.name

    try:
        os.link(path, target)
        return target

    except FileExistsError:
        pass

    if _without_kept(target.read_text(encoding="utf-8", errors="replace")) == _without_kept(path.read_text(encoding="utf-8", errors="replace")):
        return target

    for number in range(1, 10_000):  # pragma: no branch
        clash = archive / f"{path.stem}.clash-{number}{MESSAGE_SUFFIX}"

        try:
            os.link(path, clash)
            return clash

        except FileExistsError:
            continue

    raise MailError(f"no free clash name for {path.stem} in the archive")  # pragma: no cover
