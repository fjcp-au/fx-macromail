"""
The user's own `config.toml`, under the XDG config folder's `fx-macromail/`: made or upgraded by `init`, and read for the log settings by every command.
"""

from pathlib import Path

from .config    import USER_CONFIG, USER_FORMAT, ConfigError, LogSettings, user_config_path
from .install   import install
from .templates import shipped


def log_settings() -> LogSettings:
    """
    Every command but `init`, `doctor` and `--check-data` refuses to start without the file.
    """

    if not (path := user_config_path()).is_file():
        raise ConfigError(f"no user config {path}: run `macromail init` to make it")

    return LogSettings.from_path(path)


def shipped_log_settings() -> LogSettings:
    """
    For what runs before the user's file may exist (`init`) or where it may be bad (`doctor`, `--check-data`).
    """

    return LogSettings.from_text(shipped(USER_CONFIG), Path("shipped", USER_CONFIG))


def init_user_config() -> list[str]:
    """
    Makes the file, or adds each setting the shipped one has and it lacks; returns what it did, a line each.
    """

    shipped_log_settings()
    path      = user_config_path()
    installed = install(path, shipped(USER_CONFIG), USER_FORMAT)

    if installed.made:
        return [f"made the user config {path}"]

    return installed.added_lines() or [f"{path} already has every setting"]
