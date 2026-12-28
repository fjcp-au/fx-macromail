"""
A message's envelope: the flat `key: value` front matter between its opening and closing `---` lines; and its subject, the body's first H1.
"""

from dataclasses import dataclass
from datetime    import UTC, datetime
from typing      import Self

from .config   import Address, ConversationID
from .protocol import Count


FENCE    = "---"
REQUIRED = ("from", "to", "created")
QUOTES   = "\"'"
H1       = "# "

# The kinds of message a harness writes, not an agent (`send --auto`), each with what it tells the reader.
AUTO_KINDS = {"beacon": "its sender is a stopped agent"}


class EnvelopeError(Exception): ...  # pragma: no branch


@dataclass(frozen=True)
class Envelope:
    sender:        Address
    recipient:     Address
    created:       str
    in_reply_to:       str            | None = None
    thread_length:     Count                 = 1
    subject:           str            | None = None
    from_conversation: ConversationID | None = None
    to_conversation:   ConversationID | None = None
    cc:                tuple[Address, ...]   = ()
    copy_of:           Address        | None = None
    urgent:            bool                  = False
    low:               bool                  = False
    auto:              str            | None = None
    from_agent:        str            | None = None
    to_agent:          str            | None = None
    kept:              bool                  = False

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

        urgent = fields.get("urgent", "").lower() == "true" and not fields.get("copy-of") and not fields.get("auto")
        low    = (fields.get("low", "").lower() == "true" or bool(fields.get("copy-of"))) and not urgent

        return cls(
            sender            = fields["from"],
            recipient         = fields["to"],
            created           = fields["created"],
            in_reply_to       = fields.get("in-reply-to") or None,
            thread_length     = _thread_length(fields.get("thread-length")),
            subject           = _subject(lines[end + 1:]),
            from_conversation = fields.get("from-conversation") or None,
            to_conversation   = fields.get("to-conversation") or None,
            cc                = tuple(address for part in fields.get("cc", "").split(",") if (address := part.strip())),
            copy_of           = fields.get("copy-of") or None,
            urgent            = urgent,
            low               = low,
            from_agent        = fields.get("from-agent") or None,
            to_agent          = fields.get("to-agent") or None,
            auto              = fields.get("auto") or None,
            kept              = fields.get("kept", "").lower() == "true",
        )


def moment_of(created: str) -> datetime | None:
    """
    An envelope's `created`, taken as UTC if it gives no offset; None if it isn't a date and time at all.
    """

    try:
        moment = datetime.fromisoformat(created)

    except ValueError:
        return None

    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _closing_fence(lines: list[str]) -> int:

    if not lines or lines[0].rstrip() != FENCE:
        raise EnvelopeError(f"no front matter: the first line must be {FENCE}")

    try:
        end = next(index for index, line in enumerate(lines[1:], start=1) if line.rstrip() == FENCE)

    except StopIteration:
        raise EnvelopeError(f"the front matter has no closing {FENCE}") from None

    return end


def _thread_length(value: str | None) -> Count:
    if not value:
        return 1

    if not (value.isascii() and value.isdigit()) or int(value) < 1:
        raise EnvelopeError(f"thread-length must be a whole number from 1: {value!r}")

    return int(value)


def _subject(body: list[str]) -> str | None:
    return next((line.removeprefix(H1).strip() for line in body if line.startswith(H1) and line.removeprefix(H1).strip()), None)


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
