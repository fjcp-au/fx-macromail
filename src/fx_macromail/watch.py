"""
Watching a post office: a pass over every inbox each watch-interval, running a command once for each message that arrived.
"""

import fcntl
import logging
import os
import shlex
import signal
import subprocess

from collections.abc import Iterator
from contextlib      import contextmanager
from dataclasses     import dataclass, field
from pathlib         import Path
from threading       import Event
from typing          import Self

from .address    import Address
from .config     import Settings
from .envelope   import Envelope, EnvelopeError, Priority
from .files      import MESSAGE_SUFFIX, is_message
from .postoffice import PostOffice


LOCK  = "watch.lock"
ORDER = {Priority.CRITICAL: 0, Priority.URGENT: 1, Priority.NORMAL: 2}

logger = logging.getLogger(__name__)


class WatchError(Exception): ...  # pragma: no branch


@dataclass(frozen=True)
class Arrival:
    address:  Address
    id:       str
    priority: Priority
    path:     Path


@dataclass
class Watcher:
    office:   PostOffice
    command:  list[str]
    settings: Settings
    seen:     dict[Address, set[str]] = field(default_factory=dict)
    failing:  set[Address]            = field(default_factory=set)

    @classmethod
    def from_command(cls, office: PostOffice, command: str, settings: Settings) -> Self:
        if not (words := shlex.split(command)):
            raise WatchError("--run needs a command")

        return cls(office, words, settings)

    def watch(self, stop: Event) -> None:
        """
        Passes until `stop` is set, finishing the command in hand first.
        """

        logger.info("watching %s", self.office.root)

        while not stop.is_set():
            for arrival in self.arrivals():
                if stop.is_set():
                    break

                self.run(arrival)

            stop.wait(self.settings.watch_interval)

        logger.info("stopped watching %s", self.office.root)

    def arrivals(self) -> list[Arrival]:
        """
        One pass: each message not seen in the last one, never a kept one, critical first, then urgent, then normal, oldest first within each.
        An inbox that can't be listed keeps what was seen in it, so its old mail isn't new when it can be listed again.
        """

        seen:     dict[Address, set[str]] = {}
        arrivals: list[Arrival]           = []

        for mailbox in self.office.all_mailboxes():
            if not mailbox.inbox.is_dir():
                continue

            before = self.seen.get(mailbox.address, set())

            if (waiting := self._messages(mailbox.address, mailbox.inbox)) is None:
                seen[mailbox.address] = before
                continue

            seen[mailbox.address] = set(waiting)
            arrivals             += [arrival for id, path in waiting.items() if id not in before and (arrival := _arrival(mailbox.address, id, path)) is not None]

        self.seen = seen
        return sorted(arrivals, key=lambda arrival: (ORDER[arrival.priority], arrival.id))

    def run(self, arrival: Arrival) -> None:
        """
        Runs the command for one message; a failure is logged, never retried, since the agent finds the message at its next check.
        The command runs in a session of its own, so a timeout stops every process it started, not only itself.
        """

        argv = [*self.command, arrival.address, arrival.id, arrival.priority, str(arrival.path)]
        logger.debug("running %s", shlex.join(argv))

        try:
            process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, start_new_session=True)

        except OSError as error:
            logger.warning("the command for %s in %s can't be run: %s", arrival.id, arrival.address, error)
            return

        try:
            if (code := process.wait(timeout=self.settings.watch_timeout)) != 0:
                logger.warning("the command for %s in %s exited %d", arrival.id, arrival.address, code)

        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            logger.warning("the command for %s in %s ran past %ss and was stopped", arrival.id, arrival.address, self.settings.watch_timeout)

    def _messages(self, address: Address, inbox: Path) -> dict[str, Path] | None:
        """
        The messages in `inbox` by id, or None when it can't be listed: warned once when it starts failing, and noted when it recovers.
        """

        try:
            with os.scandir(inbox) as entries:
                messages = {entry.name.removesuffix(MESSAGE_SUFFIX): Path(entry.path) for entry in entries if is_message(entry)}

        except OSError as error:
            if address not in self.failing:
                logger.warning("%s can't be listed: %s", inbox, error)
                self.failing.add(address)

            return None

        if address in self.failing:
            logger.info("%s can be listed again", inbox)
            self.failing.discard(address)

        return messages


@contextmanager
def watch_lock(office: PostOffice) -> Iterator[None]:
    """
    Holds `watch.lock` in the post office, so only one watcher runs on it.
    """

    descriptor = os.open(office.root / LOCK, os.O_RDWR | os.O_CREAT, 0o644)

    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)

        except BlockingIOError:
            raise WatchError(f"another watch is running on {office.root}") from None

        yield

    finally:
        os.close(descriptor)


def _arrival(address: Address, id: str, path: Path) -> Arrival | None:
    try:
        envelope = Envelope.from_bytes(path.read_bytes())

    except FileNotFoundError:
        return None

    except (OSError, EnvelopeError) as error:
        logger.warning("%s in %s can't be read, so it runs as normal: %s", id, address, error)
        return Arrival(address, id, Priority.NORMAL, path)

    return None if envelope.kept else Arrival(address, id, envelope.priority, path)
