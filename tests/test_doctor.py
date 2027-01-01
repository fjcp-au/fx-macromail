"""
The doctor: a sound post office, then each thing it reports, from the user's config and the settings to the identity file in use.
"""

from datetime import UTC, datetime
from pathlib  import Path

import pytest

from fx_macromail.config     import Registration, user_config_path
from fx_macromail.doctor     import Doctor, Finding, Level
from fx_macromail.identity   import Identity
from fx_macromail.mail       import Mail
from fx_macromail.mailbox    import alias
from fx_macromail.postoffice import PostOffice

from test_mail import HELLO, mail_of


REGISTERED = datetime(2026, 11, 9, tzinfo=UTC)


@pytest.fixture
def me(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/me")


def examined(office: PostOffice, identity: Path | None = None) -> list[Finding]:
    return [*Doctor(office, identity).examine()]


def of_level(findings: list[Finding], level: Level) -> list[str]:
    return [finding.message for finding in findings if finding.level is level]


def registered(office: PostOffice, address: str, alias_of: str | None) -> None:
    mailbox = office.mailbox(address)
    mailbox.folder.mkdir(parents=True)
    mailbox.registration_path.write_text(Registration(address, REGISTERED, alias_of).to_text(), encoding="utf-8")


def test_a_finding_is_a_labelled_line() -> None:
    assert Finding.warning("look").to_line() == "warning: look"
    assert Finding.error("bad").to_line()    == "error:   bad"
    assert Finding.ok("fine").to_line()      == "ok:      fine"


class TestSound:
    def test_a_sound_post_office_is_all_ok(self, office: PostOffice, me: Mail, tmp_path: Path) -> None:
        alias(office.mailboxes, "fx/boss", me.mailbox)
        mail_of(office, tmp_path, "fx/you").send("fx/boss", HELLO)

        findings = examined(office)

        assert of_level(findings, Level.OK) == [
            f"{user_config_path()}: every setting is there",
            f"{office.config_path}: every setting is there",
            "fx/boss: an alias of fx/me",
            "fx/me: registered, with its folders and mail in order",
            "fx/you: registered, with its folders and mail in order",
            "no identity file is in use",
        ]
        assert len(findings) == 6

    def test_a_folder_that_is_no_post_office_is_the_only_finding(self, tmp_path: Path) -> None:
        office = PostOffice.locate(tmp_path / "none", None)
        assert of_level(examined(office), Level.ERROR) == [f"{office.root} is not a post office: run `macromail init` to make one"]


class TestUserConfig:
    def test_no_user_config_is_an_error_naming_init(self, office: PostOffice) -> None:
        user_config_path().unlink()
        assert of_level(examined(office), Level.ERROR) == [f"no user config {user_config_path()}: run `macromail init` to make it"]

    def test_a_bad_user_setting_is_an_error(self, office: PostOffice) -> None:
        user_config_path().write_text(user_config_path().read_text(encoding="utf-8").replace("log-keep-days = 30", "log-keep-days = 0"), encoding="utf-8")
        assert of_level(examined(office), Level.ERROR) == [f"{user_config_path()}: 'log-keep-days' must be more than 0"]


class TestSettingsAndMailboxes:
    def test_a_missing_setting_is_an_error(self, office: PostOffice) -> None:
        text = office.config_path.read_text(encoding="utf-8")
        office.config_path.write_text("\n".join(line for line in text.splitlines() if not line.startswith("thread-limit")), encoding="utf-8")

        assert of_level(examined(office), Level.ERROR) == [f"{office.config_path}: the setting 'thread-limit' is missing"]

    def test_a_missing_config_file_is_an_error(self, office: PostOffice) -> None:
        office.config_path.unlink()
        assert of_level(examined(office), Level.ERROR) == [f"{office.root} is not a post office: run `macromail init` to make one"]

    def test_a_bad_or_misplaced_registration_is_an_error(self, office: PostOffice, me: Mail) -> None:
        registered(office, "fx/you", None)
        office.mailbox("fx/you").registration_path.write_text(Registration("fx/me", REGISTERED).to_text(), encoding="utf-8")
        me.mailbox.registration_path.write_text("not toml [", encoding="utf-8")

        errors = of_level(examined(office), Level.ERROR)

        assert errors[0].startswith(f"{me.mailbox.registration_path}: can't be read:")
        assert errors[1] == f"{office.mailbox('fx/you').registration_path} registers fx/me, not fx/you"

    def test_an_alias_of_an_alias_or_of_no_one_is_an_error(self, office: PostOffice, me: Mail) -> None:
        alias(office.mailboxes, "fx/boss", me.mailbox)
        registered(office, "fx/chain", "fx/boss")
        registered(office, "fx/ghost", "fx/nobody")

        assert of_level(examined(office), Level.ERROR) == [
            "fx/chain is an alias of fx/boss, which is an alias too, so mail for it can't be delivered",
            "fx/ghost is an alias of fx/nobody, which can't be used: fx/nobody is not a registered address",
        ]

    def test_a_missing_or_unwritable_mail_folder_is_an_error(self, me: Mail, office: PostOffice) -> None:
        me.mailbox.archive.rmdir()
        me.mailbox.sent.chmod(0o500)

        try:
            errors = of_level(examined(office), Level.ERROR)

        finally:
            me.mailbox.sent.chmod(0o700)

        assert errors == [f"{me.mailbox.sent}/ can't be listed or written, so fx/me can't get, read or file mail", f"{me.mailbox.archive}/ is missing, so fx/me can't get or file mail"]

    def test_a_folder_that_cant_be_listed_is_reported_once(self, me: Mail, office: PostOffice) -> None:
        me.mailbox.inbox.chmod(0o000)

        try:
            findings = examined(office)

        finally:
            me.mailbox.inbox.chmod(0o700)

        assert of_level(findings, Level.ERROR) == [f"{me.mailbox.inbox}/ can't be listed or written, so fx/me can't get, read or file mail"]

    def test_a_folder_that_can_be_written_but_not_listed_is_an_error(self, me: Mail, office: PostOffice) -> None:
        me.mailbox.inbox.chmod(0o300)

        try:
            findings = examined(office)

        finally:
            me.mailbox.inbox.chmod(0o700)

        assert of_level(findings, Level.ERROR) == [f"{me.mailbox.inbox}/ can't be listed or written, so fx/me can't get, read or file mail"]


class TestContents:
    def test_a_presence_file_in_another_format_is_an_error_since_the_mail_commands_refuse_it(self, me: Mail, office: PostOffice) -> None:
        me.mailbox.presence_path.write_text("state = 1\n", encoding="utf-8")

        [error] = of_level(examined(office), Level.ERROR)

        assert error.startswith(f"{me.mailbox.presence_path}: its format is None")
        assert error.endswith(": the mail commands refuse to start for fx/me until it is set again")

    def test_a_presence_file_that_cant_be_opened_is_a_warning(self, me: Mail, office: PostOffice) -> None:
        me.mailbox.presence_path.write_text("state = 1\n", encoding="utf-8")
        me.mailbox.presence_path.chmod(0o000)

        try:
            findings = examined(office)

        finally:
            me.mailbox.presence_path.chmod(0o600)

        [warning] = of_level(findings, Level.WARNING)
        assert warning.startswith(f"{me.mailbox.presence_path} can't be read (")
        assert warning.endswith("): fx/me's presence isn't known")
        assert of_level(findings, Level.ERROR) == []

    def test_a_message_that_cant_be_read_is_an_error(self, me: Mail, office: PostOffice) -> None:
        (bad := me.mailbox.inbox / "bad.md").write_bytes(b"\xff")
        assert of_level(examined(office), Level.ERROR) == [f"{bad} can't be read: not UTF-8: 'utf-8' codec can't decode byte 0xff in position 0: invalid start byte"]

    def test_a_message_filed_away_while_it_looks_is_no_finding(self, me: Mail, office: PostOffice, monkeypatch: pytest.MonkeyPatch) -> None:
        (gone := me.mailbox.inbox / "gone.md").write_text("x", encoding="utf-8")
        read_bytes = Path.read_bytes

        def filed_away(path: Path) -> bytes:
            if path == gone:
                raise FileNotFoundError(path)

            return read_bytes(path)

        monkeypatch.setattr(Path, "read_bytes", filed_away)

        assert of_level(examined(office), Level.ERROR) == []

    def test_part_files_are_warned_of_wherever_they_are(self, me: Mail, office: PostOffice) -> None:
        parts = [office.root / ".config.toml.1.part", me.mailbox.folder / ".mailbox.toml.2.part", me.mailbox.inbox / ".x.md.3.part"]

        for part in parts:
            part.write_text("", encoding="utf-8")

        (me.mailbox.sent / ".hidden.md").write_text("", encoding="utf-8")

        assert of_level(examined(office), Level.WARNING) == [f"{part} is left from an interrupted write, or a write is in progress; if it stays, it can be removed" for part in parts]


class TestStrays:
    def test_each_kind_of_stray_is_a_warning_and_mailboxes_in_mailboxes_are_not(self, office: PostOffice, me: Mail, tmp_path: Path) -> None:
        registered(office, "fx/me/sub", None)
        (office.mailboxes / "fx" / "empty" / "deeper").mkdir(parents=True)
        (office.mailboxes / "Bad").mkdir()
        (office.mailboxes / "inbox").mkdir()
        (office.mailboxes / "fx" / "link").symlink_to(tmp_path)
        (office.mailboxes / "fx" / "linked").mkdir()
        (office.mailboxes / "fx" / "linked" / "mailbox.toml").symlink_to(me.mailbox.registration_path)

        assert of_level(examined(office), Level.WARNING) == [
            f"{office.mailboxes / 'Bad'} is a stray: 'Bad' can't be part of an address",
            f"{office.mailboxes / 'inbox'} is a stray: 'inbox' is reserved for a mailbox's mail, and {office.mailboxes} is no mailbox",
            f"{office.mailboxes / 'fx' / 'empty'} is a stray: no mailbox is in it",
            f"{office.mailboxes / 'fx' / 'link'} is a symbolic link, which no mailbox may be",
            f"{office.mailboxes / 'fx' / 'linked' / 'mailbox.toml'} is a symbolic link, which no registration may be, so {office.mailboxes / 'fx' / 'linked'} is no mailbox",
        ]


class TestIdentity:
    def test_an_identity_naming_a_registered_address_is_ok(self, me: Mail, office: PostOffice, tmp_path: Path) -> None:
        path = tmp_path / "ids" / "fx-me" / ".macromail"
        assert of_level(examined(office, path), Level.OK)[-1] == f"the identity file {path}: fx/me"

    def test_an_identity_for_another_post_office_is_a_warning(self, me: Mail, office: PostOffice, tmp_path: Path) -> None:
        Identity(path := tmp_path / "elsewhere", "fx/me", tmp_path / "other").write_new()
        assert of_level(examined(office, path), Level.WARNING) == [f"the identity file {path} names the post office {tmp_path / 'other'}, not {office.root}"]

    def test_an_identity_naming_no_one_or_unreadable_is_an_error(self, office: PostOffice, tmp_path: Path) -> None:
        Identity(nobody := tmp_path / "nobody", "fx/nobody").write_new()
        (broken := tmp_path / "broken").write_text("not toml [", encoding="utf-8")

        assert of_level(examined(office, nobody), Level.ERROR) == [f"the identity file {nobody} can't be used: fx/nobody is not a registered address"]
        assert of_level(examined(office, broken), Level.ERROR)[0].startswith(f"the identity file {broken} can't be used: {broken}: can't be read:")

