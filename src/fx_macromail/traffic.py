"""
The post office's mail traffic, read from every mailbox's inbox, sent and archive: who has written to whom, which threads wait on whom, and what looks stuck.
Read only: it never moves or changes mail.
"""

import json
import math
import os
import shutil
import subprocess

from collections     import Counter, defaultdict
from collections.abc import Iterator
from dataclasses     import dataclass, field
from datetime        import UTC, datetime, timedelta
from enum            import StrEnum
from pathlib         import Path
from typing          import Any, Self

from .address    import Address, Pattern, matches
from .config     import ConfigError
from .envelope   import Count, Envelope, EnvelopeError
from .files      import MESSAGE_SUFFIX, is_message
from .mail       import MessageID
from .mailbox    import MailboxError
from .postoffice import PostOffice
from .times      import moment_of, shown


STALE_INBOX = timedelta(days=1)
NEAR_LIMIT  = 2
EARLIEST    = datetime.min.replace(tzinfo=UTC)

type Key = tuple[Address, MessageID]


class TrafficError(Exception): ...  # pragma: no branch


class Folder(StrEnum):
    INBOX   = "inbox"
    SENT    = "sent"
    ARCHIVE = "archive"


class State(StrEnum):
    """
    Where a thread's newest message is: what its recipient has, or hasn't, done with it.
    """

    INBOX    = "inbox"
    ARCHIVED = "archived"
    GONE     = "gone"
    UNKNOWN  = "unknown"


SETTLED = (State.ARCHIVED, State.GONE)


@dataclass(frozen=True)
class Copy:
    address: Address
    folder:  Folder


@dataclass
class Message:
    """
    One message, known by its sender and id together: two senders may pick the same id for different recipients.
    """

    id:       MessageID
    envelope: Envelope
    moment:   datetime | None
    copies:   list[Copy] = field(default_factory=list)

    @property
    def key(self) -> Key:
        return self.envelope.sender, self.id

    @property
    def order(self) -> tuple[datetime, Count, MessageID]:
        """
        `created` is to the second and an id's tail is random, so of two messages sent in one second, the reply is the later by its thread length.
        """

        return self.moment or EARLIEST, self.envelope.thread_length, self.id

    def parties(self) -> set[Address]:
        return {self.envelope.sender, self.envelope.recipient, *self.envelope.cc}

    def in_folder(self, folder: Folder) -> bool:
        return any(copy.folder == folder for copy in self.copies)


@dataclass(frozen=True)
class Thread:
    """
    A thread's newest message's sender waits on its recipient, until the recipient writes again; not when that message needs no reply, nor once its recipient has archived it or has no mailbox.
    """

    root:   MessageID
    newest: Message
    state:  State

    @property
    def waiter(self) -> Address:
        return self.newest.envelope.sender

    @property
    def waited_on(self) -> Address:
        return self.newest.envelope.recipient

    @property
    def needs_no_reply(self) -> bool:
        return self.newest.envelope.no_reply_needed

    @property
    def settled(self) -> bool:
        return self.needs_no_reply or self.state in SETTLED


@dataclass(frozen=True)
class Concern:
    kind:   str
    id:     MessageID | None
    detail: str


@dataclass
class Traffic:
    root:         Path
    now:          datetime
    thread_limit: Count
    since:        datetime | None    = None
    addresses:    list[Address]      = field(default_factory=list)
    registered:   set[Address]       = field(default_factory=set)
    messages:     dict[Key, Message] = field(default_factory=dict)
    problems:     list[Concern]      = field(default_factory=list)

    @classmethod
    def from_office(cls, office: PostOffice, thread_limit: Count, now: datetime, since: datetime | None = None, pattern: Pattern | None = None) -> Self:
        """
        Every mailbox's mail; with `pattern`, only the messages to or from an address it matches, and only those addresses.
        """

        traffic = cls(office.root, now, thread_limit, since)

        for mailbox in office.all_mailboxes():
            try:
                registration = mailbox.registration()

            except (ConfigError, MailboxError) as error:
                traffic.problems.append(Concern("unreadable", None, str(error)))
                continue

            if registration.alias_of is not None:
                continue

            traffic.registered.add(mailbox.address)

            if pattern is None or matches(mailbox.address, pattern):
                traffic.addresses.append(mailbox.address)

            for folder in Folder:
                traffic._read(mailbox.address, folder, mailbox.folder / folder)

        if pattern is not None:
            traffic.messages = {key: message for key, message in traffic.messages.items() if matches(message.envelope.sender, pattern) or matches(message.envelope.recipient, pattern)}

        return traffic

    def _read(self, address: Address, folder: Folder, directory: Path) -> None:
        for entry in _entries(directory):
            id = entry.name.removesuffix(MESSAGE_SUFFIX)

            try:
                envelope = Envelope.from_bytes(Path(entry.path).read_bytes())

            except (OSError, EnvelopeError) as error:
                self.problems.append(Concern("unreadable", id, f"{entry.path}: {error}"))
                continue

            if envelope.copy_of:
                continue  # a cc copy is the same message again, for information: it is no traffic, and nothing waits on it

            message = self.messages.setdefault((envelope.sender, id), Message(id, envelope, moment_of(envelope.created)))
            message.copies.append(Copy(address, folder))

    def pairs(self) -> Counter[tuple[Address, Address]]:
        """
        The messages each sender wrote to each recipient, since `since` if given; one without a time counts only when there is no `since`.
        """

        return Counter(
            (message.envelope.sender, message.envelope.recipient) for message in self.messages.values()
            if self.since is None or (message.moment is not None and message.moment >= self.since)
        )

    def threads(self) -> list[Thread]:
        """
        Every thread, oldest newest-message first: each one waits on its newest message's recipient.
        """

        groups: defaultdict[Key, list[Message]]       = defaultdict(list)
        by_id:  defaultdict[MessageID, list[Message]] = defaultdict(list)

        for key, message in sorted(self.messages.items()):
            by_id[key[1]].append(message)

        for message in self.messages.values():
            groups[_root_of(message, by_id)].append(message)

        threads = [Thread(root[1], newest := max(members, key=lambda m: m.order), self._state_of(newest)) for root, members in groups.items()]
        return sorted(threads, key=lambda thread: thread.newest.order)

    def _state_of(self, message: Message) -> State:
        recipient = message.envelope.recipient
        there     = {copy.folder for copy in message.copies if copy.address == recipient}

        if Folder.INBOX in there:
            return State.INBOX

        if Folder.ARCHIVE in there:
            return State.ARCHIVED

        return State.UNKNOWN if recipient in self.registered else State.GONE

    def concerns(self, threads: list[Thread]) -> list[Concern]:
        """
        A settled thread at its limit is no concern: only the ones still waiting are.
        """

        return [*self.problems, *self._limited(_shown(threads, everything=False)), *self._stale()]

    def _limited(self, threads: list[Thread]) -> Iterator[Concern]:
        for thread in threads:
            if (length := thread.newest.envelope.thread_length) >= self.thread_limit - NEAR_LIMIT:
                kind = "at-limit" if length >= self.thread_limit else "near-limit"
                yield Concern(kind, thread.newest.id, f"thread {thread.root} is at {length} of {self.thread_limit} messages ({thread.waiter} and {thread.waited_on})")

    def _stale(self) -> Iterator[Concern]:
        for message in sorted(self.messages.values(), key=lambda m: m.order):
            if message.in_folder(Folder.INBOX) and message.moment is not None and (age := self.now - message.moment) > STALE_INBOX:
                yield Concern("stale-inbox", message.id, f"in {message.envelope.recipient}'s inbox for {duration(age)}, since {shown(message.moment, self.now)}")

    def to_text(self, everything: bool = False) -> str:
        threads = self.threads()
        shown_  = _shown(threads, everything)
        hidden  = len(threads) - len(shown_)

        lines  = [f"Messages, {'since ' + shown(self.since, self.now) if self.since else 'all time'}:", *(_or_none(list(self._pair_lines())))]
        lines += ["", "Waiting, oldest first:", *(_or_none([f"  {self._thread_line(thread)}" for thread in shown_]))]

        if hidden:
            lines.append(f"  ({hidden} more whose newest message needs no reply, or its recipient has archived, or whose recipient has no mailbox now: --all lists them)")

        lines += ["", "Warnings:", *(_or_none([f"  {concern.kind}: {concern.id + ': ' if concern.id else ''}{concern.detail}" for concern in self.concerns(threads)]))]
        return "\n".join(lines) + "\n"

    def _pair_lines(self) -> Iterator[str]:
        counts = self.pairs()
        pairs  = sorted({tuple(sorted(pair)) for pair in counts})
        width  = max((len(address) for pair in pairs for address in pair), default=0)

        for a, b in pairs:
            yield f"  {a:<{width}} → {b:<{width}}  {counts[a, b]:>4}    {b:<{width}} → {a:<{width}}  {counts[b, a]:>4}"

    def _thread_line(self, thread: Thread) -> str:
        newest = thread.newest
        since  = f"{duration(self.now - newest.moment)}, since {shown(newest.moment, self.now)}" if newest.moment else "since an unknown time"
        marks  = ", no reply needed" if thread.needs_no_reply else ""
        return f'{thread.waiter} waiting on {thread.waited_on}: {since}: "{newest.envelope.subject}" ({newest.id}, {newest.envelope.thread_length} in the thread, {self._where(thread)}{marks})'

    def _where(self, thread: Thread) -> str:
        match thread.state:
            case State.INBOX:    return f"in {thread.waited_on}'s inbox"
            case State.ARCHIVED: return f"archived by {thread.waited_on}"
            case State.GONE:     return f"{thread.waited_on} has no mailbox now"
            case State.UNKNOWN:  return f"{thread.waited_on}'s copy not found"

    def to_json(self) -> str:
        threads = self.threads()
        data: dict[str, Any] = {
            "root":      str(self.root),
            "generated": _iso(self.now),
            "since":     _iso(self.since),
            "addresses": self.addresses,
            "pairs":     [{"from": sender, "to": to, "count": count} for (sender, to), count in sorted(self.pairs().items())],
            "threads":   [self._thread_json(thread) for thread in threads],
            "warnings":  [{"kind": concern.kind, "id": concern.id, "detail": concern.detail} for concern in self.concerns(threads)],
        }
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    def _thread_json(self, thread: Thread) -> dict[str, Any]:
        newest = thread.newest
        return {
            "root":            thread.root,
            "newest":          newest.id,
            "subject":         newest.envelope.subject,
            "from":            thread.waiter,
            "to":              thread.waited_on,
            "created":         _iso(newest.moment),
            "waiting_seconds": int((self.now - newest.moment).total_seconds()) if newest.moment else None,
            "thread_length":   newest.envelope.thread_length,
            "state":           str(thread.state),
            "no_reply_needed": thread.needs_no_reply,
        }

    def to_dot(self, everything: bool = False) -> str:
        counts = self.pairs()
        shown_ = _shown(self.threads(), everything)
        nodes  = sorted({*self.addresses, *(address for pair in counts for address in pair), *(address for thread in shown_ for address in (thread.waiter, thread.waited_on))})
        lines  = ["digraph macromail {", "  rankdir=LR;", '  node [shape=box, style=rounded, fontname="Helvetica"];', '  edge [fontname="Helvetica"];']
        lines += [f"  {_quoted(node)};" for node in nodes]
        lines += [f'  {_quoted(sender)} -> {_quoted(to)} [label="{count}", penwidth={1 + math.log2(count):.2f}];' for (sender, to), count in sorted(counts.items())]
        lines += [
            f"  {_quoted(thread.waiter)} -> {_quoted(thread.waited_on)} [style=dashed, color=red, fontcolor=red, label={_quoted(self._waiting_label(thread))}];"
            for thread in shown_
        ]
        return "\n".join([*lines, "}"]) + "\n"

    def _waiting_label(self, thread: Thread) -> str:
        return f"waiting {duration(self.now - thread.newest.moment)}" if thread.newest.moment else "waiting"


def to_svg(dot: str) -> str | None:
    """
    The graph drawn by Graphviz's `dot`, or None if it isn't installed.
    """

    if (program := shutil.which("dot")) is None:
        return None

    result = subprocess.run([program, "-Tsvg"], input=dot, capture_output=True, text=True, check=False)

    if result.returncode != 0:
        raise TrafficError(f"dot failed: {result.stderr.strip()}")

    return result.stdout


def duration(span: timedelta) -> str:
    minutes        = max(0, int(span.total_seconds() // 60))
    days, rest     = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)

    if days:
        return f"{days}d {hours}h"

    return f"{hours}h {minutes}m" if hours else f"{minutes}m"


def _root_of(message: Message, by_id: dict[MessageID, list[Message]]) -> Key:
    """
    Follows `in-reply-to` back as far as it goes: a parent no mailbox holds still names the thread, so its replies stay together; a loop is named by its lowest key.
    The parent is the message of that id its replier could have answered (one they sent, received, or had a copy of), the one the reply's recipient was party to first:
    two senders may pick one id, but never for the same inbox.
    """

    seen = {message.key}

    while (parent := message.envelope.in_reply_to) is not None:
        reply      = message.envelope
        candidates = [each for each in by_id.get(parent, []) if reply.sender in each.parties()]

        if not candidates:
            return "", parent

        found = max(candidates, key=lambda each: reply.recipient in each.parties())

        if found.key in seen:
            return min(seen)

        seen.add(found.key)
        message = found

    return message.key


def _shown(threads: list[Thread], everything: bool) -> list[Thread]:
    return threads if everything else [thread for thread in threads if not thread.settled]


def _or_none(lines: list[str]) -> list[str]:
    return lines or ["  none"]


def _quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _iso(moment: datetime | None) -> str | None:
    return moment.astimezone().isoformat(timespec="seconds") if moment else None


def _entries(directory: Path) -> list[os.DirEntry[str]]:
    """
    The messages in a mail folder, sorted; none if it can't be listed, which `doctor` reports.
    """

    try:
        with os.scandir(directory) as entries:
            return sorted((entry for entry in entries if is_message(entry)), key=lambda entry: entry.name)

    except OSError:
        return []
