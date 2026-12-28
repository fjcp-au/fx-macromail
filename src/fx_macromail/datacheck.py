"""
`--check-data`: which of the data fx-macromail reads is not in the format this version reads. It only reads; the installer archives what it lists
(fx-agents-arch's docs/fresh-install-design.md).
"""

import json
import os

from collections.abc import Callable
from dataclasses     import dataclass, field
from pathlib         import Path
from typing          import Self

from .config     import MAIL_SECTION, MICROSPACE_FORMAT, ConfigError, LocalConfig, MicroboxConfig, config_data
from .discovery  import Walk
from .envelope   import Envelope, EnvelopeError
from .files      import is_message
from .macrospace import macrospace_root
from .microbox   import Microbox
from .routing    import key_of
from .settings   import Settings, SettingsSource, settings_values


@dataclass(frozen=True)
class Finding:
    """
    A file this version cannot read, and why.
    """

    path:   Path
    reason: str

    def to_json(self) -> str:
        return json.dumps({"path": str(self.path), "reason": self.reason}, ensure_ascii=False)


@dataclass
class Report:
    """
    What a check found: the files in the wrong format, and the paths it could not look at, which is a failure of the check, not a finding.
    """

    findings:   list[Finding] = field(default_factory=list)
    unreadable: list[Path]    = field(default_factory=list)

    @classmethod
    def of_tree(cls, root: Path, archive: bool = True) -> Self:
        """
        The user's and the macrospace's settings, and every microspace with mail the walk finds under the root; the archive only when asked, as it is the big one.
        """

        report   = cls()
        settings = report._settings(root)
        walk     = Walk.from_root(root, settings)

        report.unreadable += walk.unreadable

        for path in walk.found:
            report._microbox(Microbox(path), archive)

        return report

    @classmethod
    def of_microbox(cls, root: Path, archive: bool = True) -> Self:
        """
        The user's and the macrospace's settings, and the one microspace's configs and mail; what a command that uses only that one reads.
        """

        report = cls()
        report._settings(root)
        report._microbox(Microbox(root), archive)
        return report

    @classmethod
    def of_here(cls, start: Path) -> Self:
        """
        What `--check-data` covers from a directory: everything under the macrospace at or above it, or else under the directory itself.
        """

        return cls.of_tree(macrospace_root(start) or start)

    def _settings(self, start: Path) -> Settings:
        paths = SettingsSource.for_walk(start).paths

        for path in paths:
            self._parse(path, settings_values)

        try:
            return SettingsSource(paths).load()

        except ConfigError:
            return Settings.shipped()

    def _microbox(self, microbox: Microbox, archive: bool) -> None:
        self._parse(microbox.config_path, _config)
        self._parse(microbox.local_config_path, _local_config)

        for folder in (microbox.inbox, microbox.outbox, *((microbox.archive,) if archive else ())):
            self._messages(folder)

    def _messages(self, folder: Path) -> None:
        try:
            with os.scandir(folder) as entries:
                paths = sorted(Path(entry.path) for entry in entries if is_message(entry))

        except (FileNotFoundError, NotADirectoryError):
            return

        except OSError:
            self.unreadable.append(folder)
            return

        for path in paths:
            try:
                Envelope.from_bytes(path.read_bytes())

            except EnvelopeError as error:
                self.findings.append(Finding(path, f"not a message this version reads: {error}"))

            except OSError:
                self.unreadable.append(path)

    def _parse(self, path: Path, parse: Callable[[str], object]) -> None:
        """
        A file that is not there is not a finding: it is read only if it exists.
        """

        try:
            text = path.read_text(encoding="utf-8")

        except FileNotFoundError:
            return

        except UnicodeDecodeError as error:
            self.findings.append(Finding(path, f"not UTF-8: {error}"))
            return

        except OSError:
            self.unreadable.append(path)
            return

        try:
            parse(text)

        except ConfigError as error:
            self.findings.append(Finding(path, str(error)))


def _config(text: str) -> MicroboxConfig | None:
    """
    A config with no `[mail]` section is a microspace without mail yet, not old data: only one with a `[mail]` section must have its address.
    """

    if MAIL_SECTION not in config_data(text, MICROSPACE_FORMAT):
        return None

    return MicroboxConfig.from_toml(text)


def _local_config(text: str) -> LocalConfig:
    """
    The recipient is stored by its stamp, never by a full directory name.
    """

    config = LocalConfig.from_toml(text)

    if config.recipient is not None and key_of(config.recipient) != config.recipient:
        raise ConfigError(f"the recipient {config.recipient!r} is a full directory name, not a conversation's stamp")

    return config
