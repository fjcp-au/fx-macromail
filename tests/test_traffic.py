import json
import os
import stat

from datetime import UTC, datetime, timedelta, timezone
from pathlib  import Path

import pytest

from conftest import Space, Spaces

from fx_macromail.settings import Settings
from fx_macromail.traffic  import State, Traffic, TrafficError, duration, to_svg


NOW  = datetime(2026, 11, 9, 12, 0, 0, tzinfo=UTC)
ZONE = timezone(timedelta(hours=11))


def put(space: Space, folder: str, id: str, sender: str, to: str, created: str, *, reply: str | None = None, length: int | None = None, subject: str | None = "Subject") -> None:
    lines = [f"from: {sender}", f"to: {to}", f"created: {created}"]
    lines += [f"in-reply-to: {reply}"] if reply else []
    lines += [f"thread-length: {length}"] if length else []
    body  = f"# {subject}\n" if subject else "No heading.\n"
    (space.root / ".microspace" / "mail" / folder / id).write_text("---\n" + "\n".join(lines) + "\n---\n\n" + body, encoding="utf-8")


def delivered(sender: Space, recipient: Space, folder: str, id: str, frm: str, to: str, created: str, **options: object) -> None:
    put(sender, "archive", id, frm, to, created, **options)  # type: ignore[arg-type]
    put(recipient, folder, id, frm, to, created, **options)  # type: ignore[arg-type]


@pytest.fixture
def boxes(spaces: Spaces) -> tuple[Space, Space, Space]:
    return spaces.new("arch", "arch"), spaces.new("mama", "mama"), spaces.new("macs", "macs")


def traffic(spaces: Spaces, since: datetime | None = None) -> Traffic:
    return Traffic.from_root(spaces.directory, Settings.shipped(), now=NOW, since=since, zone=ZONE)


def by_newest(found: Traffic) -> dict[str, State]:
    return {thread.newest.id: thread.state for thread in found.threads()}


def test_a_two_way_thread_answered_and_archived_is_settled(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, mama, _ = boxes
    delivered(arch, mama, "archive", "20261108010000-arch-mama.md", "arch", "mama", "2026-11-08 01:00:00+00:00")
    delivered(mama, arch, "archive", "20261108020000-mama-arch.md", "mama", "arch", "2026-11-08 02:00:00+00:00", reply="20261108010000-arch-mama.md", length=2)

    found = traffic(spaces)
    [thread] = found.threads()

    assert (thread.root, thread.newest.id, thread.state) == ("20261108010000-arch-mama.md", "20261108020000-mama-arch.md", State.ARCHIVED)
    assert found.pairs() == {("arch", "mama"): 1, ("mama", "arch"): 1}
    assert "Waiting, oldest first:\n  none\n  (1 more whose newest message" in found.to_text()
    assert "mama waiting on arch" in found.to_text(everything=True)


def test_one_waiting_says_how_long_in_local_time(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, _, macs = boxes
    delivered(arch, macs, "inbox", "20261109094600-arch-macs.md", "arch", "macs", "2026-11-09 09:46:00+00:00", subject="Please ship")

    text = traffic(spaces).to_text()

    assert '  arch waiting on macs: 2h 14m, since 20:46:00+11:00: "Please ship" (20261109094600-arch-macs.md, 1 in the thread, in macs\'s inbox)\n' in text


def test_a_thread_at_its_cap_and_one_near_it_are_warned_of(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, mama, macs = boxes
    delivered(macs, arch, "inbox", "20261109110000-macs-arch.md", "macs", "arch", "2026-11-09 11:00:00+00:00", reply="20261109100000-arch-macs.md", length=10)
    delivered(mama, arch, "inbox", "20261109110500-mama-arch.md", "mama", "arch", "2026-11-09 11:05:00+00:00", length=8)
    delivered(mama, arch, "archive", "20261108110500-mama-arch.md", "mama", "arch", "2026-11-08 11:05:00+00:00", length=10)

    text = traffic(spaces).to_text()

    assert "  at-cap: 20261109110000-macs-arch.md: thread 20261109100000-arch-macs.md is at 10 of 10 messages (macs and arch)\n" in text
    assert "  near-cap: 20261109110500-mama-arch.md: thread 20261109110500-mama-arch.md is at 8 of 10 messages (mama and arch)\n" in text
    assert "20261108110500-mama-arch.md" not in text


def test_held_outbox_gone_and_unknown_states(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, mama, _ = boxes
    put(mama, "outbox", "20261109113000-mama-ghost.md", "mama", "ghost", "2026-11-09 11:30:00+00:00")
    put(mama, "outbox", "20261109113100-mama-arch.md", "mama", "arch", "2026-11-09 11:31:00+00:00")
    put(arch, "archive", "20261101000000-arch-oldname.md", "arch", "oldname", "2026-11-01 00:00:00+00:00")
    put(arch, "archive", "20261109113200-arch-macs.md", "arch", "macs", "2026-11-09 11:32:00+00:00")

    found = traffic(spaces)
    text  = found.to_text(everything=True)

    assert by_newest(found) == {
        "20261101000000-arch-oldname.md": State.GONE,
        "20261109113000-mama-ghost.md":   State.HELD,
        "20261109113100-mama-arch.md":    State.OUTBOX,
        "20261109113200-arch-macs.md":    State.UNKNOWN,
    }
    assert "held in mama's outbox)" in text
    assert "in mama's outbox, not delivered yet)" in text
    assert "no microbox has the address oldname now)" in text
    assert "macs's copy not found)" in text
    assert "  held: 20261109113000-mama-ghost.md: held in mama's outbox: no microbox has the address 'ghost'\n" in text
    assert "oldname" not in found.to_text().split("Waiting")[1]


def test_an_inbox_message_older_than_a_day_is_warned_of(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, mama, _ = boxes
    delivered(arch, mama, "inbox", "20261107100000-arch-mama.md", "arch", "mama", "2026-11-07 10:00:00+00:00")

    assert "  stale-inbox: 20261107100000-arch-mama.md: in mama's inbox for 2d 2h, since 2026-11-07 21:00:00+11:00\n" in traffic(spaces).to_text()


def test_since_counts_only_later_messages(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, mama, _ = boxes
    delivered(arch, mama, "archive", "20261101000000-arch-mama.md", "arch", "mama", "2026-11-01 00:00:00+00:00")
    delivered(arch, mama, "archive", "20261109000000-arch-mama.md", "arch", "mama", "2026-11-09 00:00:00+00:00")
    delivered(arch, mama, "archive", "x-arch-mama.md", "arch", "mama", "whenever")

    assert traffic(spaces).pairs() == {("arch", "mama"): 3}

    found = traffic(spaces, since=datetime(2026, 11, 8, tzinfo=UTC))
    assert found.pairs() == {("arch", "mama"): 1}
    assert found.to_text().startswith("Messages, since 2026-11-08 11:00:00+11:00:\n  arch → mama     1    mama → arch     0\n")


def test_a_message_without_a_time_falls_back_on_its_id(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, mama, _ = boxes
    delivered(arch, mama, "inbox", "20261109110000-arch-mama.md", "arch", "mama", "soon")
    delivered(arch, mama, "inbox", "x-arch-mama.md", "arch", "mama", "soon", subject=None)

    text = traffic(spaces).to_text()

    assert "arch waiting on mama: 1h 0m, since 22:00:00+11:00" in text
    assert "arch waiting on mama: since an unknown time: (no subject) (x-arch-mama.md" in text


def test_replies_group_by_the_root_even_through_a_missing_or_looping_parent(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, mama, _ = boxes
    delivered(mama, arch, "archive", "20261109010000-mama-arch.md", "mama", "arch", "2026-11-09 01:00:00+00:00", reply="20261108000000-arch-mama")
    delivered(arch, mama, "inbox",   "20261109020000-arch-mama.md", "arch", "mama", "2026-11-09 02:00:00+00:00", reply="20261109010000-mama-arch.md")
    delivered(arch, mama, "archive", "a.md", "arch", "mama", "2026-11-01 00:00:00+00:00", reply="b.md")
    delivered(mama, arch, "archive", "b.md", "mama", "arch", "2026-11-01 01:00:00+00:00", reply="a.md")

    roots = {thread.root for thread in traffic(spaces).threads()}

    assert roots == {"20261108000000-arch-mama.md", "a.md"}


def test_unreadable_messages_and_duplicate_addresses_are_warned_of(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    _, mama, _ = boxes
    (mama.root / ".microspace" / "mail" / "inbox" / "bad.md").write_text("no front matter\n", encoding="utf-8")
    spaces.new("twin", "mama")

    text = traffic(spaces).to_text()

    assert "  duplicate-address: the address mama is claimed by" in text
    assert "  unreadable: bad.md: " in text


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_a_directory_it_may_not_look_in_is_warned_of(spaces: Spaces) -> None:
    hidden = spaces.directory / "hidden"
    hidden.mkdir()
    hidden.chmod(0)

    try:
        text = traffic(spaces).to_text()

    finally:
        hidden.chmod(stat.S_IRWXU)

    assert f"  unreadable: not allowed to look in {hidden}" in text


def test_an_empty_macrospace(spaces: Spaces) -> None:
    assert traffic(spaces).to_text() == "Messages, all time:\n  none\n\nWaiting, oldest first:\n  none\n\nWarnings:\n  none\n"


def test_a_missing_mail_folder_is_passed_over(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    _, mama, _ = boxes
    (mama.root / ".microspace" / "mail" / "inbox").rmdir()

    assert traffic(spaces).threads() == []


def test_json(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, mama, macs = boxes
    delivered(arch, macs, "inbox", "20261109094600-arch-macs.md", "arch", "macs", "2026-11-09 09:46:00+00:00")
    delivered(arch, mama, "archive", "20261108010000-arch-mama.md", "arch", "mama", "2026-11-08 01:00:00+00:00")
    put(mama, "inbox", "x-arch-mama.md", "arch", "mama", "soon")

    data = json.loads(traffic(spaces, since=datetime(2026, 11, 1, tzinfo=UTC)).to_json())

    assert (data["generated"], data["since"]) == ("2026-11-09T23:00:00+11:00", "2026-11-01T11:00:00+11:00")
    assert [agent["address"] for agent in data["agents"]] == ["arch", "macs", "mama"]
    assert data["pairs"] == [{"from": "arch", "to": "macs", "count": 1}, {"from": "arch", "to": "mama", "count": 1}]
    assert data["threads"][0] == {"root": "x-arch-mama.md", "newest": "x-arch-mama.md", "subject": "Subject", "from": "arch", "to": "mama", "created": None, "waiting_seconds": None, "thread_length": 1, "state": "inbox"}
    assert data["threads"][2] == {
        "root": "20261109094600-arch-macs.md", "newest": "20261109094600-arch-macs.md", "subject": "Subject", "from": "arch", "to": "macs",
        "created": "2026-11-09T20:46:00+11:00", "waiting_seconds": 8040, "thread_length": 1, "state": "inbox",
    }
    assert [thread["state"] for thread in data["threads"]] == ["inbox", "archived", "inbox"]
    assert data["warnings"] == []


def test_dot(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, mama, macs = boxes
    delivered(arch, macs, "inbox", "20261109094600-arch-macs.md", "arch", "macs", "2026-11-09 09:46:00+00:00")
    delivered(arch, macs, "archive", "20261109000000-arch-macs.md", "arch", "macs", "2026-11-09 00:00:00+00:00")
    delivered(arch, macs, "archive", "20261108000000-arch-macs.md", "arch", "macs", "2026-11-08 00:00:00+00:00")
    delivered(arch, mama, "archive", "20261108010000-arch-mama.md", "arch", "mama", "2026-11-08 01:00:00+00:00")
    put(arch, "inbox", "x-mama-arch.md", "mama", "arch", "soon")

    dot = traffic(spaces).to_dot()

    assert dot.startswith('digraph macromail {\n  rankdir=LR;\n  node [shape=box, style=rounded, fontname="Helvetica"];\n  edge [fontname="Helvetica"];\n  "arch";\n  "macs";\n  "mama";\n')
    assert '  "arch" -> "macs" [label="3", penwidth=2.58];\n' in dot
    assert '  "arch" -> "macs" [style=dashed, color=red, fontcolor=red, label="waiting 2h 14m"];\n' in dot
    assert '  "mama" -> "arch" [style=dashed, color=red, fontcolor=red, label="waiting"];\n' in dot
    assert '"arch" -> "mama" [style=dashed' not in dot
    assert '"arch" -> "mama" [style=dashed' in traffic(spaces).to_dot(everything=True)
    assert dot.endswith("}\n")


def fake_dot(directory: Path, script: str, monkeypatch: pytest.MonkeyPatch) -> None:
    program = directory / "dot"
    program.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(directory))


def test_svg_through_dot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dot(tmp_path, 'while read -r _; do :; done; echo "<svg/>"', monkeypatch)
    assert to_svg("digraph {}\n") == "<svg/>\n"


def test_svg_without_dot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    assert to_svg("digraph {}\n") is None


def test_svg_when_dot_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dot(tmp_path, "while read -r _; do :; done; echo broken >&2; exit 1", monkeypatch)

    with pytest.raises(TrafficError, match="dot failed: broken"):
        to_svg("digraph {}\n")


@pytest.mark.parametrize(("span", "text"), [
    (timedelta(seconds=-5),                 "0m"),
    (timedelta(minutes=5),                  "5m"),
    (timedelta(hours=2, minutes=14),        "2h 14m"),
    (timedelta(days=3, hours=2, minutes=9), "3d 2h"),
])
def test_duration(span: timedelta, text: str) -> None:
    assert duration(span) == text


def test_a_cc_copy_is_no_traffic(spaces: Spaces, boxes: tuple[Space, Space, Space]) -> None:
    arch, mama, macs = boxes
    delivered(mama, macs, "inbox", "20261108010000-mama-macs.md", "mama", "macs", "2026-11-08 01:00:00+00:00")
    copy = "---\nfrom: mama\nto: arch\ncopy-of: macs\ncreated: 2026-11-08 01:00:00+00:00\n---\n\n# Subject\n"
    (arch.root / ".microspace" / "mail" / "inbox" / "20261108010000-mama-arch.md").write_text(copy, encoding="utf-8")

    assert traffic(spaces).pairs() == {("mama", "macs"): 1}
