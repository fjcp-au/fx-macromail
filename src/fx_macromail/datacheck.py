"""
`--check-data`: which of the post office's files, and the user's config, are not in the format this version reads. It only reads; the installer archives what it lists
(fx-agents-arch's docs/fresh-install-design.md).
"""

import json
import os

from collections.abc import Callable
from dataclasses     import dataclass, field
from pathlib         import Path
from typing          import Self

from .config     import ConfigError, IdentityFile, LogSettings, Registration, Settings, user_config_path
from .envelope   import Envelope, EnvelopeError
from .files      import is_message
from .mailbox    import MAIL_FOLDERS, Mailbox
from .postoffice import PostOffice
from .presence   import Presence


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
    def of_office(cls, office: PostOffice, identity: Path | None) -> Self:
        """
        The settings, every registration and presence file and every message of the post office, the identity file in use, and the user's config if there is one.
        """

        report = cls()
        report._parse(user_config_path(), LogSettings.from_path)
        report._parse(office.config_path, Settings.from_path)

        for mailbox in office.all_mailboxes():
            report._mailbox(mailbox, MAIL_FOLDERS)

        report._identity(identity)
        return report

    @classmethod
    def for_start(cls, mailbox: Mailbox) -> Self:
        """
        What a mail command reads of the caller's mailbox, checked before it starts: the settings and the identity file are parsed before this, and stop it themselves.
        The sent and archive folders are left to `--check-data`: they are the big ones, and `read` and `reply` each report an unreadable message themselves.
        """

        report = cls()
        report._mailbox(mailbox, ("inbox",))
        return report

    def _identity(self, identity: Path | None) -> None:
        if identity is not None:
            self._parse(identity, IdentityFile.from_path)

    def _mailbox(self, mailbox: Mailbox, folders: tuple[str, ...]) -> None:
        self._parse(mailbox.registration_path, Registration.from_path)
        self._parse(mailbox.presence_path, Presence.from_path)

        for name in folders:
            self._messages(mailbox.folder / name)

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

            except FileNotFoundError:
                continue  # filed away since the folder was listed

            except OSError:
                self.unreadable.append(path)

    def _parse(self, path: Path, parse: Callable[[Path], object]) -> None:
        """
        A file that is not there is not a finding; one that can't be opened is unreadable, which the readers would report as a ConfigError, so it is tried first.
        """

        try:
            path.read_bytes()

        except FileNotFoundError:
            return

        except OSError:
            self.unreadable.append(path)
            return

        try:
            parse(path)

        except ConfigError as error:
            self.findings.append(Finding(path, str(error)))
