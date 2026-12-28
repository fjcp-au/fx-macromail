"""
Delivers one message from a sender's outbox to its recipient's inbox, then archives the sender's copy.
"""

from collections.abc import Sequence
from contextlib      import ExitStack
from dataclasses     import dataclass
from enum            import StrEnum
from pathlib         import Path

from .box      import Box
from .config   import Address, ConversationID
from .confined import LinkedFolderError, create_new, move, read_file
from .envelope import Envelope, EnvelopeError
from .protocol import MessageID


class HoldReason(StrEnum):
    BAD_ENVELOPE    = "bad-envelope"
    WRONG_SENDER    = "wrong-sender"
    UNKNOWN_ADDRESS = "unknown-address"
    RECIPIENT_DOWN  = "recipient-down"
    SELF_ADDRESSED  = "self-addressed"
    COLLISION       = "collision"
    LINKED_FOLDER   = "linked-folder"
    IO_ERROR        = "io-error"


@dataclass
class HoldError(Exception):
    reason:   HoldReason
    detail:   str      | None = None
    envelope: Envelope | None = None


@dataclass(frozen=True)
class Delivery:
    id:          MessageID
    sender:      Address
    recipient:   Address
    from_path:   Path
    to_path:     Path
    envelope:    Envelope
    to_microbox: Path
    nominee:     ConversationID | None = None
    nominated:   bool           | None = None


def deliver(message: Path, sender: Box, covered: Sequence[Box]) -> Delivery:
    """
    Raises HoldError when the message cannot be delivered yet; it is then left where it is.
    """

    try:
        return _deliver(message, sender, covered)

    except LinkedFolderError as error:
        raise HoldError(HoldReason.LINKED_FOLDER, error.strerror) from error

    except OSError as error:
        raise HoldError(HoldReason.IO_ERROR, str(error)) from error


def _deliver(message: Path, sender: Box, covered: Sequence[Box]) -> Delivery:
    with sender.microbox.folder("outbox") as outbox:
        data     = read_file(outbox, message.name, sole_link=True)
        envelope = _envelope(data)

        try:
            return _deliver_enveloped(message, data, outbox, envelope, sender, covered)

        except HoldError as hold:
            hold.envelope = envelope
            raise

        except LinkedFolderError as error:
            raise HoldError(HoldReason.LINKED_FOLDER, error.strerror, envelope) from error

        except OSError as error:
            raise HoldError(HoldReason.IO_ERROR, str(error), envelope) from error


def _deliver_enveloped(message: Path, data: bytes, outbox: int, envelope: Envelope, sender: Box, covered: Sequence[Box]) -> Delivery:
    recipient = _recipient(envelope, sender, covered)
    archived  = sender.microbox.archive / message.name
    inboxed   = recipient.microbox.inbox / message.name
    filed     = recipient.microbox.archive / message.name

    with ExitStack() as stack:
        sent_archive = stack.enter_context(sender.microbox.folder("archive"))
        inbox        = stack.enter_context(recipient.microbox.folder("inbox"))
        archive      = stack.enter_context(recipient.microbox.folder("archive"))

        _holds(sent_archive, message.name, data, "the sender's archive")

        if _holds(inbox, message.name, data, "the recipient's inbox"):
            to_path = inboxed

        elif _holds(archive, message.name, data, "the recipient's archive"):
            to_path = filed

        else:
            copy_into(data, inbox, message.name)
            to_path = inboxed

        move(outbox, sent_archive, message.name)

    return Delivery(message.name, envelope.sender, envelope.recipient, archived, to_path, envelope, recipient.path, recipient.recipient, recipient.nominated)


def _envelope(data: bytes) -> Envelope:
    try:
        return Envelope.from_bytes(data)

    except EnvelopeError as error:
        raise HoldError(HoldReason.BAD_ENVELOPE, str(error)) from error


def _recipient(envelope: Envelope, sender: Box, covered: Sequence[Box]) -> Box:
    to = envelope.recipient

    if envelope.sender != sender.address:
        raise HoldError(HoldReason.WRONG_SENDER, f"from is {envelope.sender!r}, but this outbox belongs to {sender.address!r}")

    if to == sender.address and envelope.to_conversation:
        return sender

    if to == sender.address:
        raise HoldError(HoldReason.SELF_ADDRESSED, f"to is the sender's own address {to!r}, with no to-conversation")

    # A microbox that had the address before its config broke counts too, so the hold says the recipient is down rather than unknown.
    claimants = [box for box in covered if box.address == to] or [box for box in covered if box.address is None and box.known == to]

    match claimants:
        case [recipient] if recipient.state.deliverable:
            return recipient

        case [recipient]:
            raise HoldError(HoldReason.RECIPIENT_DOWN, f"{recipient.path} is {recipient.state}")

        case []:
            raise HoldError(HoldReason.UNKNOWN_ADDRESS, f"no microbox has the address {to!r}")

        case _:
            raise HoldError(HoldReason.RECIPIENT_DOWN, f"{to!r} is claimed by more than one microbox")


def _holds(folder: int, name: str, data: bytes, where: str) -> bool:
    """
    True if the folder already holds exactly these bytes under the name, False if nothing is there; a collision otherwise.
    """

    try:
        existing = read_file(folder, name)

    except FileNotFoundError:
        return False

    if existing != data:
        raise HoldError(HoldReason.COLLISION, f"{where} already has a different {name}")

    return True


def copy_into(data: bytes, folder: int, name: str) -> None:
    try:
        create_new(folder, name, data)

    except FileExistsError:
        raise HoldError(HoldReason.COLLISION, f"{name} appeared in the recipient's inbox during delivery") from None
