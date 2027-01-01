"""
The TOML files macromail owns: the post office's settings, the user's log settings, a mailbox's registration and the identity file, and the helpers `presence.py` reads its file with.
"""

import json
import os
import tomllib

from dataclasses import dataclass
from datetime    import datetime
from pathlib     import Path
from typing      import Any, Self

from .address import Address, AddressError, validate
from .log     import LEVELS, PROGRAM, Days


type Seconds = float
type Count   = int

VERSION           = 1
POSTOFFICE_FORMAT = "fx-macromail-postoffice"
MAILBOX_FORMAT    = "fx-macromail-mailbox"
IDENTITY_FORMAT   = "fx-macromail-identity"
USER_FORMAT       = "fx-macromail-user"
CONFIG            = "config.toml"
USER_CONFIG       = "user-config.toml"


class ConfigError(Exception): ...  # pragma: no branch


def read(path: Path, format: str) -> dict[str, Any]:
    """
    The file's table, once its `format` and `version` are this version's; anything else is a ConfigError naming the file.
    """

    try:
        table = tomllib.loads(path.read_text(encoding="utf-8"))

    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"{path}: can't be read: {error}") from error

    return checked(table, path, format)


def checked(table: dict[str, Any], source: Path, format: str) -> dict[str, Any]:
    if table.get("format") != format:
        raise ConfigError(f"{source}: its format is {table.get('format')!r}, not {format!r}")

    if table.get("version") != VERSION:
        raise ConfigError(f"{source}: its version is {table.get('version')!r}, not {VERSION}")

    return table


def required[T](table: dict[str, Any], key: str, kind: type[T], source: Path) -> T:
    if key not in table:
        raise ConfigError(f"{source}: the setting {key!r} is missing")

    if not isinstance(value := table[key], kind) or isinstance(value, bool):
        raise ConfigError(f"{source}: {key!r} is not {_kind_name(kind)}")

    return value


def seconds(table: dict[str, Any], key: str, source: Path) -> Seconds:
    if key not in table:
        raise ConfigError(f"{source}: the setting {key!r} is missing")

    if not isinstance(value := table[key], int | float) or isinstance(value, bool):
        raise ConfigError(f"{source}: {key!r} is not a number")

    return float(value)


def optional[T](table: dict[str, Any], key: str, kind: type[T], source: Path) -> T | None:
    return required(table, key, kind, source) if key in table else None


def address_in(table: dict[str, Any], key: str, source: Path) -> Address:
    try:
        return validate(required(table, key, str, source))

    except AddressError as error:
        raise ConfigError(f"{source}: {key!r}: {error}") from error


def positive[N: (int, float)](value: N, key: str, source: Path) -> N:
    if value <= 0:
        raise ConfigError(f"{source}: {key!r} must be more than 0")

    return value


def toml_value(value: str | int | datetime) -> str:
    match value:
        case str():      return json.dumps(value, ensure_ascii=False)
        case datetime(): return value.isoformat(timespec="seconds")
        case _:          return str(value)


def toml_lines(pairs: dict[str, str | int | datetime | None]) -> str:
    present = {key: value for key, value in pairs.items() if value is not None}
    width   = max(len(key) for key in present)
    return "".join(f"{key:<{width}} = {toml_value(value)}\n" for key, value in present.items())


def _kind_name(kind: type) -> str:
    return {str: "a string", int: "a whole number", datetime: "a date-time with offset"}[kind]


@dataclass(frozen=True)
class Settings:
    thread_limit:   Count
    watch_interval: Seconds
    watch_timeout:  Seconds
    deadline:       Seconds

    @classmethod
    def from_path(cls, path: Path) -> Self:
        return cls.from_table(read(path, POSTOFFICE_FORMAT), path)

    @classmethod
    def from_text(cls, text: str, source: Path) -> Self:
        return cls.from_table(checked(tomllib.loads(text), source, POSTOFFICE_FORMAT), source)

    @classmethod
    def from_table(cls, table: dict[str, Any], source: Path) -> Self:
        return cls(
            thread_limit   = positive(required(table, "thread-limit", int, source), "thread-limit",   source),
            watch_interval = positive(seconds(table,  "watch-interval",     source), "watch-interval", source),
            watch_timeout  = positive(seconds(table,  "watch-timeout",      source), "watch-timeout",  source),
            deadline       = positive(seconds(table,  "deadline",           source), "deadline",       source),
        )


@dataclass(frozen=True)
class LogSettings:
    """
    The user's log settings, from their own `config.toml`: there is one log folder per user, whatever post office a command uses.
    Log files from `keep_since` on are kept whatever their age; with none, only `keep_days` counts.
    """

    level:      str
    keep_days:  Days
    keep_since: datetime | None

    @classmethod
    def from_path(cls, path: Path) -> Self:
        return cls.from_table(read(path, USER_FORMAT), path)

    @classmethod
    def from_text(cls, text: str, source: Path) -> Self:
        return cls.from_table(checked(tomllib.loads(text), source, USER_FORMAT), source)

    @classmethod
    def from_table(cls, table: dict[str, Any], source: Path) -> Self:
        level = required(table, "log-level", str, source)

        if level not in LEVELS:
            raise ConfigError(f"{source}: 'log-level' is {level!r}, not one of {', '.join(LEVELS)}")

        since = optional(table, "log-keep-since", datetime, source)

        return cls(
            level      = level,
            keep_days  = positive(required(table, "log-keep-days", int, source), "log-keep-days", source),
            keep_since = None if since is None else aware(since, "log-keep-since", source),
        )


def user_config_path() -> Path:
    """
    `config.toml` in the XDG config folder's `fx-macromail/` (`PROGRAM`); a relative XDG_CONFIG_HOME is ignored, as the XDG spec says.
    """

    config = os.environ.get("XDG_CONFIG_HOME", "")
    base   = Path(config) if Path(config).is_absolute() else Path.home() / ".config"
    return base / PROGRAM / CONFIG


@dataclass(frozen=True)
class Registration:
    address:    Address
    registered: datetime
    alias_of:   Address | None = None

    @classmethod
    def from_path(cls, path: Path) -> Self:
        table = read(path, MAILBOX_FORMAT)

        return cls(
            address    = address_in(table, "address", path),
            registered = aware(required(table, "registered", datetime, path), "registered", path),
            alias_of   = address_in(table, "alias-of", path) if "alias-of" in table else None,
        )

    def to_text(self) -> str:
        return toml_lines({"format": MAILBOX_FORMAT, "version": VERSION, "address": self.address, "registered": self.registered, "alias-of": self.alias_of})


@dataclass(frozen=True)
class IdentityFile:
    address:     Address
    post_office: Path | None = None

    @classmethod
    def from_path(cls, path: Path) -> Self:
        table  = read(path, IDENTITY_FORMAT)
        office = optional(table, "post-office", str, path)

        if office is not None and not Path(office).is_absolute():
            raise ConfigError(f"{path}: 'post-office' is not an absolute path")

        return cls(address=address_in(table, "address", path), post_office=None if office is None else Path(office))

    def to_text(self) -> str:
        return toml_lines({"format": IDENTITY_FORMAT, "version": VERSION, "address": self.address, "post-office": None if self.post_office is None else str(self.post_office)})


def aware(value: datetime, key: str, source: Path) -> datetime:
    if value.tzinfo is None:
        raise ConfigError(f"{source}: {key!r} has no offset")

    return value
