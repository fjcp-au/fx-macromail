"""
The addresses there are to write to: every microbox the walk finds under a root, as `run --root` would, with any address claimed twice set aside.
"""

from dataclasses import dataclass, field
from pathlib     import Path
from typing      import Self

from .config    import Address, ConfigError
from .discovery import Walk, address_book, unreadable_warning
from .mail      import Mail, MailError, existing_microbox
from .routing   import Conversations, ConvoError, key_of
from .settings  import Settings


@dataclass(frozen=True, order=True)
class Member:
    """
    A live conversation of a microspace: its short name, how many messages `check` would list it, and whether it is the microspace's receiver (where mail for no conversation goes).
    """

    short:    str
    unread:   int  = 0
    receiver: bool = False

    def to_text(self, address: Address) -> str:
        return f"  {address}/{self.short}{' *' if self.receiver else ''}{f'  {self.unread} unread' if self.unread else ''}\n"


@dataclass(frozen=True, order=True)
class Listing:
    """
    A microspace's address and where it is, and its live conversations, each of which is an address too: `address/short`.
    """

    address:       Address
    path:          Path
    conversations: tuple[Member, ...] = ()


@dataclass(frozen=True)
class Addresses:
    listings:   list[Listing]
    duplicates: dict[Address, list[Path]]
    unreadable: list[Path]
    unlisted:   dict[Path, str] = field(default_factory=dict)

    @classmethod
    def from_root(cls, root: Path, settings: Settings, conversations: bool = True) -> Self:
        """
        With `conversations`, each listing has its microspace's live conversations, as MICA lists them; one MICA can't list is noted in `unlisted`.
        """

        walk     = Walk.from_root(root, settings)
        book     = address_book(walk.found)
        unlisted = {}
        listings = []

        for address, paths in book.items():
            if len(paths) != 1:
                continue

            try:
                members = _members(paths[0]) if conversations else ()

            except (ConvoError, MailError, ConfigError) as error:
                members, unlisted[paths[0]] = (), str(error)

            listings.append(Listing(address, paths[0], members))

        return cls(
            listings   = sorted(listings),
            duplicates = {address: paths for address, paths in sorted(book.items()) if len(paths) > 1},
            unreadable = walk.unreadable,
            unlisted   = unlisted,
        )

    def claimants(self, address: Address) -> list[Path]:
        """
        Every microbox that has the address, a duplicated one included.
        """

        return [listing.path for listing in self.listings if listing.address == address] + self.duplicates.get(address, [])

    def to_text(self) -> str:
        width = max((len(listing.address) for listing in self.listings), default=0)
        return "".join(f"{listing.address:<{width}}  {listing.path}\n" + "".join(member.to_text(listing.address) for member in listing.conversations) for listing in self.listings)

    def warnings(self) -> list[str]:
        return [
            *(f"the address {address} is claimed by {', '.join(map(str, paths))}: the mover delivers to none of them" for address, paths in self.duplicates.items()),
            *(unreadable_warning(path) for path in self.unreadable),
            *(f"the conversations of {path} are not listed: {error}" for path, error in self.unlisted.items()),
        ]


def _members(path: Path) -> tuple[Member, ...]:
    """
    The microspace's live conversations, as MICA lists them, each with the unread count `Mail.unread` gives it and a mark if it is the receiver.
    """

    conversations = Conversations.of_microspace(path)
    mail          = Mail(existing_microbox(path))

    try:
        unread, receiver = mail.unread(conversations), mail.receiver()

    except OSError:  # an inbox this process may not read still has its conversations to list
        unread, receiver = {}, None

    return tuple(Member(convo.short, unread.get(key_of(convo.stamp), 0), key_of(convo.stamp) == receiver) for convo in conversations.listed.items)
