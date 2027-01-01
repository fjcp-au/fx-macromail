"""
Macromail addresses: their rules, the mailbox folder each names, and shell-style matching.
"""

import re

from fnmatch import fnmatchcase
from pathlib import Path


type Address = str
type Pattern = str

PART     = re.compile(r"[a-z0-9][a-z0-9-]*")
RESERVED = frozenset({"inbox", "sent", "archive"})


class AddressError(ValueError): ...  # pragma: no branch


def validate(text: str) -> Address:
    """
    The address, if every part between its slashes is lowercase letters, digits and `-`, starting with a letter or digit, and none is reserved.
    """

    for part in text.split("/"):
        if not PART.fullmatch(part):
            raise AddressError(f"{text!r} is not a valid address: each part, between slashes, is lowercase letters, digits and '-', starting with a letter or digit")

        if part in RESERVED:
            raise AddressError(f"{text!r} is not a valid address: {part!r} can't be a part of one")

    return text


def folder(mailboxes: Path, address: Address) -> Path:
    return mailboxes.joinpath(*address.split("/"))


def from_folder(mailboxes: Path, path: Path) -> Address:
    return "/".join(path.relative_to(mailboxes).parts)


def matches(address: Address, pattern: Pattern) -> bool:
    return fnmatchcase(address, pattern)
