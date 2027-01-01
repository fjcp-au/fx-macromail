"""
Making a config file from its shipped copy, or adding to an existing one each setting the shipped copy has and it lacks: the post office's and the user's alike.
"""

import logging
import re
import tomllib

from dataclasses import dataclass
from pathlib     import Path

from .config import checked, read
from .files  import link_new, replace_whole


SETTING = re.compile(r"([A-Za-z0-9_-]+)\s*=")

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ShippedSetting:
    key:   str
    line:  str
    block: str


@dataclass(frozen=True)
class Installed:
    """
    What `install` did: made the file, or added these settings to it (none when it had them all).
    """

    made:  bool
    added: list[ShippedSetting]

    def added_lines(self) -> list[str]:
        return [f"added the setting: {setting.line}" for setting in self.added]


def install(path: Path, shipped_text: str, format: str) -> Installed:
    """
    The shipped text must already have been parsed by its settings' class, so a bad shipped file never reaches the user.
    """

    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        link_new(shipped_text.encode(), path)
        logger.info("made %s", path)
        return Installed(made=True, added=[])

    return Installed(made=False, added=_upgrade(path, shipped_text, format))


def _upgrade(path: Path, shipped_text: str, format: str) -> list[ShippedSetting]:
    """
    Appends each missing setting with the comment lines just above it in the shipped file, which is flat: no tables, each value on one line.
    """

    table   = read(path, format)
    missing = [setting for setting in settings_of(shipped_text) if setting.key not in table]

    if not missing:
        return []

    current = path.read_text(encoding="utf-8")
    updated = current + ("" if current.endswith("\n") else "\n") + "".join(f"\n{setting.block}" for setting in missing)
    checked(tomllib.loads(updated), path, format)
    replace_whole(updated.encode(), path)

    for setting in missing:
        logger.info("added the setting %r to %s", setting.line, path)

    return missing


def settings_of(text: str) -> list[ShippedSetting]:
    """
    Each setting line of a flat TOML file, with its block: the comment lines just above it, then the line.
    """

    found:    list[ShippedSetting] = []
    comments: list[str]            = []

    for line in text.splitlines():
        if line.startswith("#"):
            comments.append(line)
            continue

        if match := SETTING.match(line):
            found.append(ShippedSetting(match[1], line, "".join(f"{each}\n" for each in [*comments, line])))

        comments = []

    return found
