"""
The JSONL protocol between fx-macroscope and fx-macromail: one JSON object per line, each with a `type`.
"""

import json
import os

from dataclasses import asdict, dataclass, field
from typing      import Any, ClassVar, TextIO

from .config import Address


PROTOCOL = 1

type JSON      = dict[str, Any]
type MessageID = str
type Seconds   = float
type Count     = int


class ProtocolError(Exception): ...  # pragma: no branch


@dataclass(frozen=True)
class Message:
    type: ClassVar[str]

    def to_json(self) -> JSON:
        fields: JSON = _without_nones({key.removesuffix("_"): value for key, value in asdict(self).items()})
        return {"type": self.type} | fields

    def to_line(self) -> str:
        return json.dumps(self.to_json(), separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class Restart(Message):
    type: ClassVar[str] = "restart"


@dataclass(frozen=True)
class CollectDeliver(Message):
    type: ClassVar[str] = "collect-deliver"


@dataclass(frozen=True)
class Hello(Message):
    type: ClassVar[str] = "hello"

    version:          str
    protocol:         int
    interval_seconds: Seconds


@dataclass(frozen=True)
class InboxMessage:
    """
    A message waiting in an inbox, with the routing in its front matter: what fx-macroscope routes by when no `delivered` told it.
    """

    id:                MessageID
    from_conversation: str | None = None
    to_conversation:   str | None = None
    urgent:            bool | None = None
    subject:           str  | None = None
    from_agent:        str  | None = None
    to_agent:          str  | None = None
    kept:              bool | None = None
    low:               bool | None = None


@dataclass(frozen=True, kw_only=True)
class MicroboxStatus:
    path:           str
    address:        Address | None = None
    state:          str
    detail:         str  | None = None
    waiting:        Count
    held:           Count
    inbox:          Count
    recipient:      str  | None = None
    nominated:      bool | None = None
    inbox_messages: list[InboxMessage] = field(default_factory=list)


@dataclass(frozen=True)
class Microboxes(Message):
    type: ClassVar[str] = "microboxes"

    microboxes: list[MicroboxStatus]


@dataclass(frozen=True)
class Delivered(Message):
    """
    What fx-macroscope routes by: `to_conversation` for a reply, else the recipient microbox's nominated `recipient` conversation.
    Every conversation the mover reports, here and in `microboxes`, is a stamp (`routing.key_of`), so a rename never changes it.
    """

    type: ClassVar[str] = "delivered"

    id:                MessageID
    from_:             Address
    to:                Address
    from_path:         str
    to_path:           str
    at:                str
    subject:           str | None = None
    in_reply_to:       str | None = None
    to_microbox:       str | None = None
    recipient:         str | None = None
    nominated:         bool | None = None
    from_conversation: str | None = None
    to_conversation:   str | None = None
    urgent:            bool | None = None
    from_agent:        str  | None = None
    to_agent:          str  | None = None
    low:               bool | None = None


@dataclass(frozen=True)
class Held(Message):
    type: ClassVar[str] = "held"

    id:          MessageID
    path:        str
    reason:      str
    detail:      str | None = None
    subject:     str | None = None
    in_reply_to: str | None = None


@dataclass(frozen=True)
class Withdrawn(Message):
    type: ClassVar[str] = "withdrawn"

    id:   MessageID
    path: str


@dataclass(frozen=True)
class Error(Message):
    type: ClassVar[str] = "error"

    message: str


@dataclass(frozen=True)
class Bye(Message):
    type: ClassVar[str] = "bye"


type Request = Restart | CollectDeliver


def parse_request(line: str | bytes) -> Request:
    try:
        data = json.loads(line)

    except ValueError as error:
        raise ProtocolError(f"not JSON: {error}") from error

    if not isinstance(data, dict):
        raise ProtocolError("not a JSON object")

    match data.get("type"):
        case "restart":         return Restart()
        case "collect-deliver": return CollectDeliver()
        case str() as other:
            raise ProtocolError(f"unknown message type {other!r}")

        case _:
            raise ProtocolError("no type")


@dataclass
class LineWriter:
    """
    Writes each message as one line and flushes; once the reader has gone, further messages are discarded.
    """

    stream: TextIO
    broken: bool = field(default=False, init=False)

    def __call__(self, message: Message) -> None:
        if self.broken:
            return

        try:
            self.stream.write(message.to_line() + "\n")
            self.stream.flush()

        except BrokenPipeError:
            self.broken = True
            self._silence()

    def _silence(self) -> None:
        # Pointing the stream at /dev/null stops the interpreter tripping over the broken pipe again when it flushes at exit.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, self.stream.fileno())
        os.close(devnull)


def _without_nones(value: Any) -> Any:
    match value:
        case dict(): return {key: _without_nones(item) for key, item in value.items() if item is not None}
        case list(): return [_without_nones(item) for item in value]
        case _:      return value
