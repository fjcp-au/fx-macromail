"""
The mover's microboxes and its scan: each scan settles their states, then delivers every settled message in their outboxes.
"""

import logging
import os

from collections     import Counter
from collections.abc import Callable, Sequence
from dataclasses     import dataclass
from datetime        import datetime
from pathlib         import Path

from .box       import Box, State
from .confined  import read_file
from .deliverer import HoldError, HoldReason, deliver
from .envelope  import Envelope, EnvelopeError
from .files     import is_message
from .microbox  import Microbox
from .protocol  import Delivered, Held, InboxMessage, MicroboxStatus, Microboxes, Message, Withdrawn
from .routing   import key_of


LOG = logging.getLogger(__name__)


type Emitter          = Callable[[Message], None]
type MessageSignature = tuple[int, int]


@dataclass
class Tracked:
    signature: MessageSignature
    hold:      HoldReason | None = None


class Mover:
    def __init__(self, emit: Emitter) -> None:
        self._emit                                                        = emit
        self._boxes:    list[Box]                                         = []
        self._messages: dict[Path, Tracked]                               = {}
        self._inboxes:  dict[Path, tuple[MessageSignature, InboxMessage]] = {}
        self._reported: list[MicroboxStatus] | None                       = []

    @property
    def boxes(self) -> list[Box]:
        return list(self._boxes)

    def load(self, paths: Sequence[Path]) -> None:
        """
        Covers exactly these microboxes, (re)reading every config, then scans and reports.
        """

        wanted  = list(dict.fromkeys(paths))
        current = {box.path: box for box in self._boxes}

        for box in self._boxes:
            if box.path not in wanted:
                self._forget(box)
                box.release()

        self._boxes   = [current.get(path) or Box.from_path(path) for path in wanted]
        inboxes       = {box.microbox.inbox for box in self._boxes}
        self._inboxes = {path: seen for path, seen in self._inboxes.items() if path.parent in inboxes}

        for box in self._boxes:
            box.load()

        self._mark_duplicates()
        self._reported = None
        self.scan()

    def scan(self) -> None:
        for box in self._boxes:
            box.claim()

        for box in self._boxes:
            if box.state is State.OK:
                self._scan_outbox(box)

            else:
                self._forget(box)

        self._report()

    def close(self) -> None:
        for box in self._boxes:
            box.release()

    def _mark_duplicates(self) -> None:
        claims = Counter(box.address for box in self._boxes if box.address)

        for box in self._boxes:
            if box.address and claims[box.address] > 1:
                box.mark_duplicate([str(other.path) for other in self._boxes if other.address == box.address and other is not box])

    def _scan_outbox(self, box: Box) -> None:
        if (listing := _list_messages(box.microbox, "outbox")) is None:
            return

        for path, signature in listing.items():
            tracked = self._messages.get(path)

            if tracked is None or tracked.signature != signature:
                self._messages[path] = Tracked(signature, tracked.hold if tracked else None)

            else:
                self._attempt(box, path, tracked)

        for path in self._tracked_in(box):
            if path not in listing:
                self._withdraw(path)

    def _attempt(self, sender: Box, path: Path, tracked: Tracked) -> None:
        try:
            delivery = deliver(path, sender, self._boxes)

        except HoldError as hold:
            if hold.reason != tracked.hold:
                subject, in_reply_to = (hold.envelope.subject, hold.envelope.in_reply_to) if hold.envelope else (None, None)
                self._emit(Held(path.name, str(path), hold.reason, hold.detail, subject, in_reply_to))
                LOG.warning("held %s (%s) in %s: %s", path.name, hold.reason, path.parent, hold.detail or "no detail")

            tracked.hold = hold.reason
            return

        del self._messages[path]
        envelope = delivery.envelope
        LOG.debug("delivered %s from %s to %s: %s", delivery.id, delivery.sender, delivery.recipient, delivery.to_path)
        self._emit(Delivered(
            delivery.id, delivery.sender, delivery.recipient, str(delivery.from_path), str(delivery.to_path), _now(), envelope.subject, envelope.in_reply_to,
            to_microbox       = str(delivery.to_microbox),
            recipient         = delivery.nominee,
            nominated         = delivery.nominated,
            from_conversation = key_of(envelope.from_conversation),
            to_conversation   = key_of(envelope.to_conversation),
            urgent            = envelope.urgent or None,
            from_agent        = envelope.from_agent,
            to_agent          = envelope.to_agent,
            low               = envelope.low or None,
        ))

    def _forget(self, box: Box) -> None:
        for path in self._tracked_in(box):
            self._withdraw(path)

    def _withdraw(self, path: Path) -> None:
        if self._messages.pop(path).hold is not None:
            self._emit(Withdrawn(path.name, str(path)))
            LOG.debug("withdrawn: %s is gone or its microbox is not usable", path)

    def _tracked_in(self, box: Box) -> list[Path]:
        return [path for path in self._messages if path.parent == box.microbox.outbox]

    def _report(self) -> None:
        statuses = [self._status(box) for box in self._boxes]

        if statuses != self._reported:
            self._emit(Microboxes(statuses))
            self._reported = statuses

            for box in self._boxes:
                if box.state is not State.OK:
                    LOG.warning("microbox %s is %s: %s", box.path, box.state, box.detail or "no detail")

    def _status(self, box: Box) -> MicroboxStatus:
        holds = [self._messages[path].hold for path in self._tracked_in(box)]
        held  = sum(hold is not None for hold in holds)
        return box.status(waiting=len(holds) - held, held=held, inbox=self._inbox(box))

    def _inbox(self, box: Box) -> list[InboxMessage]:
        """
        The messages waiting in the inbox, oldest first, whatever the microbox's state, since its agent can read them regardless; none if it can't be read.
        Each message's front matter is read once, and again only when the file changes.
        """

        inbox = box.microbox.inbox

        try:
            with box.microbox.folder("inbox") as fd:
                listing = _list_in(fd, inbox)
                self._forget_inboxes(inbox, listing)

                for path, signature in listing.items():
                    if (seen := self._inboxes.get(path)) is None or seen[0] != signature:
                        self._inboxes[path] = signature, _inbox_message(fd, path.name)

        except OSError:
            listing = {}
            self._forget_inboxes(inbox, listing)

        return [self._inboxes[path][1] for path in listing]

    def _forget_inboxes(self, inbox: Path, listing: dict[Path, MessageSignature]) -> None:
        for path in [path for path in self._inboxes if path.parent == inbox and path not in listing]:
            del self._inboxes[path]


def _list_messages(microbox: Microbox, name: str) -> dict[Path, MessageSignature] | None:
    """
    The messages in one of the microbox's mail folders by name, with their (size, mtime_ns); None if the folder is a link or cannot be read this time.
    """

    try:
        with microbox.folder(name) as fd:
            return _list_in(fd, microbox.directory / name)

    except OSError:
        return None


def _list_in(fd: int, folder: Path) -> dict[Path, MessageSignature]:
    with os.scandir(fd) as entries:
        messages = [entry for entry in entries if is_message(entry)]
        return {folder / entry.name: _signature(entry.stat(follow_symlinks=False)) for entry in sorted(messages, key=lambda entry: entry.name)}


def _inbox_message(folder: int, name: str) -> InboxMessage:
    """
    A message whose front matter can't be read is still listed, with no routing.
    """

    try:
        envelope = Envelope.from_bytes(read_file(folder, name))

    except (OSError, EnvelopeError):
        return InboxMessage(name)

    return InboxMessage(name, key_of(envelope.from_conversation), key_of(envelope.to_conversation), envelope.urgent or None, envelope.subject, envelope.from_agent, envelope.to_agent, envelope.kept or None, envelope.low or None)


def _signature(stat: os.stat_result) -> MessageSignature:
    return stat.st_size, stat.st_mtime_ns


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
