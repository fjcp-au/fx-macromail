import io
import sys

from datetime import UTC, datetime

import pytest

from conftest import MACROSPACE_HEADER, Space, Spaces, envelope_text, make_macrospace

from fx_macromail.__main__ import EXIT_USAGE, main
from fx_macromail.envelope  import Envelope
from fx_macromail.mail      import message_text
from fx_macromail.runner    import EXIT_FAILURE

NOON = datetime(2026, 11, 26, 12, 0, 0, tzinfo=UTC)
ID   = "1-macs-mica"


def auto_text(kind: str = "beacon", extra: str = "") -> str:
    return envelope_text("macs", "mica").replace("---\n\n", f"auto: {kind}\n{extra}---\n\n")


def inbox_with(spaces: Spaces, *texts: str) -> Space:
    mica = spaces.new("mica", "mica")

    for number, text in enumerate(texts, start=1):
        (mica.microbox.inbox / f"{number}-macs-mica.md").write_text(text, encoding="utf-8")

    return mica


def test_the_envelope_reads_auto() -> None:
    assert Envelope.from_text(auto_text()).auto == "beacon"
    assert Envelope.from_text(envelope_text("macs", "mica")).auto is None


def test_a_message_a_harness_wrote_is_never_urgent() -> None:
    assert not Envelope.from_text(auto_text(extra="urgent: true\n")).urgent


def test_message_text_writes_auto_and_never_urgent_with_it() -> None:
    assert "auto:    beacon\n" in message_text("mica", "macs", NOON, "# Hi\n", auto="beacon")
    assert "auto" not in message_text("mica", "macs", NOON, "# Hi\n")
    assert "urgent" not in message_text("mica", "macs", NOON, "# Hi\n", urgent=True, auto="beacon")


def test_send_auto_marks_the_message_and_its_copies(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    make_macrospace(spaces.directory).write_text(f'{MACROSPACE_HEADER}coordinator = "arch"\n', encoding="utf-8")
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    spaces.new("arch", "arch")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# limit: mica stopped\n"))

    assert main(["send", "-b", mica.path, "-a", "macs", "--auto", "beacon"]) == 0

    names = mica.names(mica.microbox.outbox)

    assert len(names) == 2 and capsys.readouterr().out.strip() in names
    assert all(Envelope.from_text((mica.microbox.outbox / name).read_text(encoding="utf-8")).auto == "beacon" for name in names)


def test_send_auto_takes_only_a_known_kind(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    with pytest.raises(SystemExit) as caught:
        main(["send", "-b", mica.path, "-a", "macs", "--auto", "other"])

    assert caught.value.code == EXIT_USAGE
    assert "invalid choice" in capsys.readouterr().err


def test_send_auto_refuses_urgent(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(["send", "-b", mica.path, "-a", "macs", "--auto", "beacon", "--urgent"]) == EXIT_FAILURE
    assert "never urgent" in capsys.readouterr().err
    assert mica.names(mica.microbox.outbox) == []


def test_check_lists_a_beacon_with_the_mail_that_needs_no_reply_and_marks_it(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = inbox_with(spaces, envelope_text("macs", "mica"), auto_text())

    assert main(["check", "-b", mica.path]) == 0

    captured = capsys.readouterr()

    assert captured.out == "1-macs-mica.md\nno reply needed:\n  2-macs-mica.md\n"
    assert "note: [beacon] 2-macs-mica.md: written by a harness, not an agent, so no reply is needed (its sender is a stopped agent)\n" in captured.err


def test_a_beacon_alone_leaves_no_mail_that_needs_a_reply(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = inbox_with(spaces, auto_text())

    assert main(["check", "-b", mica.path]) == 0
    assert capsys.readouterr().out == "no reply needed:\n  1-macs-mica.md\n"


def test_read_new_marks_a_beacon_in_its_divider_and_does_not_call_it_a_copy(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = inbox_with(spaces, auto_text())

    assert main(["read", "-b", mica.path, "-n"]) == 0

    captured = capsys.readouterr()

    assert captured.out.startswith("===== 1-macs-mica.md [beacon] =====\n")
    assert "[beacon] 1-macs-mica.md" in captured.err and "is a copy" not in captured.err


def test_read_new_names_a_copy_of_a_beacon_as_both(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = inbox_with(spaces, auto_text(extra="copy-of: arch\n"))

    assert main(["read", "-b", mica.path, "-n"]) == 0

    captured = capsys.readouterr()

    assert captured.out.startswith("===== 1-macs-mica.md [beacon] [low] =====\n")
    assert "1-macs-mica.md is a copy" in captured.err


def test_read_a_beacon_notes_it(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = inbox_with(spaces, auto_text())

    assert main(["read", "-b", mica.path, "-m", ID]) == 0
    assert "note: [beacon] this message was written by a harness, not an agent, so no reply is needed (its sender is a stopped agent)\n" in capsys.readouterr().err


def test_read_a_kind_it_does_not_know_notes_it_plainly(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = inbox_with(spaces, auto_text("other"))

    assert main(["read", "-b", mica.path, "-m", ID]) == 0
    assert "note: [other] this message was written by a harness, not an agent, so no reply is needed (a harness wrote it)\n" in capsys.readouterr().err


def test_reply_to_a_beacon_warns_that_its_sender_is_stopped_and_sends(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = inbox_with(spaces, auto_text())
    spaces.new("macs", "macs")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Noted\n"))

    assert main(["reply", "-b", mica.path, "-m", ID]) == 0
    assert "warning: 1-macs-mica.md was written by a harness, not an agent: its sender is a stopped agent" in capsys.readouterr().err
    assert len(mica.names(mica.microbox.outbox)) == 1


def test_reply_to_a_message_nobody_has_does_not_trip_over_the_warning(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Noted\n"))

    assert main(["reply", "-b", mica.path, "-m", "nothing"]) == EXIT_FAILURE
    assert "warning" not in capsys.readouterr().err
