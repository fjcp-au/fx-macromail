"""
A message's envelope: the flat `key: value` front matter between its opening and closing `---` lines; and its subject, the body's first H1.
"""

from dataclasses import dataclass
from enum        import StrEnum
from typing      import Self

from .address import Address


type Count = int

FENCE      = "---"
REQUIRED   = ("from", "to", "created")
QUOTES     = "\"'"
H1         = "# "
NO_SUBJECT = "(no subject)"


class Priority(StrEnum):
    CRITICAL = "critical"
    URGENT   = "urgent"
    NORMAL   = "normal"


class EnvelopeError(Exception): ...  # pragma: no branch


@dataclass(frozen=True)
class Envelope:
    sender:          Address
    recipient:       Address
    created:         str
    priority:        Priority            = Priority.NORMAL
    no_reply_needed: bool                = False
    kept:            bool                = False
    cc:              tuple[Address, ...] = ()
    copy_of:         Address | None      = None
    in_reply_to:     str | None          = None
    thread_length:   Count               = 1
    subject:         str                 = NO_SUBJECT

    @classmethod
    def from_bytes(cls, data: bytes) -> Self:
        try:
            text = data.decode("utf-8-sig")

        except UnicodeDecodeError as error:
            raise EnvelopeError(f"not UTF-8: {error}") from error

        return cls.from_text(text)

    @classmethod
    def from_text(cls, text: str) -> Self:
        lines  = text.splitlines()
        end    = _closing_fence(lines)
        fields = _fields(lines[1:end])

        if missing := [key for key in REQUIRED if not fields.get(key)]:
            raise EnvelopeError(f"missing {', '.join(missing)}")

        return cls(
            sender          = fields["from"],
            recipient       = fields["to"],
            created         = fields["created"],
            priority        = _priority(fields.get("priority", "")),
            no_reply_needed = _true(fields.get("no-reply-needed")),
            kept            = _true(fields.get("kept")),
            cc              = tuple(address for part in fields.get("cc", "").split(",") if (address := part.strip())),
            copy_of         = fields.get("copy-of") or None,
            in_reply_to     = fields.get("in-reply-to") or None,
            thread_length   = _thread_length(fields.get("thread-length")),
            subject         = _subject(lines[end + 1:]),
        )


def split(text: str) -> tuple[list[str], list[str]]:
    """
    The envelope's lines, fences and all, and the lines after it; the envelope must be well formed.
    """

    lines = text.splitlines(keepends=True)
    end   = _closing_fence([line.rstrip("\r\n") for line in lines])
    return lines[:end + 1], lines[end + 1:]


def _priority(value: str) -> Priority:
    """
    Only `critical` and `urgent` are special: anything else, or none, is normal.
    """

    match value.lower():
        case Priority.CRITICAL: return Priority.CRITICAL
        case Priority.URGENT:   return Priority.URGENT
        case _:                 return Priority.NORMAL


def _true(value: str | None) -> bool:
    return (value or "").lower() == "true"


def _closing_fence(lines: list[str]) -> int:
    if not lines or lines[0].rstrip() != FENCE:
        raise EnvelopeError(f"no front matter: the first line must be {FENCE}")

    try:
        return next(index for index, line in enumerate(lines[1:], start=1) if line.rstrip() == FENCE)

    except StopIteration:
        raise EnvelopeError(f"the front matter has no closing {FENCE}") from None


def _thread_length(value: str | None) -> Count:
    if not value:
        return 1

    if not (value.isascii() and value.isdigit()) or int(value) < 1:
        raise EnvelopeError(f"thread-length must be a whole number from 1: {value!r}")

    return int(value)


def _subject(body: list[str]) -> str:
    return next((line.removeprefix(H1).strip() for line in body if line.startswith(H1) and line.removeprefix(H1).strip()), NO_SUBJECT)


def _fields(lines: list[str]) -> dict[str, str]:
    """
    A key given twice makes the envelope ambiguous (two `to` lines name two recipients), so it is refused rather than one silently winning.
    """

    fields: dict[str, str] = {}

    for key, value in (_field(line) for line in lines if line.strip()):
        if key in fields:
            raise EnvelopeError(f"{key} appears more than once")

        fields[key] = value

    return fields


def _field(line: str) -> tuple[str, str]:
    key, colon, value = line.partition(":")

    if not colon or not key.strip():
        raise EnvelopeError(f"not a flat key: value line: {line.strip()!r}")

    return key.strip(), _unquoted(value.strip())


def _unquoted(value: str) -> str:
    quoted = len(value) >= 2 and value[0] == value[-1] and value[0] in QUOTES
    return value[1:-1] if quoted else value
