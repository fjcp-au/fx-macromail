"""
Which conversation a conversation id names, which an inbox message is for, and how an address names a conversation: the rules `recipient`, `check`, `send` and the mover share,
and fx-macroscope routes by (fx-agents-arch's docs/macrospace-design.md, "Mail").
"""

import json
import re
import subprocess

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from functools   import cached_property
from pathlib     import Path
from typing      import Self, overload

from .config import AGENT_NAME_PATTERN, CONVERSATION_PATTERN, Address, ConversationID


ARCHIVED_CONVOS = "z_archive"
STAMP_PATTERN   = re.compile(r"\d{4}-\d{2}-\d{2}-\d{6}[+-]\d{4}")
TIME_PATTERN    = re.compile(r"\d{4}-\d{2}-\d{2}-(\d{6})[+-]\d{4}")
TIME_DIGITS     = re.compile(r"\d{6}")
ASK_TIMEOUT     = 10.0


class ConvoError(Exception): ...  # pragma: no branch


@overload
def key_of(id: ConversationID) -> ConversationID: ...
@overload
def key_of(id: None) -> None: ...
@overload
def key_of(id: ConversationID | None) -> ConversationID | None: ...

def key_of(id: ConversationID | None) -> ConversationID | None:
    """
    A conversation's identity for mail: the stamp its id starts with (`2026-11-03-100834+1100` of `2026-11-03-100834+1100-dev-claude`),
    which no rename changes, else the whole id.
    """

    if id is None:
        return id

    bare = id.removesuffix(".agent")

    if (stamp := STAMP_PATTERN.match(bare)) is None or bare[stamp.end():stamp.end() + 1] not in ("", "-"):
        return bare

    return stamp.group()


def same(one: ConversationID | None, other: ConversationID | None) -> bool:
    return one is not None and key_of(one) == key_of(other)


@dataclass(frozen=True)
class Conversations:
    """
    A microspace's live conversations, as MICA lists them (see `Convos`); an archived one is not among them.
    """

    root:    Path
    aliases: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def of_microspace(cls, root: Path, aliases: Mapping[str, str] | None = None) -> Self:
        return cls(root, aliases or {})

    @cached_property
    def listed(self) -> Convos:
        """
        Asked for once, however many times a message is checked against it.
        """

        return replace(Convos.from_root(self.root), aliases=dict(self.aliases))

    def matches(self, id: ConversationID | None) -> list[ConversationID]:
        """
        The live conversations an id names, by their directory names, matched on the stamp the listing gives (an id may be a package path): those with its key, so a bare stamp, a current full name and a stale one
        (its slug since renamed) all name the same conversation. More than one is ambiguous, which a stamp to the second never is in practice.
        """

        return sorted(convo.id for convo in self.named(id))

    def resolve(self, id: ConversationID | None) -> ConversationID | None:
        """
        The stamp of the one live conversation the id names, which is the key mail stores; None if it names none, or more than one.
        """

        match self.named(id):
            case [convo]: return convo.stamp
            case _:       return None

    def named(self, id: ConversationID | None) -> list[Convo]:
        if id is None or id == ARCHIVED_CONVOS or CONVERSATION_PATTERN.fullmatch(id) is None:
            return []

        return [convo for convo in self.listed.items if same(convo.stamp, id) or convo.id == id]

    def is_live(self, id: ConversationID | None) -> bool:
        return self.resolve(id) is not None

    def owner(self, to_conversation: ConversationID | None, recipient: ConversationID | None) -> ConversationID | None:
        """
        The key of the message's `to-conversation` if that is live, else of the microbox's `recipient` if that is; None means the message is everyone's.
        A message is for its owner, or for every conversation if it has none: the one rule `check` narrows by.
        """

        return next((key_of(id) for id in (to_conversation, recipient) if self.is_live(id)), None)


@dataclass(frozen=True)
class Convo:
    """
    A live conversation: its directory name (`id`), its identity (`stamp`, which no rename changes), its `slug` if it has one,
    and the `short` name it is shown by.
    """

    id:    ConversationID
    stamp: ConversationID
    slug:  str | None
    short: str

    @classmethod
    def from_item(cls, item: object) -> Self:
        if (not isinstance(item, dict) or not all(isinstance(item.get(key), str) and item[key] for key in ("id", "stamp", "short"))
                or not isinstance(item.get("slug", 0), str | None)):
            raise ConvoError(f"MICA listed a conversation without an id, stamp, slug and short name: {item!r}")

        return cls(item["id"], item["stamp"], item["slug"] or None, item["short"])

    @property
    def time(self) -> str | None:
        """
        The six digits of the stamp's time of day, which name the conversation when they are unique.
        """

        return found.group(1) if (found := TIME_PATTERN.fullmatch(self.stamp)) else None


@dataclass(frozen=True)
class Convos:
    """
    A microspace's live conversations, with the names an address may use for them.
    """

    items:   tuple[Convo, ...]
    aliases: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_root(cls, root: Path) -> Self:
        """
        Asks MICA (`fx-microharness --list-convos --json`), the only source of the list; a ConvoError if it cannot answer.
        """

        return cls.from_json(ask_mica(root))

    @classmethod
    def from_json(cls, text: str) -> Self:
        """
        MICA's JSON array, each item with `id`, `stamp`, `slug` (or null) and `short`; anything else is a ConvoError.
        """

        try:
            data = json.loads(text)

        except json.JSONDecodeError as error:
            raise ConvoError(f"MICA's list of conversations is not JSON: {error}") from error

        if not isinstance(data, list):
            raise ConvoError("MICA's list of conversations is not an array")

        return cls(tuple(Convo.from_item(item) for item in data))

    @property
    def stamps(self) -> list[ConversationID]:
        return [convo.stamp for convo in self.items]

    def resolve(self, text: str) -> Convo:
        return self.resolve_aliased(text)[0]

    def forwarded(self, text: str) -> str | None:
        """
        The `CODE/NAME` an alias sends the name to, when no live conversation has the name and the alias's value is an address of another microspace; else None.
        """

        target = self.aliases.get(text)

        if target is None or "/" not in target or self._find(text) is not None:
            return None

        return target

    def resolve_aliased(self, text: str) -> tuple[Convo, str | None]:
        """
        The conversation a name means, and the alias's value if it took the alias: only when no live conversation has the name, and the value is resolved once, never as an alias again.
        """

        if (found := self._find(text)) is not None:
            return found, None

        target = self.aliases.get(text)
        there  = f"there are: {', '.join(convo.short for convo in self.items)}" if self.items else "there are none"

        if target is None:
            raise ConvoError(f"no live conversation {text!r} ({there})")

        if (found := self._find(target)) is None:
            raise ConvoError(f"no live conversation {text!r} (an alias of {target!r}; {there})")

        return found, target

    def _find(self, text: str) -> Convo | None:
        """
        The one conversation a name in an address means, by the first of these rules that fits any: the full id or the stamp; the slug; the six-digit time; a prefix of the id or of the stamp (an id may hold a path, which a stamp prefix still finds).
        None if it fits none; more than one under the first rule that fits any is a ConvoError.
        """

        rules: list[Callable[[Convo], bool]] = [
            lambda convo: text in (convo.id, convo.stamp),
            lambda convo: convo.slug == text,
            lambda convo: TIME_DIGITS.fullmatch(text) is not None and convo.time == text,
            lambda convo: convo.id.startswith(text) or convo.stamp.startswith(text),
        ]

        for rule in rules:
            match [convo for convo in self.items if rule(convo)]:
                case []:      continue
                case [convo]: return convo
                case several: raise ConvoError(f"{text!r} names more than one conversation: {', '.join(convo.short for convo in several)}; give more of its name")

        return None


def ask_mica(root: Path) -> str:
    """
    MICA's JSON list of the microspace's live conversations (`fx-microharness --list-convos --json`); a ConvoError if it cannot be had.
    """

    try:
        done = subprocess.run(["fx-microharness", "--list-convos", "--json"], cwd=root, capture_output=True, text=True, timeout=ASK_TIMEOUT, check=False, stdin=subprocess.DEVNULL)

    except (OSError, subprocess.SubprocessError) as error:
        raise ConvoError(f"cannot list the conversations: fx-microharness did not answer ({error})") from error

    if done.returncode != 0:
        raise ConvoError(f"cannot list the conversations: fx-microharness exited {done.returncode}: {done.stderr.strip()}")

    return done.stdout


def split_target(text: str) -> tuple[Address, str | None]:
    """
    An address as `send` takes it: `arch`, or `arch/<conversation>`, the conversation as given, to be resolved against the microspace's own.
    The address is split at the first `/` only: a file agent's name is its file's path, so it may hold `/` and start with `.`.
    """

    code, slash, name = text.partition("/")

    if slash and AGENT_NAME_PATTERN.fullmatch(name) is None:
        raise ConvoError(f"not a conversation name: {name!r}")

    return code, name or None
