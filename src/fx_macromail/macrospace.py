"""
A macrospace: a folder holding `.macrospace/config.toml`, whose microboxes are found by walking it.
"""

from pathlib import Path


MACROSPACE_DIR = ".macrospace"
CONFIG_NAME    = "config.toml"


def macrospace_root(start: Path) -> Path | None:
    """
    The nearest directory at or above the start that holds a `.macrospace/` directory; one that can't be looked into is passed over.
    """

    return next((directory for directory in (start, *start.parents) if is_macrospace(directory)), None)


def is_macrospace(directory: Path) -> bool:
    return (directory / MACROSPACE_DIR).is_dir()


def config_path(root: Path) -> Path:
    return root / MACROSPACE_DIR / CONFIG_NAME
