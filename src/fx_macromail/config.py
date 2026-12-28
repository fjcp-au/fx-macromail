"""
A microspace's mail settings, the `[mail]` sections of its config: `.microspace/config.toml`, tracked, holds its address;
`.microspace/config.local.toml`, untracked, holds what is true only in this checkout: the conversation new mail goes to.
"""

import re
import tomllib

from collections.abc import Iterable
from dataclasses     import dataclass, replace
from pathlib         import Path
from typing          import Any, Self

from .templates import render, shipped


type Address        = str
type ConversationID = str

ADDRESS_PATTERN      = re.compile(r"[a-z0-9]+")
ADDRESS_RULE         = "lowercase letters and digits only"
NOT_ADDRESS          = re.compile(r"[^a-z0-9]+")
CONVERSATION_PATTERN = re.compile(r'[^\s"\\/.\x00-\x1f\x7f][^\s"\\/\x00-\x1f\x7f]*')
AGENT_NAME_PATTERN   = re.compile(r'[^\s"\\\x00-\x1f\x7f][^\s"\\\x00-\x1f\x7f]*')
CONVERSATION_RULE    = "a conversation's directory name: no spaces, quotes, slashes or backslashes, and no leading dot"

MICROSPACE_FORMAT = "fx-microspace-config"
MACROSPACE_FORMAT = "fx-macrospace-config"
CONFIG_VERSION    = 2
MAIL_SECTION      = "mail"


class ConfigError(Exception): ...  # pragma: no branch


class NoAddressError(ConfigError): ...  # pragma: no branch


@dataclass(frozen=True)
class MicroboxConfig:
    address: Address

    def __post_init__(self) -> None:
        if not is_valid_address(self.address):
            raise ConfigError(f"invalid address {self.address!r}: it must be {ADDRESS_RULE}")

    @classmethod
    def from_toml(cls, text: str) -> Self:
        match value := mail_section(config_data(text, MICROSPACE_FORMAT)).get("address"):
            case None:
                raise ConfigError(f"no address in [{MAIL_SECTION}]")

            case str() as address:
                return cls(address)

            case _:
                raise ConfigError(f"the address must be a string, not {type(value).__name__}")

    @classmethod
    def from_path(cls, path: Path) -> Self:
        try:
            return cls.from_toml(_read(path))

        except FileNotFoundError as error:
            raise ConfigError(f"unreadable: {error}") from error

    def to_section(self) -> str:
        """
        The address is validated first, so it needs no TOML escaping.
        """

        return render(shipped("microspace", "mail.toml"), address=self.address)


@dataclass(frozen=True)
class LocalConfig:
    """
    Conversations exist only in one checkout on one machine, so the recipient is never tracked. No file, or no `[mail]` in it, means no recipient.
    `nominated` tells a recipient the human nominated from one followed automatically; absent, it is followed.
    """

    recipient: ConversationID | None = None
    nominated: bool                  = False

    def __post_init__(self) -> None:
        if self.recipient is not None:
            conversation_id(self.recipient, "recipient")

    @classmethod
    def from_toml(cls, text: str) -> Self:
        mail = mail_section(config_data(text, MICROSPACE_FORMAT))
        return cls(_recipient(mail), _nominated(mail))

    @classmethod
    def from_path(cls, path: Path) -> Self:
        try:
            return cls.from_toml(_read(path))

        except FileNotFoundError:
            return cls()

    def to_section(self) -> str:
        """
        The `[mail]` section, or nothing with no recipient.
        """

        if self.recipient is None:
            return ""

        return render(shipped("microspace", "mail.local.toml"), recipient=self.recipient, nominated="true" if self.nominated else "false")


@dataclass(frozen=True)
class MailSettings:
    """
    The address one config file sets, or the files of the microspace-kind chain together, and the file it came from; None where no file sets it.
    Only the address and the alias table are read over the chain, the narrowest file that sets each winning it whole: the recipient and whether it was nominated are the microspace's own, in `config.local.toml` alone.
    """

    address: Address | None = None
    source:  Path    | None = None
    aliases: dict[str, str] | None = None

    @classmethod
    def from_toml(cls, text: str, source: Path | None = None) -> Self:
        section = mail_section(config_data(text, MICROSPACE_FORMAT))
        address = _address(section)
        return cls(address, source if address is not None else None, _aliases(section))

    @classmethod
    def from_paths(cls, paths: Iterable[Path]) -> Self:
        """
        The files broadest first, the address and the alias table each from the narrowest file that sets it; a file that is not there sets nothing, and one that can't be used is a ConfigError naming it.
        """

        settings = cls()

        for path in paths:
            if (text := read_if_any(path)) is None:
                continue

            try:
                settings = settings.over(cls.from_toml(text, path))

            except ConfigError as error:
                raise ConfigError(f"{path}: {error}") from error

        return settings

    def over(self, narrower: Self) -> Self:
        return replace(self, **{name: value for name, value in vars(narrower).items() if value is not None})


def config_data(text: str, format: str) -> dict[str, Any]:
    """
    A config file's data, refused unless it says it is the format at the current version.
    """

    data = _toml(text)
    check_format(data, format)
    return data


def check_format(data: dict[str, Any], format: str) -> None:
    found, version = data.get("format"), data.get("version")

    if found != format or type(version) is not int or version != CONFIG_VERSION:
        raise ConfigError(f'not a version {CONFIG_VERSION} {format} file: it needs format = "{format}" and version = {CONFIG_VERSION}, not {found!r} and {version!r}')


def mail_section(data: dict[str, Any]) -> dict[str, Any]:
    match data.get(MAIL_SECTION, {}):
        case dict() as mail: return mail
        case _:              raise ConfigError(f"{MAIL_SECTION} must be a table, [{MAIL_SECTION}]")


def _toml(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)

    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"invalid TOML: {error}") from error


def _read(path: Path) -> str:
    """
    A missing file is a FileNotFoundError, for the caller to judge; any other failure is a ConfigError.
    """

    try:
        return path.read_text(encoding="utf-8")

    except FileNotFoundError:
        raise

    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"unreadable: {error}") from error


def read_if_any(path: Path) -> str | None:
    """
    The file's text, or None if there is no file; any other failure is a ConfigError naming it.
    """

    try:
        return _read(path)

    except FileNotFoundError:
        return None

    except ConfigError as error:
        raise ConfigError(f"{path}: {error}") from error


def _recipient(data: dict[str, Any]) -> ConversationID | None:
    match data.get("recipient"):
        case None:               return None
        case str() as recipient: return conversation_id(recipient, "recipient")
        case other:              raise ConfigError(f"the recipient must be a string, not {type(other).__name__}")


def _address(data: dict[str, Any]) -> Address | None:
    match data.get("address"):
        case None:           return None
        case str() as value: return MicroboxConfig(value).address
        case other:          raise ConfigError(f"the address must be a string, not {type(other).__name__}")


def _aliases(data: dict[str, Any]) -> dict[str, str] | None:
    """
    The `[mail.aliases]` table: other names an agent of this microspace answers to in an address; each name an agent name, and each value an agent name or `CODE/NAME`, an agent of another microspace.
    """

    match data.get("aliases"):
        case None:
            return None

        case dict() as table:
            for name, value in table.items():
                if not isinstance(value, str):
                    raise ConfigError(f"the alias {name!r} must be an agent name, not {type(value).__name__}")

                for text in (name, value):
                    if AGENT_NAME_PATTERN.fullmatch(text) is None:
                        raise ConfigError(f"invalid alias name {text!r}: no spaces, quotes or backslashes")

            return dict(table)

        case other:
            raise ConfigError(f"aliases must be a table, [{MAIL_SECTION}.aliases], not {type(other).__name__}")


def _nominated(data: dict[str, Any]) -> bool:
    match data.get("nominated", False):
        case bool() as nominated: return nominated
        case other:               raise ConfigError(f"nominated must be true or false, not {type(other).__name__}")


def is_valid_address(text: str) -> bool:
    return ADDRESS_PATTERN.fullmatch(text) is not None


def conversation_id(text: str, what: str = "conversation id") -> ConversationID:
    if CONVERSATION_PATTERN.fullmatch(text) is None:
        raise ConfigError(f"invalid {what} {text!r}: it must be {CONVERSATION_RULE}")

    return text


def code_address(text: str) -> Address:
    """
    An address given explicitly: lowercased, then letters and digits only.
    """

    if not is_valid_address(address := text.lower()):
        raise ConfigError(f"invalid address {text!r}: it must be letters and digits only")

    return address


def slugify(text: str) -> Address:
    """
    Lowercases the text and drops everything but letters and digits.
    """

    return NOT_ADDRESS.sub("", text.lower())
