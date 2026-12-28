"""
The walk's settings, which directories it skips: from the macrospace config, layered broadest first (the user's `$(user-config)/macrospace.toml`,
its `.local` twin, then the macrospace's own `.macrospace/config.toml` and its twin), each key from the narrowest file that sets it, over the shipped defaults.
"""

import tomllib

from dataclasses import dataclass, field, replace
from fnmatch     import fnmatchcase
from pathlib     import Path
from typing      import Any, Self

from .config     import MACROSPACE_FORMAT, ConfigError, config_data, read_if_any
from .macrospace import MACROSPACE_DIR, macrospace_root
from .templates  import shipped


USER_CONFIG_DIR = Path(".config") / "fx-agents"


@dataclass(frozen=True)
class Settings:
    exclude:     tuple[str, ...]
    origin:      Path | None = field(default=None, compare=False)
    coordinator: str  | None = None

    @classmethod
    def shipped(cls) -> Self:
        return cls(_exclude(tomllib.loads(shipped_text())) or ())

    def excludes(self, name: str) -> bool:
        return any(fnmatchcase(name, pattern) for pattern in self.exclude)

    def describe(self) -> str:
        return f"exclude {', '.join(self.exclude) or 'nothing'} (from {self.origin or 'the shipped defaults'})"


@dataclass(frozen=True)
class SettingsSource:
    """
    The macrospace config files a walk's settings come from, broadest first; any of them may be missing.
    """

    paths: tuple[Path, ...]

    @classmethod
    def for_walk(cls, start: Path) -> Self:
        """
        The user's files, then those of the macrospace at or above the start, if there is one.
        """

        user  = user_config_dir()
        paths = [user / "macrospace.toml", user / "macrospace.local.toml"]

        if (macrospace := macrospace_root(start)) is not None:
            paths += [macrospace / MACROSPACE_DIR / "config.toml", macrospace / MACROSPACE_DIR / "config.local.toml"]

        return cls(tuple(paths))

    def load(self) -> Settings:
        """
        A ConfigError naming the file if one can't be used: unreadable, not TOML, not a version 2 macrospace config, or with a bad `exclude`.
        """

        settings = Settings.shipped()

        for path in self.paths:
            if (text := read_if_any(path)) is None:
                continue

            try:
                exclude, coordinator = settings_values(text)

            except ConfigError as error:
                raise ConfigError(f"{path}: {error}") from error

            if exclude is not None:
                settings = replace(settings, exclude=exclude, origin=path)

            if coordinator is not None:
                settings = replace(settings, coordinator=coordinator)

        return settings


def user_config_dir() -> Path:
    """
    `$(user-config)`, the suite's user-level config.
    """

    return Path.home() / USER_CONFIG_DIR


def settings_values(text: str) -> tuple[tuple[str, ...] | None, str | None]:
    """
    The `exclude` patterns and the `coordinator` a macrospace config file sets, each None if it doesn't; a ConfigError if the file can't be used.
    """

    data = config_data(text, MACROSPACE_FORMAT)
    return _exclude(data), _coordinator(data)


def shipped_text() -> str:
    return shipped("config.toml")


def _coordinator(data: dict[str, Any]) -> str | None:
    match data.get("coordinator"):
        case None:                 return None
        case str() as coordinator: return coordinator
        case _:                    raise ConfigError("coordinator must be a string")


def _exclude(data: dict[str, Any]) -> tuple[str, ...] | None:
    match data.get("exclude"):
        case None:
            return None

        case list() as patterns if all(isinstance(pattern, str) for pattern in patterns):
            return tuple(patterns)

        case _:
            raise ConfigError("exclude must be a list of strings")
