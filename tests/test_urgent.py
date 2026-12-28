import io
import sys

from datetime import UTC, datetime, timedelta
from pathlib  import Path

import pytest

from conftest import MACROSPACE_HEADER, Spaces, envelope_text, make_macrospace

from fx_macromail.__main__ import main
from fx_macromail.envelope  import Envelope
from fx_macromail.mail      import Mail, MailError, message_text

NOON = datetime(2026, 11, 22, 12, 0, 0, tzinfo=UTC)
ONE  = "2026-11-06-130102+1100"
TWO  = "2026-11-06-140203+1100"


def urgent_text(extra: str = "") -> str:
    return envelope_text("macs", "mica").replace("---\n\n", f"urgent: true\n{extra}---\n\n")


def mail_for(spaces: Spaces, conversation: str | None = ONE) -> Mail:
    return Mail.from_root(spaces.new("mica", "mica").root, conversation)


def sent(mail: Mail, to: str, minutes: float, urgent: bool = True) -> bool:
    id = mail.send(to, "# Stop\n", now=NOON + timedelta(minutes=minutes), urgent=urgent)
    return mail.is_urgent(id)


def test_the_envelope_reads_urgent() -> None:
    assert Envelope.from_text(urgent_text()).urgent
    assert not Envelope.from_text(envelope_text("macs", "mica")).urgent
    assert not Envelope.from_text(urgent_text().replace("urgent: true", "urgent: no")).urgent


def test_a_copy_is_never_urgent() -> None:
    assert not Envelope.from_text(urgent_text("copy-of: macs\n")).urgent


def test_message_text_writes_urgent_unless_it_is_a_copy() -> None:
    assert "urgent:  true\n" in message_text("mica", "macs", NOON, "# Hi\n", urgent=True)
    assert "urgent" not in message_text("mica", "macs", NOON, "# Hi\n")
    assert "urgent" not in message_text("mica", "arch", NOON, "# Hi\n", copy_of="macs", urgent=True)


def test_send_urgent_marks_the_message_and_not_its_copies(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    make_macrospace(spaces.directory).write_text(f'{MACROSPACE_HEADER}coordinator = "arch"\n', encoding="utf-8")
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    spaces.new("arch", "arch")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Stop\n"))

    assert main(["send", "-b", mica.path, "-a", "macs", "--urgent"]) == 0

    captured = capsys.readouterr()
    names    = mica.names(mica.microbox.outbox)
    direct   = next(name for name in names if name.endswith("-mica-macs.md"))
    copy     = next(name for name in names if name.endswith("-mica-arch.md"))

    assert "urgent limit" not in captured.err
    assert "urgent:  true" in (mica.microbox.outbox / direct).read_text(encoding="utf-8")
    assert "urgent" not in (mica.microbox.outbox / copy).read_text(encoding="utf-8")


def test_a_fourth_urgent_message_in_ten_minutes_goes_as_normal_mail_and_says_so(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")

    for text in ("# One\n", "# Two\n", "# Three\n", "# Four\n"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(text))
        assert main(["send", "-b", mica.path, "-a", "macs", "-u"]) == 0

    captured = capsys.readouterr()
    marked   = [name for name in mica.names(mica.microbox.outbox) if "urgent:  true" in (mica.microbox.outbox / name).read_text(encoding="utf-8")]

    assert captured.err.endswith("urgent limit reached: sent as normal mail\n") and captured.err.count("urgent limit") == 1
    assert len(captured.out.split()) == 4
    assert len(marked) == 3


def test_reply_urgent_goes_through_the_same_limit(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    (mica.microbox.inbox / "20261106000001-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    for text in ("# One\n", "# Two\n", "# Three\n", "# Four\n"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(text))
        assert main(["reply", "-b", mica.path, "-m", "20261106000001-macs-mica", "-u"]) == 0

    assert capsys.readouterr().err.endswith("urgent limit reached: sent as normal mail\n")


def test_three_urgent_messages_per_recipient_in_ten_minutes(spaces: Spaces) -> None:
    mail = mail_for(spaces)

    assert [sent(mail, "macs", 0), sent(mail, "macs", 1), sent(mail, "macs", 2)] == [True] * 3
    assert not sent(mail, "macs", 9)
    assert sent(mail, "arch", 9)
    assert sent(mail, "macs", 11)
    assert not sent(mail, "macs", 11)


def write_record(home: Path, text: str) -> None:
    record = home / ".local" / "state" / "fx-agents" / "red-alert.toml"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(text, encoding="utf-8")


def fourth_is_urgent(spaces: Spaces) -> bool:
    mail = mail_for(spaces)
    assert [sent(mail, "macs", 0), sent(mail, "macs", 1), sent(mail, "macs", 2)] == [True] * 3
    return sent(mail, "macs", 3)


RECORD = 'topic = "fix mail"\nstarted = 2026-12-15T22:00:00+08:00\nby = "mica"\n'


def test_a_red_alert_lifts_the_urgent_limit(spaces: Spaces, account_home: Path) -> None:
    write_record(account_home, RECORD)

    assert fourth_is_urgent(spaces)


def test_with_no_record_the_limit_stays(spaces: Spaces) -> None:
    assert not fourth_is_urgent(spaces)


@pytest.mark.parametrize("text", ["not [ toml", "", 'topic = ""\n', 'topic = "  "\n', "topic = 5\n", 'by = "mica"\n'])
def test_a_garbled_or_empty_record_leaves_the_limit(spaces: Spaces, account_home: Path, text: str) -> None:
    write_record(account_home, text)

    assert not fourth_is_urgent(spaces)


def test_an_unreadable_record_leaves_the_limit(spaces: Spaces, account_home: Path) -> None:
    write_record(account_home, RECORD)
    (account_home / ".local" / "state" / "fx-agents" / "red-alert.toml").chmod(0)

    assert not fourth_is_urgent(spaces)


def test_a_forged_record_under_home_or_xdg_state_home_is_ignored(spaces: Spaces, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    forged = tmp_path / "forged"
    write_record(forged, RECORD)
    monkeypatch.setenv("HOME", str(forged))
    monkeypatch.setenv("XDG_STATE_HOME", str(forged / ".local" / "state"))

    assert not fourth_is_urgent(spaces)


def test_a_red_alert_still_refuses_urgent_low_and_auto_mail(spaces: Spaces, account_home: Path) -> None:
    write_record(account_home, RECORD)
    mail = mail_for(spaces)

    with pytest.raises(MailError, match="both urgent and low"):
        mail.send("macs", "# Stop\n", now=NOON, urgent=True, low=True)

    assert not mail.is_urgent(mail.send("macs", "# Stop\n", now=NOON, urgent=True, auto="beacon"))


def test_each_recipient_conversation_of_one_address_has_its_own_limit(spaces: Spaces) -> None:
    mail = mail_for(spaces)

    def to(conversation: str | None, minutes: float) -> bool:
        return mail.is_urgent(mail.send("macs", "# Stop\n", now=NOON + timedelta(minutes=minutes), to_conversation=conversation, urgent=True))

    assert [to(ONE, 0), to(ONE, 1), to(ONE, 2)] == [True] * 3
    assert not to(ONE, 3)
    assert [to(TWO, 4), to(TWO, 5), to(TWO, 6)] == [True] * 3
    assert not to(f"{TWO}-renamed", 7)
    assert [to(None, 8), to(None, 9), to(None, 10)] == [True] * 3
    assert not to(None, 11)


def test_a_reply_counts_against_the_conversation_it_goes_to(spaces: Spaces) -> None:
    mail = mail_for(spaces)

    for number, conversation in enumerate((ONE, TWO), 1):
        (mail.microbox.inbox / f"2026110600000{number}-macs-mica.md").write_text(envelope_text("macs", "mica").replace("---\n\n", f"from-conversation: {conversation}\n---\n\n"), encoding="utf-8")

    firsts = [mail.is_urgent(mail.reply(f"2026110600000{number}-macs-mica.md", "# Stop\n", now=NOON, urgent=True)) for number in (1, 2)]
    again  = [mail.is_urgent(mail.reply("20261106000001-macs-mica.md", "# Stop\n", now=NOON + timedelta(minutes=minutes), urgent=True)) for minutes in (1, 2, 3)]

    assert firsts == [True, True]
    assert again == [True, True, False]


def test_a_normal_message_is_never_limited_or_counted(spaces: Spaces) -> None:
    mail = mail_for(spaces)

    assert not sent(mail, "macs", 0, urgent=False)
    assert sent(mail, "macs", 1)


def test_there_is_no_cap_on_urgent_messages_to_different_recipients(spaces: Spaces) -> None:
    mail = mail_for(spaces)

    assert all(sent(mail, f"to{n}", n % 5) for n in range(20))
    assert sent(mail, "another", 7)
    assert sent(mail, "to0", 5)
    assert sent(mail, "to0", 6)
    assert not sent(mail, "to0", 7)


def test_each_sending_conversation_has_its_own_limit(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    one, two, none = Mail.from_root(mica.root, ONE), Mail.from_root(mica.root, TWO), Mail.from_root(mica.root)

    assert all(sent(one, "macs", minutes) for minutes in (0, 1, 2))
    assert all(sent(two, "macs", minutes) for minutes in (1, 2, 3))
    assert all(sent(none, "macs", minutes) for minutes in (2, 3, 4))
    assert not sent(one, "macs", 5)
    assert not sent(none, "macs", 5)


def test_the_archive_counts_too(spaces: Spaces) -> None:
    mail = mail_for(spaces)
    for minutes in range(3):
        mail.send("macs", "# Stop\n", now=NOON + timedelta(minutes=minutes / 60), urgent=True)
    for path in list(mail.microbox.outbox.iterdir()):
        path.rename(mail.microbox.archive / path.name)

    assert not sent(mail, "macs", 1)


def test_a_message_the_sender_received_does_not_count(spaces: Spaces) -> None:
    mail = mail_for(spaces)
    (mail.microbox.archive / "20261122120000-macs-mica.md").write_text(urgent_text(f"from-conversation: {ONE}\n"), encoding="utf-8")

    assert sent(mail, "macs", 1)


def test_an_unreadable_message_in_the_outbox_does_not_count(spaces: Spaces) -> None:
    mail = mail_for(spaces)
    (mail.microbox.outbox / "20261122120000-mica-macs.md").write_text("no front matter\n", encoding="utf-8")

    assert sent(mail, "macs", 1)


def test_a_missing_folder_counts_nothing(spaces: Spaces) -> None:
    mail = mail_for(spaces)
    mail.microbox.archive.rmdir()

    assert sent(mail, "macs", 0)


def test_check_notes_urgent_mail_and_leaves_stdout_alone(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    (mica.microbox.inbox / "2-macs-mica.md").write_text(urgent_text(), encoding="utf-8")

    assert main(["check", "-b", mica.path]) == 0
    assert capsys.readouterr() == ("1-macs-mica.md\n2-macs-mica.md\n", "note: [URGENT] 2-macs-mica.md: read it now, before your next step\n")


def test_check_names_several_urgent_messages(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    for name in ("1-macs-mica.md", "2-macs-mica.md"):
        (mica.microbox.inbox / name).write_text(urgent_text(), encoding="utf-8")

    assert main(["check", "-b", mica.path]) == 0
    assert "note: [URGENT] 1-macs-mica.md, 2-macs-mica.md: read them now" in capsys.readouterr().err


def test_read_notes_an_urgent_message(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-macs-mica.md").write_text(urgent_text(), encoding="utf-8")
    (mica.microbox.inbox / "2-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert main(["read", "-b", mica.path, "-m", "1-macs-mica"]) == 0
    assert "note: [URGENT] this message is marked urgent" in capsys.readouterr().err

    assert main(["read", "-b", mica.path, "-m", "2-macs-mica"]) == 0
    assert capsys.readouterr().err == ""


def test_read_new_marks_urgent_messages_in_their_divider(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    (mica.microbox.inbox / "2-macs-mica.md").write_text(urgent_text(), encoding="utf-8")

    assert main(["read", "-b", mica.path, "-n"]) == 0

    captured = capsys.readouterr()

    assert "===== 1-macs-mica.md =====\n" in captured.out
    assert "===== 2-macs-mica.md [URGENT] =====\n" in captured.out
    assert "note: [URGENT] 2-macs-mica.md" in captured.err


def test_a_message_that_is_nowhere_is_not_urgent(spaces: Spaces) -> None:
    assert not mail_for(spaces).is_urgent("nope.md")


def test_a_sibling_conversations_urgent_message_does_not_count(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    one, two = Mail.from_root(mica.root, ONE), Mail.from_root(mica.root, TWO)
    two.send("macs", "# Stop\n", now=NOON, urgent=True)
    name = next(iter(mica.microbox.outbox.iterdir())).name
    (mica.microbox.outbox / name).rename(mica.microbox.archive / name)

    assert sent(one, "macs", 1)


def test_read_does_not_note_an_archived_urgent_message(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.archive / "1-macs-mica.md").write_text(urgent_text(), encoding="utf-8")

    assert main(["read", "-b", mica.path, "-m", "1-macs-mica"]) == 0
    assert capsys.readouterr().err == ""
