"""
The data check: files in another format are findings, files it can't open are a failed check, and the start-up check reads only the caller's inbox.
"""

import json

from pathlib import Path

import pytest

from fx_macromail.config     import user_config_path
from fx_macromail.datacheck  import Finding, Report
from fx_macromail.mail       import Mail
from fx_macromail.postoffice import PostOffice

from test_mail import HELLO, mail_of


OLD = 'format = "old"\nversion = 1\n'


@pytest.fixture
def me(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/me")


@pytest.fixture
def you(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/you")


def paths(report: Report) -> list[Path]:
    return [finding.path for finding in report.findings]


def test_a_finding_is_a_json_line() -> None:
    assert json.loads(Finding(Path("/x"), "why").to_json()) == {"path": "/x", "reason": "why"}


class TestOfOffice:
    def test_a_sound_post_office_has_no_findings(self, office: PostOffice, me: Mail, you: Mail, tmp_path: Path) -> None:
        me.send("fx/you", HELLO)
        assert Report.of_office(office, tmp_path / "ids" / "fx-me" / ".macromail") == Report()

    def test_each_file_in_another_format_is_a_finding(self, office: PostOffice, me: Mail, you: Mail, tmp_path: Path) -> None:
        sent = me.send("fx/you", HELLO)

        for path in (user_config_path(), office.config_path, you.mailbox.registration_path, you.mailbox.presence_path, identity := tmp_path / "identity"):
            path.write_text(OLD, encoding="utf-8")

        (me.mailbox.sent / f"{sent.id}.md").write_text("no envelope\n", encoding="utf-8")
        report = Report.of_office(office, identity)

        assert paths(report) == [user_config_path(), office.config_path, me.mailbox.sent / f"{sent.id}.md", you.mailbox.registration_path, you.mailbox.presence_path, identity]
        assert report.findings[2].reason.startswith("not a message this version reads: ")
        assert report.unreadable == []

    def test_what_cant_be_opened_is_unreadable_and_what_isnt_there_is_skipped(self, office: PostOffice, me: Mail, you: Mail) -> None:
        sent    = me.send("fx/you", HELLO)
        message = you.mailbox.inbox / f"{sent.id}.md"
        you.mailbox.archive.rmdir()

        for path in (message, me.mailbox.registration_path, me.mailbox.archive):
            path.chmod(0o000)

        try:
            report = Report.of_office(office, None)

        finally:
            for path in (message, me.mailbox.registration_path, me.mailbox.archive):
                path.chmod(0o700)

        assert report == Report(unreadable=[me.mailbox.registration_path, me.mailbox.archive, message])

    def test_a_message_filed_away_during_the_check_is_skipped(self, office: PostOffice, me: Mail, you: Mail, monkeypatch: pytest.MonkeyPatch) -> None:
        sent       = me.send("fx/you", HELLO)
        gone       = you.mailbox.inbox / f"{sent.id}.md"
        read_bytes = Path.read_bytes

        def filed_away(path: Path) -> bytes:
            if path == gone:
                raise FileNotFoundError(path)

            return read_bytes(path)

        monkeypatch.setattr(Path, "read_bytes", filed_away)

        assert Report.of_office(office, None) == Report()

    def test_no_post_office_and_no_user_config_have_nothing_to_find(self, tmp_path: Path) -> None:
        user_config_path().unlink()
        assert Report.of_office(PostOffice.locate(tmp_path / "none", None), tmp_path / "missing") == Report()


class TestForStart:
    def test_only_the_callers_files_and_inbox_are_read(self, office: PostOffice, me: Mail, you: Mail) -> None:
        sent = me.send("fx/you", HELLO)
        (you.mailbox.inbox / f"{sent.id}.md").write_text("no envelope\n", encoding="utf-8")
        (me.mailbox.sent / f"{sent.id}.md").write_text("no envelope\n", encoding="utf-8")
        you.mailbox.presence_path.write_text(OLD, encoding="utf-8")

        assert Report.for_start(me.mailbox) == Report()
        assert paths(Report.for_start(you.mailbox)) == [you.mailbox.presence_path, you.mailbox.inbox / f"{sent.id}.md"]

    def test_an_inbox_that_is_not_a_folder_is_left_to_the_command(self, me: Mail) -> None:
        me.mailbox.inbox.rmdir()
        me.mailbox.inbox.write_text("", encoding="utf-8")

        assert Report.for_start(me.mailbox) == Report()
