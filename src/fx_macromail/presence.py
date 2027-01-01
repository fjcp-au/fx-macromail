"""
Presence: what state a mailbox's owner is in, and until when; its `presence.toml`, and what readers say of it, expired or not.
"""

import logging

from dataclasses import dataclass
from datetime    import datetime
from enum        import StrEnum
from pathlib     import Path
from typing      import Self

from .address import Address
from .config  import VERSION, ConfigError, aware, read, required, toml_lines
from .files   import replace_whole
from .mailbox import Mailbox
from .times   import shown


PRESENCE_FORMAT = "fx-macromail-presence"

logger = logging.getLogger(__name__)


class PresenceError(Exception): ...  # pragma: no branch


class State(StrEnum):
    WORKING = "working"
    IDLE    = "idle"
    STOPPED = "stopped"
    OFFLINE = "offline"


SLOW = frozenset({State.STOPPED, State.OFFLINE})


@dataclass(frozen=True)
class Presence:
    state: State
    since: datetime
    until: datetime

    @classmethod
    def from_path(cls, path: Path) -> Self:
        table = read(path, PRESENCE_FORMAT)
        state = required(table, "state", str, path)

        if state not in list(State):
            raise ConfigError(f"{path}: 'state' is {state!r}, not one of {', '.join(State)}")

        return cls(State(state), aware(required(table, "since", datetime, path), "since", path), aware(required(table, "until", datetime, path), "until", path))

    @classmethod
    def of(cls, mailbox: Mailbox) -> Self | None:
        """
        The mailbox's presence; none when it has no file, or one that can't be read, which `doctor` reports.
        """

        try:
            return cls.from_path(mailbox.presence_path)

        except ConfigError:
            return None

    def to_text(self) -> str:
        return toml_lines({"format": PRESENCE_FORMAT, "version": VERSION, "state": str(self.state), "since": self.since, "until": self.until})

    def known(self, now: datetime) -> bool:
        return now <= self.until

    def describe(self, now: datetime) -> str:
        if not self.known(now):
            return f"presence not known since {shown(self.until, now)} (was {self.state})"

        return f"{self.state} since {shown(self.since, now)}, until {shown(self.until, now)}"

    def note(self, address: Address, now: datetime) -> str | None:
        """
        The note after sending: when the recipient is stopped or offline, or its presence has expired, a reply may take a while.
        """

        if not self.known(now):
            return f"note: {address}: {self.describe(now)}, so a reply may take a while"

        if self.state in SLOW:
            return f"note: {address} is {self.state} (since {shown(self.since, now)}), so a reply may take a while"

        return None


def set_presence(mailbox: Mailbox, state: State, until: datetime, now: datetime) -> Presence:
    """
    Writes the presence whole; `since` is kept from the old one when the state is unchanged and it hasn't expired, else it is now.
    """

    if until <= now:
        raise PresenceError(f"--until {until.isoformat()} is not in the future")

    old      = Presence.of(mailbox)
    presence = Presence(state, old.since if old is not None and old.state == state and old.known(now) else now, until)
    replace_whole(presence.to_text().encode(), mailbox.presence_path)

    logger.debug("presence of %s: %s until %s", mailbox.address, state, until.isoformat())
    return presence
