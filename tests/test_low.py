import io
import sys

from datetime import UTC, datetime

import pytest

from conftest import MACROSPACE_HEADER, Spaces, envelope_text, make_macrospace

from fx_macromail.__main__ import main
from fx_macromail.envelope  import Envelope
from fx_macromail.mail      import Mail, message_text

NOON = datetime(2026, 11, 22, 12, 0, 0, tzinfo=UTC)


def low_text(extra: str = "") -> str:
    return envelope_text("macs", "mica").replace("---\n\n", f"low: true\n{extra}---\n\n")


def test_the_envelope_reads_low() -> None:
    assert Envelope.from_text(low_text()).low
    assert not Envelope.from_text(envelope_text("macs", "mica")).low
    assert not Envelope.from_text(low_text().replace("low: true", "low: no")).low


def test_a_copy_reads_as_low_even_without_the_mark() -> None:
    assert Envelope.from_text(envelope_text("macs", "mica").replace("---\n\n", "copy-of: arch\n---\n\n")).low


def test_urgent_wins_over_low_when_both_are_written() -> None:
    envelope = Envelope.from_text(low_text("urgent: true\n"))

    assert envelope.urgent
    assert not envelope.low


def test_message_text_writes_low_for_a_low_message_and_every_copy() -> None:
    assert Envelope.from_text(message_text("mica", "macs", NOON, "# Hi\n", low=True)).low
    assert "low" not in message_text("mica", "macs", NOON, "# Hi\n")
    assert "low:" in message_text("mica", "arch", NOON, "# Hi\n", copy_of="macs")
    assert "low:" in message_text("mica", "arch", NOON, "# Hi\n", copy_of="macs", urgent=True)
    assert "urgent" not in message_text("mica", "arch", NOON, "# Hi\n", copy_of="macs", urgent=True)


def test_send_low_marks_the_message_and_every_copy_low(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    make_macrospace(spaces.directory).write_text(f'{MACROSPACE_HEADER}coordinator = "arch"\n', encoding="utf-8")
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    spaces.new("arch", "arch")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Done\n"))

    assert main(["send", "-b", mica.path, "-a", "macs", "--low"]) == 0

    names  = mica.names(mica.microbox.outbox)
    direct = next(name for name in names if name.endswith("-mica-macs.md"))
    copy   = next(name for name in names if name.endswith("-mica-arch.md"))

    assert Envelope.from_text((mica.microbox.outbox / direct).read_text(encoding="utf-8")).low
    assert Envelope.from_text((mica.microbox.outbox / copy).read_text(encoding="utf-8")).low


def test_a_copy_of_a_normal_message_is_low_and_the_message_is_not(spaces: Spaces, monkeypatch: pytest.MonkeyPatch) -> None:
    make_macrospace(spaces.directory).write_text(f'{MACROSPACE_HEADER}coordinator = "arch"\n', encoding="utf-8")
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    spaces.new("arch", "arch")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Ask\n"))

    assert main(["send", "-b", mica.path, "-a", "macs"]) == 0

    names  = mica.names(mica.microbox.outbox)
    direct = next(name for name in names if name.endswith("-mica-macs.md"))
    copy   = next(name for name in names if name.endswith("-mica-arch.md"))

    assert not Envelope.from_text((mica.microbox.outbox / direct).read_text(encoding="utf-8")).low
    assert Envelope.from_text((mica.microbox.outbox / copy).read_text(encoding="utf-8")).low


def test_a_copy_of_an_urgent_message_is_low(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    spaces.new("arch", "arch")
    Mail.from_root(mica.root, None).send("macs", "# Stop\n", cc=["arch"], urgent=True)

    names = mica.names(mica.microbox.outbox)
    copy  = next(name for name in names if name.endswith("-mica-arch.md"))
    text  = (mica.microbox.outbox / copy).read_text(encoding="utf-8")

    assert "low:" in text
    assert "urgent" not in text


def test_send_low_with_urgent_is_refused(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Done\n"))

    assert main(["send", "-b", mica.path, "-a", "macs", "--low", "--urgent"]) != 0
    assert "both urgent and low" in capsys.readouterr().err
    assert mica.names(mica.microbox.outbox) == []


def test_reply_low_marks_the_reply_low(spaces: Spaces, monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Done\n"))

    assert main(["reply", "-b", mica.path, "-m", "1-macs-mica", "--low"]) == 0

    name = next(iter(mica.names(mica.microbox.outbox)))
    assert Envelope.from_text((mica.microbox.outbox / name).read_text(encoding="utf-8")).low
