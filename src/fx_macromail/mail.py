"""
The mail commands' side of a microbox, the API a microagent uses: send to the outbox, check and read the inbox, archive what it has dealt with.
With a conversation, `check` lists only that conversation's mail.
"""

import fcntl
import logging
import os
import pwd
import tomllib

from collections     import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib     import contextmanager
from dataclasses     import dataclass, field, replace
from datetime        import UTC, datetime, timedelta
from itertools       import count
from pathlib         import Path
from typing          import Self

from .config   import ADDRESS_RULE, CONVERSATION_PATTERN, Address, ConfigError, ConversationID, is_valid_address
from .envelope import Envelope, EnvelopeError, moment_of
from .files    import MESSAGE_SUFFIX, is_message, link_new, replace_whole
from .microbox import Microbox, missing_mail
from .protocol import Count, MessageID
from .routing  import Conversations, ConvoError, key_of, split_target


MAX_THREAD_LENGTH: Count = 10

URGENT_PER_RECIPIENT = timedelta(minutes=10)
URGENT_LIMIT: Count  = 3


def red_alert_path() -> Path:
    """
    The one fixed place of the Red Alert record, from the password database and never the environment, which an agent can set.
    """

    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local" / "state" / "fx-agents" / "red-alert.toml"


def red_alert_on(path: Path) -> bool:
    """
    On when the record parses and has a non-empty `topic`; missing, unreadable or garbled means off.
    """

    try:
        topic = tomllib.loads(path.read_text(encoding="utf-8")).get("topic")
    except (OSError, ValueError):
        return False

    return isinstance(topic, str) and bool(topic.strip())


class MailError(Exception): ...  # pragma: no branch


@dataclass(frozen=True)
class Reply:
    in_reply_to:     MessageID
    thread_length:   Count
    to_conversation: ConversationID | None = None


@dataclass(frozen=True)
class Inbox:
    """
    What `check` lists, and how many messages it leaves out for each other conversation, so it never hides mail without saying so.
    `no_reply` is the mail listed apart because it needs no reply: copies, and messages a harness wrote (`auto`).
    """

    listed:    list[MessageID]
    elsewhere: dict[ConversationID, Count] = field(default_factory=dict)
    recipient: ConversationID | None       = None
    no_reply:  list[MessageID]             = field(default_factory=list)

    def note(self) -> str | None:
        if not (total := sum(self.elsewhere.values())):
            return None

        one    = total == 1
        owners = ", ".join(f"{n} for {owner}" + (" (this microbox's recipient)" if owner == self.recipient else "") for owner, n in self.elsewhere.items())
        theirs = "it is another agent's" if one else "they are other agents'"
        return f"{total} more message{'' if one else 's'} in the inbox {'is' if one else 'are'} for another conversation, so not listed: {owners}; {theirs} to handle, not yours (`fx-macromail check --all` lists {'it' if one else 'them'})"

    def none_line(self, address: Address) -> str:
        """
        The one line `check` prints when it lists nothing, so silence never has to be read as "did not run".
        """

        if not (total := sum(self.elsewhere.values())):
            return f"No mail for {address}: the inbox is empty." if not self.no_reply else f"No mail for {address} that needs a reply: only mail that needs no reply."

        return f"No mail for {address} in this conversation ({total} message{'' if total == 1 else 's'} for other conversations, theirs to handle; --all lists {'it' if total == 1 else 'them'})."


@dataclass(frozen=True)
class Mail:
    """
    The conversation, if any, is the one the commands run for: each message sent records its key (stamp) as `from-conversation`,
    and `check` lists only the messages that are for it.
    """

    microbox:     Microbox
    conversation: ConversationID | None = None
    coordinator:  Address          | None = None
    locate:       Callable[[Address], Path | None] | None = None  # the root of another microspace by its address, for `to-agent`

    @classmethod
    def from_root(cls, root: Path, conversation: ConversationID | None = None, coordinator: Address | None = None,
                  locate: Callable[[Address], Path | None] | None = None) -> Self:
        """
        Creates any missing mail folders, as the mover does: git doesn't keep empty ones, so a fresh clone has none.
        """

        microbox = existing_microbox(root)
        microbox.ensure_folders()
        return cls(microbox, conversation, coordinator, locate)

    @property
    def address(self) -> Address:
        try:
            return self.microbox.config.address

        except ConfigError as error:
            raise MailError(str(error)) from error

    def send(self, to: Address, body: str, now: datetime | None = None, cc: Sequence[Address] = (), to_conversation: ConversationID | None = None, urgent: bool = False,
             auto: str | None = None, low: bool = False) -> MessageID:
        """
        Sends to `to`, with a copy to each `cc` address and to the coordinator (see `copy_list`).
        With a `to_conversation` (its stamp, resolved by the caller) the message is for that conversation, and may be to this microbox's own address: conversations mail each other.
        An `urgent` one is marked so, unless the sender is over its limit (see `_urgent_allowed`), when it goes as normal mail; `is_urgent` says which.
        An `auto` kind says a harness wrote the message, not an agent; it, and its copies, are never urgent.
        A `low` one is for the reader when it is quiet (`low: true`); it is refused with `urgent`, and every copy is low whatever the original's kind.
        """

        return self._post_message(self.address, to, body, None, now, cc, to_conversation, urgent and not auto, auto, low)

    def reply(self, id: MessageID, body: str, now: datetime | None = None, written: datetime | None = None, force: bool = False, cc: Sequence[Address] = (), address: Address | None = None,
              urgent: bool = False, low: bool = False) -> MessageID:
        """
        Replies to a message from the inbox or the archive: to its sender (for a copy, the sender of the original, which is the copy's sender too),
        or to its recipient if this microbox sent it (a follow-up); `address` overrides that.
        A message from one conversation of this microbox to another is answered to the conversation it came from, so it is no follow-up.
        Copies go as for `send`.
        The reply is one further along the thread, which stops at MAX_THREAD_LENGTH messages,
        and goes to the conversation the original came from (or, for a follow-up, the one it went to), when that is known.
        A body `written` (its file's mtime) before the original was created is likely an old reply left over, and is refused unless forced.
        """

        sender   = self.address
        original = self._original(id)

        if written is not None and not force and (created := moment_of(original.created)) is not None and written < created:
            raise MailError(f"the reply was last written at {written:%Y-%m-%d %H:%M:%S%z}, before {id} was created at {created:%Y-%m-%d %H:%M:%S%z}, so it may be an old reply: write a fresh one, or give --force if it is the right one")

        followup = original.sender == sender and original.recipient != sender
        to       = address or (original.recipient if followup else original.sender)
        reply    = Reply(id, original.thread_length + 1, _valid_conversation(original.to_conversation if followup else original.from_conversation))

        if reply.thread_length > MAX_THREAD_LENGTH:
            raise MailError(f"the thread of {id} has reached {MAX_THREAD_LENGTH} messages: ask the human before going on, and don't carry it on as a new thread unless they agree")

        return self._post_message(sender, to, body, reply, now, cc, urgent=urgent, low=low)

    def _agent(self, code: Address, stamp: ConversationID | None) -> str | None:
        """
        `CODE/NAME` of the conversation with the stamp in the microspace with the address, or, with no stamp, of the one that microspace's recipient names;
        None when this can't be told (another microspace that can't be located, no live conversation, or one the listing doesn't settle).
        """

        root = self.microbox.root if code == self.address else self.locate(code) if self.locate else None

        if root is None:
            return None

        try:
            convos = Conversations.of_microspace(root)
            target = stamp if convos.is_live(stamp) else existing_microbox(root).recipient

            match convos.named(target):
                case [convo]: return f"{code}/{convo.short}"
                case _:       return None

        except (ConfigError, ConvoError, MailError):
            return None

    def _post_message(self, sender: Address, to: Address, body: str, reply: Reply | None, now: datetime | None, cc: Sequence[Address] = (),
                      to_conversation: ConversationID | None = None, urgent: bool = False, auto: str | None = None, low: bool = False) -> MessageID:
        """
        Posts the message to the outbox under a fresh id, bumped with a sequence suffix when the second's id is taken;
        then one copy of it for each address in its `cc`, whose id is the same but for the address.
        """

        # A reply takes its recipient from the original's envelope, which may hold anything, and the id is built from it.
        if not is_valid_address(to):
            raise MailError(f"cannot send to {to!r}: an address is {ADDRESS_RULE}")

        if to == sender and not (to_conversation or reply and reply.to_conversation):
            raise MailError(f"{to!r} is this microbox's own address: the mover would hold the message, unless it is to a conversation of it ({to}/<conversation>)")

        if urgent and low:
            raise MailError("a message can't be both urgent and low")

        if not body.strip():
            raise MailError("the message is empty")

        copied = copy_list(sender, to, cc, self.coordinator)

        copies = [self._copy_target(address) for address in copied]

        if invalid := [address for address, (code, _, _) in zip(copied, copies, strict=True) if not is_valid_address(code)]:
            raise MailError(f"cannot copy to {invalid[0]!r}: an address is {ADDRESS_RULE}")

        moment = (now or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
        urgent = urgent and self._urgent_allowed(to, key_of(to_conversation or (reply.to_conversation if reply else None)), moment)
        target = to_conversation or (reply.to_conversation if reply else None)
        agents = {"from": self._agent(sender, self.conversation) if self.conversation else None, "to": self._agent(to, target)}
        data   = message_text(sender, to, moment, body, reply, self.conversation, copied, to_conversation=to_conversation, urgent=urgent, low=low, auto=auto, agents=agents).encode("utf-8")
        name   = self._post_new(f"{moment:%Y%m%d%H%M%S}-{sender}-{to}", data)

        for code, stamp, agent in copies:
            copy = message_text(sender, code, moment, body, replace(reply, to_conversation=None) if reply else None, self.conversation, copied, to, to_conversation=stamp, auto=auto,
                                agents={"from": agents["from"], "to": agent}).encode("utf-8")
            self._post_new(f"{moment:%Y%m%d%H%M%S}-{sender}-{code}", copy)

        return name

    def _copy_target(self, address: str) -> tuple[Address, ConversationID | None, str | None]:
        """
        A `cc` is a code, or `CODE/NAME`: a copy for that one conversation of the microspace, its stamp and its `CODE/NAME` as `to-agent`.
        """

        try:
            code, name = split_target(address)

        except ConvoError as error:
            raise MailError(f"cannot copy to {address!r}: {error}") from error

        if name is None:
            return code, None, None

        root = self.microbox.root if code == self.address else self.locate(code) if self.locate else None

        if root is None:
            raise MailError(f"cannot copy to {address}: the microspace with the address {code!r} can't be found, so its conversations can't be listed")

        try:
            code, stamp = self.target_of(root, code, name)

        except ConvoError as error:
            raise MailError(f"cannot copy to {address}: {error}") from error

        return code, stamp, self._agent(code, stamp)

    def target_of(self, root: Path, code: Address, name: str) -> tuple[Address, ConversationID]:
        """
        The address code and stamp of the live conversation `name` means in the microspace at `root`, by its `[mail.aliases]` when no live conversation has the name; a ConvoError if none does.
        An alias whose value is `CODE/NAME` forwards to that conversation of the microspace CODE, where the name is looked up once, with no aliases; any other value is a name in this microspace.
        Each send that took an alias is logged: the word `alias`, the name typed, the agent it resolved to and the sender.
        """

        try:
            settings = (self.microbox if root == self.microbox.root else existing_microbox(root)).mail_settings

        except ConfigError as error:
            raise ConvoError(f"cannot read the aliases: {error}") from error

        convos = Conversations.of_microspace(root, settings.aliases).listed

        if (forward := convos.forwarded(name)) is not None:
            return self._forwarded(code, name, forward)

        convo, via = convos.resolve_aliased(name)

        if via is not None:
            self._log_alias(code, name, via, code, convo.short)

        return code, convo.stamp

    def _forwarded(self, code: Address, name: str, forward: str) -> tuple[Address, ConversationID]:
        """
        The conversation an alias of another microspace's `CODE/NAME` means: its address code and stamp, the name looked up there once, as an alias of no one.
        """

        try:
            there, other = split_target(forward)
            root         = self.microbox.root if there == self.address else self.locate(there) if self.locate else None

            if root is None:
                raise ConvoError(f"the microspace with the address {there!r} can't be found")

            convo = Conversations.of_microspace(root).listed.resolve(str(other))

        except ConvoError as error:
            raise ConvoError(f"no live conversation {name!r} (an alias of {forward!r}: {error})") from error

        self._log_alias(code, name, forward, there, convo.short)
        return there, convo.stamp

    def _log_alias(self, code: Address, name: str, via: str, there: Address, short: str) -> None:
        sender = f"{self.address}/{self.conversation}" if self.conversation else self.address
        logging.getLogger(__name__).info("alias %s/%s -> %s resolved to %s/%s, sent by %s", code, name, via, there, short, sender)

    def keep(self, id: MessageID) -> None:
        """
        Marks an inbox message kept (`kept: true` in its front matter): the reader means to come back to it, so the harness need not nudge it again soon. Marking it twice changes nothing.
        """

        path = self.microbox.inbox / id

        with self._inbox_lock():
            try:
                text = path.read_text(encoding="utf-8")

            except FileNotFoundError:
                raise MailError(f"there is no {id} in the inbox") from None

            try:
                envelope = Envelope.from_text(text)

            except EnvelopeError as error:
                raise MailError(f"cannot keep {id}: {error}") from error

            if envelope.kept:
                return

            lines  = text.splitlines(keepends=True)
            closing = next(index for index, line in enumerate(lines[1:], start=1) if line.rstrip() == "---")
            marked = "".join([*lines[:closing], "kept: true\n", *lines[closing:]])
            replace_whole(marked.encode("utf-8"), path)

        logging.getLogger(__name__).info("kept %s", id)

    @contextmanager
    def _inbox_lock(self) -> Iterator[None]:
        """
        An exclusive `flock` on the inbox folder itself, so `keep` reads and writes a message, and `archive` moves one, one at a time: a keep can never recreate a message that an archive has just moved.
        """

        fd = os.open(self.microbox.inbox, os.O_RDONLY)

        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield

        finally:
            os.close(fd)

    def kept_among(self, ids: Sequence[MessageID]) -> list[MessageID]:
        """
        The inbox messages among `ids` that are marked kept.
        """

        return [id for id in ids if self._envelope(id).kept]

    def _post_new(self, stem: str, data: bytes) -> MessageID:
        return next(name for name in _names(stem) if self._post(data, name))

    def check(self, everything: bool = False) -> list[MessageID]:
        return self.inbox(everything).listed

    def inbox(self, everything: bool = False) -> Inbox:
        """
        The inbox's messages, oldest first: all of them, or with a conversation (unless `everything`), only those whose `Conversations.owner()` is it or no one,
        with a count of the rest for each conversation they are for; conversations are compared, and counted, by key (stamp), so a rename changes nothing.
        A copy has no `to-conversation`, so like a message to the plain address it belongs to the microbox's recipient, and to every conversation only when there is none.
        """

        direct, copies = self._split()

        if everything or self.conversation is None:
            return Inbox(direct, no_reply=copies)

        me        = key_of(self.conversation)
        recipient = self._recipient()
        owners    = self._owners(Conversations.of_microspace(self.microbox.root), [*direct, *copies], recipient)
        elsewhere = Counter(owner for owner in owners.values() if owner is not None and not _is_for(owner, me))
        mine      = [id for id, owner in owners.items() if _is_for(owner, me)]
        return Inbox([id for id in mine if id not in copies], dict(sorted(elsewhere.items())), key_of(recipient), [id for id in mine if id in copies])

    def receiver(self) -> ConversationID | None:
        """
        The key of the conversation new mail without a `to-conversation` goes to, if any.
        """

        return key_of(self._recipient())

    def unread(self, conversations: Conversations | None = None) -> dict[ConversationID, int]:
        """
        For each live conversation (by key; as MICA lists them, unless given), how many messages `inbox()` lists it, copies included: what `check` says to each, so the numbers can't disagree.
        """

        direct, copies = self._split()
        conversations  = conversations or Conversations.of_microspace(self.microbox.root)
        owners         = self._owners(conversations, [*direct, *copies], self._recipient())
        keys           = [key_of(convo.stamp) for convo in conversations.listed.items]
        return {key: sum(_is_for(owner, key) for owner in owners.values()) for key in keys}

    def _split(self) -> tuple[list[MessageID], list[MessageID]]:
        """
        The inbox's direct messages and its mail that needs no reply (copies and messages a harness wrote), each oldest first; a microbox with no inbox folder yet has none.
        """

        if not self.microbox.inbox.is_dir():
            return [], []

        with os.scandir(self.microbox.inbox) as entries:
            ids = sorted(entry.name for entry in entries if is_message(entry))

        copies = [id for id in ids if self._envelope(id).copy_of or self._envelope(id).auto]
        return [id for id in ids if id not in copies], copies

    def _owners(self, conversations: Conversations, ids: list[MessageID], recipient: ConversationID | None) -> dict[MessageID, ConversationID | None]:
        return {id: conversations.owner(self._envelope(id).to_conversation, recipient) for id in ids}

    def shares_inbox(self) -> bool:
        """
        Whether the inbox is likely to hold other conversations' mail: more than one conversation is live, or MICA can't say.
        """

        try:
            return len(Conversations.of_microspace(self.microbox.root).listed.items) > 1

        except ConvoError:
            return True

    def other_owner(self, id: MessageID) -> str | None:
        """
        The short name of the live conversation a message in the inbox is for, when that is not this mail's own conversation (with none, any owner is another);
        None if it is no one's, this conversation's, or not in the inbox. A ConvoError if MICA can't list the conversations.
        """

        if not (self.microbox.inbox / id).is_file():
            return None

        conversations = Conversations.of_microspace(self.microbox.root)
        owner         = conversations.owner(self._envelope(id).to_conversation, self._recipient())

        if owner is None or owner == key_of(self.conversation):
            return None

        return next((convo.short for convo in conversations.listed.items if key_of(convo.stamp) == owner), owner)

    def _recipient(self) -> ConversationID | None:
        """
        A config that can't be read nominates no one, so its mail is everyone's rather than no one's.
        """

        try:
            return self.microbox.recipient

        except ConfigError:
            return None

    def _envelope(self, id: MessageID) -> Envelope | _NoEnvelope:
        """
        A message that can't be read has no conversation and is no copy: it is listed like any other.
        """

        try:
            return Envelope.from_bytes((self.microbox.inbox / id).read_bytes())

        except (OSError, EnvelopeError):
            return _NoEnvelope()

    def copied_to(self, id: MessageID) -> tuple[Address, ...]:
        """
        Who a message just posted was copied to, from its envelope in the outbox (or, delivered already, the archive).
        """

        for folder in (self.microbox.outbox, self.microbox.archive):
            try:
                return Envelope.from_bytes((folder / id).read_bytes()).cc

            except (OSError, EnvelopeError):
                continue

        return ()

    def urgent_among(self, ids: Sequence[MessageID]) -> list[MessageID]:
        """
        The inbox messages among `ids` that are marked urgent.
        """

        return [id for id in ids if self._envelope(id).urgent]

    def low_among(self, ids: Sequence[MessageID]) -> list[MessageID]:
        """
        The inbox messages among `ids` that are low (marked so, or a copy).
        """

        return [id for id in ids if self._envelope(id).low]

    def auto_among(self, ids: Sequence[MessageID]) -> dict[MessageID, str]:
        """
        The inbox messages among `ids` that a harness wrote, each with its kind (`beacon`).
        """

        return {id: auto for id in ids if (auto := self._envelope(id).auto)}

    def auto_of(self, id: MessageID) -> str | None:
        """
        The kind of harness message a message in the inbox or the archive is; None if an agent wrote it.
        """

        try:
            return Envelope.from_text(self.read(id)).auto

        except (EnvelopeError, MailError):
            return None

    def is_urgent(self, id: MessageID) -> bool:
        """
        Whether a message in the inbox, the outbox or the archive is marked urgent (never a copy).
        """

        for folder in (self.microbox.inbox, self.microbox.outbox, self.microbox.archive):
            try:
                return Envelope.from_bytes((folder / id).read_bytes()).urgent

            except (OSError, EnvelopeError):
                continue

        return False

    def _urgent_allowed(self, to: Address, target: ConversationID | None, now: datetime) -> bool:
        """
        At most URGENT_LIMIT urgent messages per sending conversation per recipient in URGENT_PER_RECIPIENT,
        counted from this microbox's outbox and archive; over that, a message goes as normal mail, so nothing is lost.
        A recipient is an address and, when the message is for one, the conversation (`target`, its key) of it, so a microbox's conversations do not share one limit.
        There is no limit while a Red Alert is on (see `red_alert_on`).
        """

        if red_alert_on(red_alert_path()):
            return True

        sent = self._urgent_sent(now - URGENT_PER_RECIPIENT)
        recent = sum(1 for envelope in sent if envelope.recipient == to and key_of(envelope.to_conversation) == target
                                                and (moment_of(envelope.created) or now) >= now - URGENT_PER_RECIPIENT)
        return recent < URGENT_LIMIT

    def _urgent_sent(self, since: datetime) -> list[Envelope]:
        """
        The urgent messages the conversation sent since `since`: ids start with their time (UTC), so only the recent ones are read.
        """

        floor = f"{since.astimezone(UTC):%Y%m%d%H%M%S}"
        me    = key_of(self.conversation)
        names: dict[str, Path] = {}

        for folder in (self.microbox.outbox, self.microbox.archive):
            try:
                with os.scandir(folder) as entries:
                    names |= {entry.name: folder for entry in entries if is_message(entry) and entry.name >= floor}

            except OSError:
                continue

        envelopes = []

        for name, folder in names.items():
            try:
                envelope = Envelope.from_bytes((folder / name).read_bytes())

            except (OSError, EnvelopeError):
                continue

            if envelope.urgent and envelope.sender == self.address and key_of(envelope.from_conversation) == me and (moment_of(envelope.created) or since) >= since:
                envelopes.append(envelope)

        return envelopes

    def copy_of(self, id: MessageID) -> Address | None:
        """
        The recipient a message in the inbox or the archive is a copy of; None if it is no copy.
        """

        try:
            return Envelope.from_text(self.read(id)).copy_of

        except EnvelopeError:
            return None

    def read(self, id: MessageID) -> str:
        """
        The message as it stands, front matter and all, from the inbox or else the archive.
        """

        for folder in (self.microbox.inbox, self.microbox.archive):
            try:
                return (folder / id).read_text(encoding="utf-8")

            except FileNotFoundError:
                continue

            except UnicodeDecodeError as error:
                raise MailError(f"{folder / id} is not UTF-8: {error}") from error

        raise MailError(f"there is no {id} in the inbox or the archive")

    def archive(self, id: MessageID) -> Path:
        source = self.microbox.inbox   / id
        target = self.microbox.archive / id

        with self._inbox_lock():
            if not source.is_file():
                already = " (it is already archived)" if target.is_file() else ""
                raise MailError(f"there is no {id} in the inbox{already}")

            marked = self._envelope(id).kept

            try:
                os.link(source, target)

            except FileExistsError:
                target = self._archive_clash(source, target)

            source.unlink()

        logging.getLogger(__name__).info("archived %s as %s%s", id, target.name, " (kept)" if marked else "")
        return target

    def _archive_clash(self, source: Path, target: Path) -> Path:
        """
        The archive already has a file of this id: an identical copy is an archive that was interrupted before the inbox copy went, and one that differs only by the `kept: true` line is a keep that raced an archive.
        Either way the inbox copy is dropped; a true difference is linked under the first free `.clash-N` name, and no archive file is ever replaced or removed.
        """
        data = source.read_bytes()

        if _same_message(data, target.read_bytes()):
            return target

        stem = target.name.removesuffix(MESSAGE_SUFFIX)

        for number in count(1):
            candidate = target.with_name(f"{stem}.clash-{number}{MESSAGE_SUFFIX}")

            try:
                os.link(source, candidate)

            except FileExistsError:
                if _same_message(data, candidate.read_bytes()):
                    return candidate

            else:
                logging.getLogger(__name__).info("archive of %s clashed with a different file: kept as %s", target.name, candidate.name)
                return candidate

        raise AssertionError("unreachable")  # pragma: no cover

    def _original(self, id: MessageID) -> Envelope:
        try:
            return Envelope.from_text(self.read(id))

        except EnvelopeError as error:
            raise MailError(f"cannot reply to {id}: {error}") from error

    def _post(self, data: bytes, name: MessageID) -> bool:
        # A sent message moves to the archive on delivery, so its id stays taken there too.
        if (self.microbox.archive / name).exists():
            return False

        try:
            link_new(data, self.microbox.outbox / name)

        except FileExistsError:
            return False

        return True


def _same_message(one: bytes, other: bytes) -> bool:
    """
    Whether two copies are the same message, ignoring a `kept: true` line.
    """
    return _without_kept(one) == _without_kept(other)


def _without_kept(data: bytes) -> list[bytes]:
    return [line for line in data.splitlines(keepends=True) if line.strip() != b"kept: true"]


def existing_microbox(root: Path) -> Microbox:
    microbox = Microbox(root)

    if not microbox.exists():
        raise MailError(missing_mail(microbox))

    return microbox


def message_id(text: str) -> MessageID:
    """
    A message id as given on the command line: a plain file name, with or without its `.md`.
    """

    name = text if text.endswith(MESSAGE_SUFFIX) else f"{text}{MESSAGE_SUFFIX}"

    if "/" in name or name.startswith(".") or name == MESSAGE_SUFFIX:
        raise MailError(f"not a message id: {text!r}")

    return name


def copy_list(sender: Address, to: Address, cc: Sequence[Address], coordinator: Address | None) -> tuple[Address, ...]:
    """
    The addresses a message is copied to: those asked for, then the coordinator unless it sends or receives the message; each once, never the sender or the recipient.
    """

    wanted = [*cc, coordinator] if coordinator else [*cc]
    return tuple(dict.fromkeys(address for address in wanted if address not in (sender, to)))


def message_text(sender: Address, to: Address, moment: datetime, body: str, reply: Reply | None = None, conversation: ConversationID | None = None,
                 cc: Sequence[Address] = (), copy_of: Address | None = None, to_conversation: ConversationID | None = None, urgent: bool = False, auto: str | None = None, agents: Mapping[str, str | None] | None = None,
                 low: bool = False) -> str:
    fields: dict[str, str] = {"from": sender, "to": to, "created": moment.isoformat(sep=" ")}
    agents = agents or {}

    if urgent and not copy_of and not auto:
        fields |= {"urgent": "true"}

    if (low or copy_of) and not fields.get("urgent"):
        fields |= {"low": "true"}

    if auto:
        fields |= {"auto": auto}

    if cc:
        fields |= {"cc": ", ".join(cc)}

    if copy_of:
        fields |= {"copy-of": copy_of}

    if conversation:
        fields |= {"from-conversation": key_of(conversation)}

    if agent := agents.get("from"):
        fields |= {"from-agent": agent}

    if reply:
        fields |= {"in-reply-to": reply.in_reply_to, "thread-length": str(reply.thread_length)}

    if target := to_conversation or (reply.to_conversation if reply else None):
        fields |= {"to-conversation": key_of(target)}

    if agent := agents.get("to"):
        fields |= {"to-agent": agent}

    width  = max(len(key) for key in fields) + 1
    lines  = "".join(f"{key + ':':<{width}} {value}\n" for key, value in fields.items())
    ending = "" if body.endswith("\n") else "\n"
    return f"---\n{lines}---\n\n{body}{ending}"


@dataclass(frozen=True)
class _NoEnvelope:
    to_conversation: None = None
    copy_of:         None = None
    urgent:          bool = False
    low:             bool = False
    auto:            None = None
    kept:            bool = False


def _is_for(owner: ConversationID | None, key: ConversationID | None) -> bool:
    """
    A message is for the conversation that owns it, and for every one when no one does.
    """

    return owner in (None, key)


def _valid_conversation(id: ConversationID | None) -> ConversationID | None:
    """
    The original's envelope may hold anything: a conversation id that isn't one is dropped, so the reply isn't routed to it.
    """

    return id if id is not None and CONVERSATION_PATTERN.fullmatch(id) else None


def _names(stem: str) -> Iterator[MessageID]:
    yield f"{stem}{MESSAGE_SUFFIX}"
    yield from (f"{stem}-{sequence}{MESSAGE_SUFFIX}" for sequence in count(2))
