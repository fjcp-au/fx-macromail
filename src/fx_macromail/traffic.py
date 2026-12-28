"""
The macrospace's mail traffic, read from every microbox's inbox, outbox and archive: who has written to whom, which threads wait on whom, and what looks stuck.
Read only: it never moves or changes mail.
"""

import json
import math
import os
import re
import shutil
import subprocess

from collections     import Counter, defaultdict
from collections.abc import Iterator
from dataclasses     import dataclass, field
from datetime        import UTC, datetime, timedelta, tzinfo
from enum            import StrEnum
from pathlib         import Path
from typing          import Any, Self

from .config    import Address
from .discovery import Walk, address_book, unreadable_warning
from .envelope  import Envelope, EnvelopeError, moment_of
from .files     import MESSAGE_SUFFIX, is_message
from .mail      import MAX_THREAD_LENGTH
from .microbox  import Microbox
from .protocol  import Count, MessageID
from .settings  import Settings


NEAR_CAP: Count = MAX_THREAD_LENGTH - 2
STALE_INBOX     = timedelta(days=1)
ID_STAMP        = re.compile(r"(\d{14})")
EARLIEST        = datetime.min.replace(tzinfo=UTC)


class TrafficError(Exception): ...  # pragma: no branch


class Folder(StrEnum):
    INBOX   = "inbox"
    OUTBOX  = "outbox"
    ARCHIVE = "archive"


class State(StrEnum):
    """
    Where a thread's newest message is: what its recipient has, or hasn't, done with it.
    """

    OUTBOX   = "outbox"
    HELD     = "held"
    INBOX    = "inbox"
    ARCHIVED = "archived"
    GONE     = "gone"
    UNKNOWN  = "unknown"


SETTLED = (State.ARCHIVED, State.GONE)


@dataclass(frozen=True)
class Copy:
    microbox: Path
    address:  Address | None
    folder:   Folder


@dataclass
class Message:
    id:       MessageID
    envelope: Envelope
    moment:   datetime | None
    copies:   list[Copy] = field(default_factory=list)

    @property
    def order(self) -> tuple[datetime, MessageID]:
        return self.moment or EARLIEST, self.id

    def in_folder(self, folder: Folder) -> bool:
        return any(copy.folder == folder for copy in self.copies)


@dataclass(frozen=True)
class Thread:
    """
    A thread's newest message's sender waits on its recipient, until the recipient writes again.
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


@dataclass(frozen=True)
class Concern:
    kind:   str
    id:     MessageID | None
    detail: str


@dataclass
class Traffic:
    root:     Path
    now:      datetime
    since:    datetime | None                      = None
    zone:     tzinfo | None                        = None
    agents:   dict[Address, Path]                  = field(default_factory=dict)
    messages: dict[MessageID, Message]             = field(default_factory=dict)
    problems: list[Concern]                        = field(default_factory=list)

    @classmethod
    def from_root(cls, root: Path, settings: Settings, now: datetime | None = None, since: datetime | None = None, zone: tzinfo | None = None) -> Self:
        walk    = Walk.from_root(root, settings)
        book    = address_book(walk.found)
        traffic = cls(root, now or datetime.now(UTC), since, zone)

        traffic.agents = {address: paths[0] for address, paths in sorted(book.items()) if len(paths) == 1}
        owners         = {path: address for address, paths in book.items() for path in paths}

        traffic.problems += [Concern("duplicate-address", None, f"the address {address} is claimed by {', '.join(map(str, paths))}") for address, paths in sorted(book.items()) if len(paths) > 1]
        traffic.problems += [Concern("unreadable", None, unreadable_warning(path)) for path in walk.unreadable]

        for path in walk.found:
            traffic._read_microbox(path, owners.get(path))

        return traffic

    def _read_microbox(self, path: Path, address: Address | None) -> None:
        microbox = Microbox(path)

        for folder, directory in zip(Folder, (microbox.inbox, microbox.outbox, microbox.archive), strict=True):
            for entry in _entries(directory):
                try:
                    envelope = Envelope.from_bytes(Path(entry.path).read_bytes())

                except (OSError, EnvelopeError) as error:
                    self.problems.append(Concern("unreadable", entry.name, f"{entry.path}: {error}"))
                    continue

                if envelope.copy_of:
                    continue  # a cc copy is the same message again, for information: it is no traffic, and nothing waits on it

                message = self.messages.setdefault(entry.name, Message(entry.name, envelope, _moment(envelope, entry.name)))
                message.copies.append(Copy(path, address, folder))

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

        groups: defaultdict[MessageID, list[Message]] = defaultdict(list)

        for message in self.messages.values():
            groups[self._root_of(message)].append(message)

        threads = [Thread(root, newest := max(members, key=lambda m: m.order), self._state_of(newest)) for root, members in groups.items()]
        return sorted(threads, key=lambda thread: thread.newest.order)

    def _root_of(self, message: Message) -> MessageID:
        """
        Follows `in-reply-to` back as far as it goes: a parent no microbox holds still names the thread, so its replies stay together; a loop is named by its lowest id.
        """

        seen = {message.id}

        while (parent := message.envelope.in_reply_to) is not None:
            parent = parent if parent.endswith(MESSAGE_SUFFIX) else parent + MESSAGE_SUFFIX

            if parent in seen:
                return min(seen)

            if (found := self.messages.get(parent)) is None:
                return parent

            seen.add(parent)
            message = found

        return message.id

    def _state_of(self, message: Message) -> State:
        recipient = message.envelope.recipient
        there     = {copy.folder for copy in message.copies if copy.address == recipient}

        if Folder.INBOX in there:
            return State.INBOX

        if Folder.ARCHIVE in there:
            return State.ARCHIVED

        if message.in_folder(Folder.OUTBOX):
            return State.OUTBOX if recipient in self.agents else State.HELD

        return State.UNKNOWN if recipient in self.agents else State.GONE

    def concerns(self, threads: list[Thread]) -> list[Concern]:
        """
        A settled thread at its cap is no concern: only the ones still waiting are.
        """

        return [*self.problems, *self._capped(_shown(threads, everything=False)), *self._held(), *self._stale()]

    def _capped(self, threads: list[Thread]) -> Iterator[Concern]:
        for thread in threads:
            if (length := thread.newest.envelope.thread_length) >= NEAR_CAP:
                kind = "at-cap" if length >= MAX_THREAD_LENGTH else "near-cap"
                yield Concern(kind, thread.newest.id, f"thread {thread.root} is at {length} of {MAX_THREAD_LENGTH} messages ({thread.waiter} and {thread.waited_on})")

    def _held(self) -> Iterator[Concern]:
        for message in sorted(self.messages.values(), key=lambda m: m.order):
            if message.in_folder(Folder.OUTBOX) and (to := message.envelope.recipient) not in self.agents:
                yield Concern("held", message.id, f"held in {message.envelope.sender}'s outbox: no microbox has the address {to!r}")

    def _stale(self) -> Iterator[Concern]:
        for message in sorted(self.messages.values(), key=lambda m: m.order):
            if message.in_folder(Folder.INBOX) and message.moment is not None and (age := self.now - message.moment) > STALE_INBOX:
                yield Concern("stale-inbox", message.id, f"in {message.envelope.recipient}'s inbox for {duration(age)}, since {self.when(message.moment)}")

    def when(self, moment: datetime) -> str:
        """
        Local time with its offset; the date too unless it is today.
        """

        local = moment.astimezone(self.zone)
        today = local.date() == self.now.astimezone(self.zone).date()
        return local.timetz().isoformat(timespec="seconds") if today else local.isoformat(sep=" ", timespec="seconds")

    def to_text(self, everything: bool = False) -> str:
        threads = self.threads()
        shown   = _shown(threads, everything)
        hidden  = len(threads) - len(shown)

        lines = [f"Messages, {'since ' + self.when(self.since) if self.since else 'all time'}:", *(_or_none(list(self._pair_lines())))]
        lines += ["", "Waiting, oldest first:", *(_or_none([f"  {self._thread_line(thread)}" for thread in shown]))]

        if hidden:
            lines.append(f"  ({hidden} more whose newest message its recipient has archived, or whose recipient's address no longer exists: --all lists them)")

        lines += ["", "Warnings:", *(_or_none([f"  {concern.kind}: {concern.id + ': ' if concern.id else ''}{concern.detail}" for concern in self.concerns(threads)]))]
        return "\n".join(lines) + "\n"

    def _pair_lines(self) -> Iterator[str]:
        counts = self.pairs()
        pairs  = sorted({tuple(sorted(pair)) for pair in counts})
        width  = max((len(address) for pair in pairs for address in pair), default=0)

        for a, b in pairs:
            yield f"  {a:<{width}} → {b:<{width}}  {counts[a, b]:>4}    {b:<{width}} → {a:<{width}}  {counts[b, a]:>4}"

    def _thread_line(self, thread: Thread) -> str:
        newest  = thread.newest
        since   = f"{duration(self.now - newest.moment)}, since {self.when(newest.moment)}" if newest.moment else "since an unknown time"
        subject = f'"{newest.envelope.subject}"' if newest.envelope.subject else "(no subject)"
        return f"{thread.waiter} waiting on {thread.waited_on}: {since}: {subject} ({newest.id}, {newest.envelope.thread_length} in the thread, {self._where(thread)})"

    def _where(self, thread: Thread) -> str:
        match thread.state:
            case State.INBOX:    return f"in {thread.waited_on}'s inbox"
            case State.ARCHIVED: return f"archived by {thread.waited_on}"
            case State.OUTBOX:   return f"in {thread.waiter}'s outbox, not delivered yet"
            case State.HELD:     return f"held in {thread.waiter}'s outbox"
            case State.GONE:     return f"no microbox has the address {thread.waited_on} now"
            case State.UNKNOWN:  return f"{thread.waited_on}'s copy not found"

    def to_json(self) -> str:
        threads = self.threads()
        data: dict[str, Any] = {
            "root":      str(self.root),
            "generated": self._iso(self.now),
            "since":     self._iso(self.since),
            "agents":    [{"address": address, "path": str(path)} for address, path in self.agents.items()],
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
            "created":         self._iso(newest.moment),
            "waiting_seconds": int((self.now - newest.moment).total_seconds()) if newest.moment else None,
            "thread_length":   newest.envelope.thread_length,
            "state":           str(thread.state),
        }

    def _iso(self, moment: datetime | None) -> str | None:
        return moment.astimezone(self.zone).isoformat(timespec="seconds") if moment else None

    def to_dot(self, everything: bool = False) -> str:
        counts  = self.pairs()
        shown   = _shown(self.threads(), everything)
        nodes   = sorted({*self.agents, *(address for pair in counts for address in pair), *(address for thread in shown for address in (thread.waiter, thread.waited_on))})
        lines   = ["digraph macromail {", "  rankdir=LR;", '  node [shape=box, style=rounded, fontname="Helvetica"];', '  edge [fontname="Helvetica"];']
        lines  += [f"  {_quoted(node)};" for node in nodes]
        lines  += [f'  {_quoted(sender)} -> {_quoted(to)} [label="{count}", penwidth={1 + math.log2(count):.2f}];' for (sender, to), count in sorted(counts.items())]
        lines  += [
            f"  {_quoted(thread.waiter)} -> {_quoted(thread.waited_on)} [style=dashed, color=red, fontcolor=red, label={_quoted(self._waiting_label(thread))}];"
            for thread in shown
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
    minutes = max(0, int(span.total_seconds() // 60))
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)

    if days:
        return f"{days}d {hours}h"

    return f"{hours}h {minutes}m" if hours else f"{minutes}m"


def _shown(threads: list[Thread], everything: bool) -> list[Thread]:
    return threads if everything else [thread for thread in threads if thread.state not in SETTLED]


def _or_none(lines: list[str]) -> list[str]:
    return lines or ["  none"]


def _quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _moment(envelope: Envelope, id: MessageID) -> datetime | None:
    """
    The envelope's `created`, or failing that the UTC time a message id starts with.
    """

    if (moment := moment_of(envelope.created)) is not None:
        return moment

    if match := ID_STAMP.match(id):
        return datetime.strptime(match[1], "%Y%m%d%H%M%S").replace(tzinfo=UTC)

    return None


def _entries(directory: Path) -> list[os.DirEntry[str]]:
    try:
        with os.scandir(directory) as entries:
            return sorted((entry for entry in entries if is_message(entry)), key=lambda entry: entry.name)

    except OSError:
        return []
