"""
Traffic: who wrote to whom, the threads and their states, the warnings, and the text, JSON and Graphviz reports.
"""

import json

from dataclasses import replace
from datetime    import UTC, datetime, timedelta
from pathlib     import Path

import pytest

from fx_macromail.mail       import Mail
from fx_macromail.mailbox    import alias
from fx_macromail.postoffice import PostOffice
from fx_macromail.traffic    import State, Traffic, TrafficError, duration, to_svg

from test_mail import HELLO, mail_of


NOW = datetime(2026, 11, 9, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def arch(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/arch")


@pytest.fixture
def mama(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/mama")


@pytest.fixture
def macs(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/macs")


def put(mail: Mail, folder: str, id: str, sender: str, to: str, created: str, *, reply: str | None = None, length: int | None = None, subject: str | None = "Subject", extra: str = "") -> None:
    lines  = [f"from: {sender}", f"to: {to}", f"created: {created}"]
    lines += [f"in-reply-to: {reply}"] if reply else []
    lines += [f"thread-length: {length}"] if length else []
    body   = f"# {subject}\n" if subject else "No heading.\n"
    (mail.mailbox.folder / folder / f"{id}.md").write_text("---\n" + "\n".join(lines) + f"\n{extra}---\n\n" + body, encoding="utf-8")


def delivered(sender: Mail, recipient: Mail, folder: str, id: str, created: str, **options: object) -> None:
    """
    A message as `send` leaves it: in the sender's `sent/`, and in the recipient's inbox or, once filed, archive.
    """

    for mail, where in ((sender, "sent"), (recipient, folder)):
        put(mail, where, id, sender.mailbox.address, recipient.mailbox.address, created, **options)  # type: ignore[arg-type]


def traffic(office: PostOffice, since: datetime | None = None, pattern: str | None = None, now: datetime = NOW) -> Traffic:
    return Traffic.from_office(office, office.settings().thread_limit, now, since, pattern)


class TestThreads:
    def test_a_two_way_thread_answered_and_archived_is_settled(self, office: PostOffice, arch: Mail, mama: Mail) -> None:
        delivered(arch, mama, "archive", "20261108T010000Z-aaaa", "2026-11-08T01:00:00+00:00")
        delivered(mama, arch, "archive", "20261108T020000Z-bbbb", "2026-11-08T02:00:00+00:00", reply="20261108T010000Z-aaaa", length=2)

        found    = traffic(office)
        [thread] = found.threads()

        assert (thread.root, thread.newest.id, thread.state) == ("20261108T010000Z-aaaa", "20261108T020000Z-bbbb", State.ARCHIVED)
        assert found.pairs() == {("fx/arch", "fx/mama"): 1, ("fx/mama", "fx/arch"): 1}
        assert "Waiting, oldest first:\n  none\n  (1 more whose newest message" in found.to_text()
        assert "fx/mama waiting on fx/arch" in found.to_text(everything=True)

    def test_a_thread_whose_newest_message_needs_no_reply_waits_on_nobody(self, office: PostOffice, arch: Mail, mama: Mail) -> None:
        delivered(arch, mama, "archive", "20261108T010000Z-aaaa", "2026-11-08T01:00:00+00:00")
        delivered(mama, arch, "inbox",   "20261108T020000Z-bbbb", "2026-11-08T02:00:00+00:00", reply="20261108T010000Z-aaaa", length=2, extra="no-reply-needed: true\n")

        found    = traffic(office)
        [thread] = found.threads()

        assert (thread.state, thread.needs_no_reply, thread.settled) == (State.INBOX, True, True)
        assert "Waiting, oldest first:\n  none\n  (1 more whose newest message needs no reply" in found.to_text()
        assert "in fx/arch's inbox, no reply needed)" in found.to_text(everything=True)
        assert "waiting" not in found.to_dot()
        assert json.loads(found.to_json())["threads"][0]["no_reply_needed"] is True

    def test_a_reply_to_a_message_that_needed_none_waits_again(self, office: PostOffice, arch: Mail, mama: Mail) -> None:
        delivered(arch, mama, "archive", "20261108T010000Z-aaaa", "2026-11-08T01:00:00+00:00", extra="no-reply-needed: true\n")
        delivered(mama, arch, "inbox",   "20261108T020000Z-bbbb", "2026-11-08T02:00:00+00:00", reply="20261108T010000Z-aaaa", length=2)

        [thread] = traffic(office).threads()

        assert (thread.waiter, thread.settled) == ("fx/mama", False)

    def test_a_reply_in_the_same_second_is_the_newest_whatever_its_id(self, office: PostOffice, arch: Mail, mama: Mail) -> None:
        delivered(arch, mama, "archive", "20261108T010000Z-ffff", "2026-11-08T01:00:00+00:00")
        delivered(mama, arch, "inbox",   "20261108T010000Z-0000", "2026-11-08T01:00:00+00:00", reply="20261108T010000Z-ffff", length=2)

        [thread] = traffic(office).threads()

        assert (thread.newest.id, thread.waiter, thread.waited_on) == ("20261108T010000Z-0000", "fx/mama", "fx/arch")

    def test_replies_group_by_the_root_even_through_a_missing_or_looping_parent(self, office: PostOffice, arch: Mail, mama: Mail) -> None:
        delivered(mama, arch, "archive", "20261109T010000Z-aaaa", "2026-11-09T01:00:00+00:00", reply="20261108T000000Z-gone")
        delivered(arch, mama, "inbox",   "20261109T020000Z-bbbb", "2026-11-09T02:00:00+00:00", reply="20261109T010000Z-aaaa")
        delivered(arch, mama, "archive", "a", "2026-11-01T00:00:00+00:00", reply="b")
        delivered(mama, arch, "archive", "b", "2026-11-01T01:00:00+00:00", reply="a")

        assert {thread.root for thread in traffic(office).threads()} == {"20261108T000000Z-gone", "a"}

    def test_one_id_from_two_senders_is_two_messages_and_a_reply_finds_its_own(self, office: PostOffice, arch: Mail, mama: Mail, macs: Mail) -> None:
        delivered(arch, macs, "inbox", "20261109T010000Z-same", "2026-11-09T01:00:00+00:00")
        delivered(mama, arch, "archive", "20261109T010000Z-same", "2026-11-09T01:00:00+00:00")
        delivered(arch, mama, "inbox", "20261109T020000Z-cccc", "2026-11-09T02:00:00+00:00", reply="20261109T010000Z-same", length=2)

        found = traffic(office)

        assert found.pairs() == {("fx/arch", "fx/macs"): 1, ("fx/mama", "fx/arch"): 1, ("fx/arch", "fx/mama"): 1}
        assert sorted((thread.root, thread.waited_on) for thread in found.threads()) == [("20261109T010000Z-same", "fx/macs"), ("20261109T010000Z-same", "fx/mama")]

    def test_a_reply_from_a_copy_joins_the_thread_and_the_copy_is_no_traffic(self, office: PostOffice, arch: Mail, mama: Mail, macs: Mail) -> None:
        first = arch.send("fx/mama", replace(HELLO, cc=("fx/macs",)))
        macs.reply(first.id, None, HELLO)

        found    = traffic(office, now=datetime.now(UTC))
        [thread] = found.threads()

        assert found.pairs() == {("fx/arch", "fx/mama"): 1, ("fx/macs", "fx/arch"): 1}
        assert (thread.root, thread.waiter, thread.waited_on, thread.state) == (first.id, "fx/macs", "fx/arch", State.INBOX)

    def test_gone_and_unknown_states(self, office: PostOffice, arch: Mail, macs: Mail) -> None:
        put(arch, "sent", "20261101T000000Z-aaaa", "fx/arch", "fx/oldname", "2026-11-01T00:00:00+00:00")
        put(arch, "sent", "20261109T113200Z-bbbb", "fx/arch", "fx/macs", "2026-11-09T11:32:00+00:00")

        found = traffic(office)
        text  = found.to_text(everything=True)

        assert {thread.newest.id: thread.state for thread in found.threads()} == {"20261101T000000Z-aaaa": State.GONE, "20261109T113200Z-bbbb": State.UNKNOWN}
        assert "fx/oldname has no mailbox now)" in text
        assert "fx/macs's copy not found)" in text
        assert "fx/oldname" not in found.to_text().split("Waiting")[1]


class TestText:
    def test_one_waiting_says_how_long_in_local_time(self, office: PostOffice, arch: Mail, macs: Mail) -> None:
        delivered(arch, macs, "inbox", "20261109T094600Z-aaaa", "2026-11-09T09:46:00+00:00", subject="Please ship")

        assert '  fx/arch waiting on fx/macs: 2h 14m, since 20:46: "Please ship" (20261109T094600Z-aaaa, 1 in the thread, in fx/macs\'s inbox)\n' in traffic(office).to_text()

    def test_a_message_with_no_time_or_subject(self, office: PostOffice, arch: Mail, mama: Mail) -> None:
        delivered(arch, mama, "inbox", "x", "soon", subject=None)

        assert 'fx/arch waiting on fx/mama: since an unknown time: "(no subject)" (x, ' in traffic(office).to_text()

    def test_since_counts_only_later_messages(self, office: PostOffice, arch: Mail, mama: Mail) -> None:
        delivered(arch, mama, "archive", "20261101T000000Z-aaaa", "2026-11-01T00:00:00+00:00")
        delivered(arch, mama, "archive", "20261109T000000Z-bbbb", "2026-11-09T00:00:00+00:00")
        delivered(arch, mama, "archive", "x", "whenever")

        assert traffic(office).pairs() == {("fx/arch", "fx/mama"): 3}

        found = traffic(office, since=datetime(2026, 11, 8, tzinfo=UTC))
        assert found.pairs() == {("fx/arch", "fx/mama"): 1}
        assert found.to_text().startswith("Messages, since 2026-11-08 11:00:\n  fx/arch → fx/mama     1    fx/mama → fx/arch     0\n")

    def test_an_empty_post_office(self, office: PostOffice) -> None:
        assert traffic(office).to_text() == "Messages, all time:\n  none\n\nWaiting, oldest first:\n  none\n\nWarnings:\n  none\n"

    def test_match_keeps_mail_to_or_from_the_addresses_it_matches(self, office: PostOffice, arch: Mail, mama: Mail, macs: Mail) -> None:
        delivered(arch, mama, "inbox", "20261109T010000Z-aaaa", "2026-11-09T01:00:00+00:00")
        delivered(mama, macs, "inbox", "20261109T020000Z-bbbb", "2026-11-09T02:00:00+00:00")

        found = traffic(office, pattern="*/arch")

        assert found.pairs() == {("fx/arch", "fx/mama"): 1}
        assert found.addresses == ["fx/arch"]

    def test_match_on_one_side_still_knows_the_other_side_has_a_mailbox(self, office: PostOffice, arch: Mail, macs: Mail) -> None:
        put(arch, "sent", "20261109T113200Z-bbbb", "fx/arch", "fx/macs", "2026-11-09T11:32:00+00:00")

        [thread] = traffic(office, pattern="*/arch").threads()

        assert thread.state is State.UNKNOWN


class TestWarnings:
    def test_a_thread_at_its_limit_and_one_near_it(self, office: PostOffice, arch: Mail, mama: Mail, macs: Mail) -> None:
        limit = office.settings().thread_limit
        delivered(macs, arch, "inbox",   "20261109T110000Z-aaaa", "2026-11-09T11:00:00+00:00", reply="20261109T100000Z-root", length=limit)
        delivered(mama, arch, "inbox",   "20261109T110500Z-bbbb", "2026-11-09T11:05:00+00:00", length=limit - 2)
        delivered(mama, arch, "archive", "20261108T110500Z-cccc", "2026-11-08T11:05:00+00:00", length=limit)

        text = traffic(office).to_text()

        assert f"  at-limit: 20261109T110000Z-aaaa: thread 20261109T100000Z-root is at {limit} of {limit} messages (fx/macs and fx/arch)\n" in text
        assert f"  near-limit: 20261109T110500Z-bbbb: thread 20261109T110500Z-bbbb is at {limit - 2} of {limit} messages (fx/mama and fx/arch)\n" in text
        assert "20261108T110500Z-cccc" not in text

    def test_an_inbox_message_older_than_a_day(self, office: PostOffice, arch: Mail, mama: Mail) -> None:
        delivered(arch, mama, "inbox", "20261107T100000Z-aaaa", "2026-11-07T10:00:00+00:00")

        assert "  stale-inbox: 20261107T100000Z-aaaa: in fx/mama's inbox for 2d 2h, since 2026-11-07 21:00\n" in traffic(office).to_text()

    def test_unreadable_messages_and_registrations(self, office: PostOffice, mama: Mail) -> None:
        (mama.mailbox.inbox / "bad.md").write_text("no front matter\n", encoding="utf-8")
        (broken := office.mailboxes / "fx" / "broken").mkdir()
        (broken / "mailbox.toml").write_text("not toml", encoding="utf-8")

        text = traffic(office).to_text()

        assert "  unreadable: bad: " in text
        assert f"  unreadable: {broken / 'mailbox.toml'}" in text

    def test_a_missing_mail_folder_and_an_alias_are_passed_over(self, office: PostOffice, arch: Mail, mama: Mail) -> None:
        alias(office.mailboxes, "fx/old", mama.mailbox)
        mama.mailbox.inbox.rmdir()

        found = traffic(office)

        assert (found.threads(), found.addresses) == ([], ["fx/arch", "fx/mama"])


class TestFormats:
    def test_json(self, office: PostOffice, arch: Mail, mama: Mail, macs: Mail) -> None:
        delivered(arch, macs, "inbox", "20261109T094600Z-aaaa", "2026-11-09T09:46:00+00:00")
        delivered(arch, mama, "archive", "20261108T010000Z-bbbb", "2026-11-08T01:00:00+00:00")
        put(mama, "inbox", "x", "fx/arch", "fx/mama", "soon")

        data = json.loads(traffic(office, since=datetime(2026, 11, 1, tzinfo=UTC)).to_json())

        assert (data["generated"], data["since"], data["addresses"]) == ("2026-11-09T23:00:00+11:00", "2026-11-01T11:00:00+11:00", ["fx/arch", "fx/macs", "fx/mama"])
        assert data["pairs"] == [{"from": "fx/arch", "to": "fx/macs", "count": 1}, {"from": "fx/arch", "to": "fx/mama", "count": 1}]
        assert data["threads"][0] == {"root": "x", "newest": "x", "subject": "Subject", "from": "fx/arch", "to": "fx/mama", "created": None, "waiting_seconds": None, "thread_length": 1, "state": "inbox", "no_reply_needed": False}
        assert data["threads"][2] == {
            "root": "20261109T094600Z-aaaa", "newest": "20261109T094600Z-aaaa", "subject": "Subject", "from": "fx/arch", "to": "fx/macs",
            "created": "2026-11-09T20:46:00+11:00", "waiting_seconds": 8040, "thread_length": 1, "state": "inbox", "no_reply_needed": False,
        }
        assert [thread["state"] for thread in data["threads"]] == ["inbox", "archived", "inbox"]
        assert data["warnings"] == []

    def test_dot(self, office: PostOffice, arch: Mail, mama: Mail, macs: Mail) -> None:
        delivered(arch, macs, "inbox",   "20261109T094600Z-aaaa", "2026-11-09T09:46:00+00:00")
        delivered(arch, macs, "archive", "20261109T000000Z-bbbb", "2026-11-09T00:00:00+00:00")
        delivered(arch, macs, "archive", "20261108T000000Z-cccc", "2026-11-08T00:00:00+00:00")
        delivered(arch, mama, "archive", "20261108T010000Z-dddd", "2026-11-08T01:00:00+00:00")
        put(arch, "inbox", "x", "fx/mama", "fx/arch", "soon")

        dot = traffic(office).to_dot()

        assert dot.startswith('digraph macromail {\n  rankdir=LR;\n  node [shape=box, style=rounded, fontname="Helvetica"];\n  edge [fontname="Helvetica"];\n  "fx/arch";\n  "fx/macs";\n  "fx/mama";\n')
        assert '  "fx/arch" -> "fx/macs" [label="3", penwidth=2.58];\n' in dot
        assert '  "fx/arch" -> "fx/macs" [style=dashed, color=red, fontcolor=red, label="waiting 2h 14m"];\n' in dot
        assert '  "fx/mama" -> "fx/arch" [style=dashed, color=red, fontcolor=red, label="waiting"];\n' in dot
        assert '"fx/arch" -> "fx/mama" [style=dashed' not in dot
        assert '"fx/arch" -> "fx/mama" [style=dashed' in traffic(office).to_dot(everything=True)
        assert dot.endswith("}\n")


def fake_dot(directory: Path, script: str, monkeypatch: pytest.MonkeyPatch) -> None:
    program = directory / "dot"
    program.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(directory))


class TestSVG:
    def test_through_dot(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        fake_dot(tmp_path, 'while read -r _; do :; done; echo "<svg/>"', monkeypatch)
        assert to_svg("digraph {}\n") == "<svg/>\n"

    def test_without_dot(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PATH", str(tmp_path))
        assert to_svg("digraph {}\n") is None

    def test_when_dot_fails(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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
