"""
A microbox as the mover sees it: its address and problems, loaded at each (re)start; its state and lock, settled at each scan;
and its recipient, re-read at each scan whenever its local config has changed.
"""

import time

from dataclasses import dataclass, field
from enum        import StrEnum
from pathlib     import Path
from typing      import Self

from .config   import Address, ConfigError, ConversationID
from .microbox import LOCK_NAME, Microbox, MicroboxLock
from .protocol import Count, InboxMessage, MicroboxStatus
from .routing  import key_of


class State(StrEnum):
    OK                = "ok"
    BAD_CONFIG        = "bad-config"
    DUPLICATE_ADDRESS = "duplicate-address"
    LOCKED            = "locked"
    MISSING           = "missing"

    @property
    def deliverable(self) -> bool:
        return self in (State.OK, State.LOCKED)


type Problem         = tuple[State, str]
type ConfigSignature = tuple[int, int, int]


@dataclass
class Box:
    path:      Path
    microbox:  Microbox
    state:     State                  = State.OK
    address:   Address         | None = None
    detail:    str             | None = None
    lock:      MicroboxLock    | None = None
    known:     Address         | None = None
    recipient: ConversationID  | None = None
    nominated: bool            | None = None
    problem:   Problem         | None = field(default=None, repr=False)
    swept:     bool                   = field(default=False, repr=False)
    seen:      ConfigSignature | None = field(default=None, repr=False)

    @classmethod
    def from_path(cls, path: Path) -> Self:
        return cls(path, Microbox(path))

    def load(self) -> None:
        """
        Reads the config, at start and restart only; scans use what was loaded.
        """

        self.address, self.problem, self.seen = None, None, None

        try:
            self.address = self.known = self.microbox.config.address

        except ConfigError as error:
            self.problem = State.BAD_CONFIG, str(error)

        self.refresh_recipient()

    def mark_duplicate(self, others: list[str]) -> None:
        self.problem = State.DUPLICATE_ADDRESS, f"also claimed by {', '.join(others)}"

    def claim(self) -> None:
        """
        At each scan: takes the outbox lock if the microbox is usable, or releases it if not; recreates any missing folders.
        """

        self.refresh_recipient()

        if self.problem is not None:
            self._settle(*self.problem)
            return

        if not self.microbox.exists():
            self._settle(State.MISSING, f"{self.microbox.directory} no longer exists")
            return

        try:
            self.microbox.ensure_folders()
            self.lock = self.lock or self._acquire()

        except OSError as error:
            self._settle(State.BAD_CONFIG, f"cannot set up the microbox: {error}")
            return

        self.state, self.detail = (State.OK, None) if self.lock else (State.LOCKED, "another mover holds the lock")

        if not self.swept:
            self._sweep_parts()

    def refresh_recipient(self) -> None:
        """
        The recipient, and whether it was nominated (None with no recipient), is the one setting followed while the mover runs, since fx-macroscope changes it at any time; the local config is re-read only when it has changed, and none means no recipient.
        The recipient is reported by its key, its stamp, whatever slug it was stored with, so a rename never changes what is reported.
        """

        try:
            stat = self.microbox.local_config_path.stat()

        except OSError:
            self.recipient, self.nominated, self.seen = None, None, None
            return

        if (signature := (stat.st_ino, stat.st_size, stat.st_mtime_ns)) == self.seen:
            return

        self.seen = signature

        try:
            config = self.microbox.local_config

        except ConfigError:
            self.recipient, self.nominated = None, None
            return

        self.recipient = key_of(config.recipient)
        self.nominated = config.nominated if config.recipient else None

    def release(self) -> None:
        if self.lock is not None:
            self.lock.release()
            self.lock = None

    def status(self, waiting: Count, held: Count, inbox: list[InboxMessage]) -> MicroboxStatus:
        return MicroboxStatus(
            path=str(self.path), address=self.address, state=self.state, detail=self.detail, waiting=waiting, held=held, inbox=len(inbox),
            recipient=self.recipient, nominated=self.nominated, inbox_messages=inbox,
        )

    def _settle(self, state: State, detail: str) -> None:
        self.release()
        self.state, self.detail = state, detail

    def _sweep_parts(self) -> None:
        self.swept = True

        self.microbox.sweep_parts(time.time())

    def _acquire(self) -> MicroboxLock | None:
        with self.microbox.folder() as mail:
            return MicroboxLock.acquire(LOCK_NAME, dir_fd=mail)
