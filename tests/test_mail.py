"""
Sending, replying, copies and threads; checking, reading, keeping and archiving an inbox.
"""

import logging
import os
import re

from dataclasses import replace
from datetime    import UTC, datetime, timedelta
from pathlib     import Path

import pytest

from fx_macromail.envelope   import Envelope, Priority
from fx_macromail.files      import link_new
from fx_macromail.identity   import Identity
from fx_macromail.mail       import Mail, MailError, Options, message_text, parse_header
from fx_macromail.mailbox    import alias, register
from fx_macromail.postoffice import PostOffice
from fx_macromail.presence   import State, set_presence


HELLO = Options("# Hello\n\nText.\n")


def mail_of(office: PostOffice, tmp_path: Path, address: str) -> Mail:
    (folder := tmp_path / "ids" / address.replace("/", "-")).mkdir(parents=True)
    return Mail.from_mailbox(register(office.mailboxes, address, Identity(folder / ".macromail", address)), office.settings())


@pytest.fixture
def me(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/me")


@pytest.fixture
def you(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/you")


@pytest.fixture
def them(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/them")


def names(folder: Path) -> list[str]:
    return sorted(os.listdir(folder))


class TestSend:
    def test_it_delivers_and_keeps_a_copy_in_sent(self, me: Mail, you: Mail, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO)
        sent = me.send("fx/you", HELLO)

        assert names(you.mailbox.inbox) == [f"{sent.id}.md"]
        assert names(me.mailbox.sent) == [f"{sent.id}.md"]
        read = Envelope.from_text(you.read(sent.id))
        assert (read.sender, read.recipient, read.subject, read.priority) == ("fx/me", "fx/you", "Hello", Priority.NORMAL)
        assert read.created.endswith("+00:00")
        assert sent.id.startswith(read.created[:4])
        assert f"sent {sent.id} from fx/me to fx/you, priority normal" in caplog.text

    def test_the_envelope_is_aligned_in_its_order(self, me: Mail, you: Mail) -> None:
        sent = me.send("fx/you", replace(HELLO, priority=Priority.URGENT, no_reply_needed=True, headers=(("reason", "a test"),)))
        lines = you.read(sent.id).splitlines()

        assert [line.split(":")[0] for line in lines[1:7]] == ["from", "to", "created", "priority", "no-reply-needed", "reason"]
        assert lines[4] == "priority:        urgent"
        assert lines[7:] == ["---", "", "# Hello", "", "Text."]

    def test_copies_go_once_each_never_to_the_sender_or_recipient(self, me: Mail, you: Mail, them: Mail) -> None:
        sent = me.send("fx/you", replace(HELLO, cc=("fx/them", "fx/you", "fx/them")))

        assert sent.copies == ["fx/them"]
        copy = Envelope.from_text(them.read(sent.id))
        assert (copy.copy_of, copy.no_reply_needed, copy.cc) == ("fx/you", True, ("fx/them",))
        assert Envelope.from_text(you.read(sent.id)).cc == ("fx/them",)

    def test_a_cc_of_yourself_is_refused(self, me: Mail, you: Mail) -> None:
        with pytest.raises(MailError, match="fx/me is your own address"):
            me.send("fx/you", replace(HELLO, cc=("fx/me",)))

    def test_an_alias_goes_to_its_address_with_a_note(self, me: Mail, you: Mail, office: PostOffice) -> None:
        alias(office.mailboxes, "fx/old", you.mailbox)
        sent = me.send("fx/old", HELLO)

        assert sent.recipient == "fx/you"
        assert sent.notes == ["note: fx/old is an alias of fx/you, so it goes there"]

    def test_an_alias_whose_address_is_gone_is_refused(self, me: Mail, you: Mail, office: PostOffice) -> None:
        alias(office.mailboxes, "fx/old", you.mailbox)
        you.mailbox.registration_path.unlink()

        with pytest.raises(MailError, match="which has no mailbox of its own"):
            me.send("fx/old", HELLO)

    @pytest.mark.parametrize(("to", "options", "message"), [
        ("fx/nobody", HELLO,                                             "not a registered address"),
        ("../x",      HELLO,                                             "not a valid address"),
        ("fx/you",    replace(HELLO, cc=("fx/../../x",)),                "not a valid address"),
        ("FX/You",    HELLO,                                             "not a valid address"),
        ("fx//you",   HELLO,                                             "not a valid address"),
        ("fx/you/",   HELLO,                                             "not a valid address"),
        ("fx/you",    replace(HELLO, cc=("FX/Them",)),                  "not a valid address"),
        ("fx/you",    replace(HELLO, cc=("fx//them",)),                 "not a valid address"),
        ("fx/you",    replace(HELLO, headers=(("why", '"a"'),)),        "matching quotes"),
        ("fx/you",    replace(HELLO, headers=(("why", "'a'"),)),        "matching quotes"),
        ("fx/me",     HELLO,                                             "your own address"),
        ("fx/you",    Options(" \n"),                                    "the message is empty"),
        ("fx/you",    replace(HELLO, headers=(("Bad", "x"),)),           "a key is lowercase"),
        ("fx/you",    replace(HELLO, headers=(("cc", "x"),)),            "sets that key itself"),
        ("fx/you",    replace(HELLO, headers=(("why", "a\nb"),)),        "must be one line"),
        ("fx/you",    replace(HELLO, headers=(("why", "a"), ("why", "b"))), "given twice"),
        ("fx/you",    replace(HELLO, cc=("fx/nobody",)),                 "not a registered address"),
    ])
    def test_nothing_is_written_when_a_check_fails(self, me: Mail, you: Mail, to: str, options: Options, message: str) -> None:
        with pytest.raises(MailError, match=message):
            me.send(to, options)

        assert names(you.mailbox.inbox) == names(me.mailbox.sent) == []

    def test_an_id_taken_in_the_inbox_meanwhile_is_chosen_again(self, me: Mail, you: Mail, monkeypatch: pytest.MonkeyPatch) -> None:
        tokens = iter(["aaaa", "aaaa", "bbbb"])
        monkeypatch.setattr("secrets.token_hex", lambda size: next(tokens))
        real_link          = link_new
        raced: list[Path]  = []

        def racing_link(data: bytes, target: Path) -> None:
            if not raced:
                raced.append(target)
                target.write_bytes(b"theirs")

            real_link(data, target)

        monkeypatch.setattr("fx_macromail.mail.link_new", racing_link)
        sent = me.send("fx/you", HELLO)

        assert raced[0].name != f"{sent.id}.md"
        assert you.read(sent.id).endswith("Text.\n")
        assert len(names(you.mailbox.inbox)) == 2

    @pytest.mark.parametrize("folder", ["inbox", "archive"])
    def test_an_id_already_in_use_is_never_chosen(self, me: Mail, you: Mail, monkeypatch: pytest.MonkeyPatch, folder: str) -> None:
        now    = datetime(2027, 1, 2, 3, 4, 5, tzinfo=UTC)
        tokens = iter(["aaaa", "bbbb", "cccc"])
        monkeypatch.setattr("secrets.token_hex", lambda size: next(tokens))
        (getattr(you.mailbox, folder) / "20270102T030405Z-aaaa.md").touch()
        (me.mailbox.sent / "20270102T030405Z-bbbb.md").touch()

        assert me._free_id(now, ["fx/you"]) == "20270102T030405Z-cccc"

    def test_it_gives_up_when_every_id_is_taken(self, me: Mail, you: Mail, monkeypatch: pytest.MonkeyPatch) -> None:
        def always_taken(data: bytes, target: Path) -> None:
            raise FileExistsError(target)

        monkeypatch.setattr("fx_macromail.mail.link_new", always_taken)

        with pytest.raises(MailError, match="no free message id"):
            me.send("fx/you", HELLO)

    def test_a_failed_first_write_sends_nothing(self, me: Mail, you: Mail, monkeypatch: pytest.MonkeyPatch) -> None:
        def full(data: bytes, target: Path) -> None:
            raise OSError("disk full")

        monkeypatch.setattr("fx_macromail.mail.link_new", full)

        with pytest.raises(MailError, match="can't deliver to fx/you, so nothing was sent: disk full"):
            me.send("fx/you", HELLO)

        assert names(me.mailbox.sent) == []

    def test_a_failed_later_write_still_writes_sent_and_says_what_was_not_made(self, me: Mail, you: Mail, them: Mail) -> None:
        them.mailbox.inbox.rmdir()
        them.mailbox.inbox.write_text("", encoding="utf-8")

        sent = me.send("fx/you", replace(HELLO, cc=("fx/them",)))

        assert sent.copies == []
        assert [failure.split(":")[0] for failure in sent.failed] == ["the copy to fx/them"]
        assert names(me.mailbox.sent) == [f"{sent.id}.md"]

    def test_an_alias_has_no_mail(self, me: Mail, office: PostOffice) -> None:
        old = alias(office.mailboxes, "fx/old", me.mailbox)

        with pytest.raises(MailError, match="fx/old is an alias"):
            Mail.from_mailbox(old, office.settings())


class TestPresenceNote:
    def test_a_recipient_offline_is_noted_after_sending(self, me: Mail, you: Mail) -> None:
        now = datetime.now(UTC)
        set_presence(you.mailbox, State.OFFLINE, now + timedelta(hours=1), now)

        assert [note for note in me.send("fx/you", HELLO).notes if "offline" in note] != []

    def test_a_recipient_working_or_with_no_presence_is_not(self, me: Mail, you: Mail) -> None:
        assert me.send("fx/you", HELLO).notes == []

        now = datetime.now(UTC)
        set_presence(you.mailbox, State.WORKING, now + timedelta(hours=1), now)

        assert me.send("fx/you", HELLO).notes == []


class TestReply:
    def test_it_goes_to_the_sender_with_the_thread(self, me: Mail, you: Mail) -> None:
        first = me.send("fx/you", HELLO)
        reply = you.reply(f"{first.id}.md", None, HELLO)

        read = Envelope.from_text(me.read(reply.id))
        assert (read.recipient, read.in_reply_to, read.thread_length) == ("fx/me", first.id, 2)

    def test_a_follow_up_to_your_own_message_goes_to_its_recipient(self, me: Mail, you: Mail) -> None:
        first = me.send("fx/you", HELLO)
        assert me.reply(first.id, None, HELLO).recipient == "fx/you"

    def test_a_reply_to_a_copy_goes_to_the_sender(self, me: Mail, you: Mail, them: Mail) -> None:
        first = me.send("fx/you", replace(HELLO, cc=("fx/them",)))
        assert them.reply(first.id, None, HELLO).recipient == "fx/me"

    def test_to_overrides_the_recipient(self, me: Mail, you: Mail, them: Mail) -> None:
        first = me.send("fx/you", HELLO)
        assert you.reply(first.id, "fx/them", HELLO).recipient == "fx/them"

    @pytest.mark.parametrize("to", ["../x", "FX/Them", "fx//them"])
    def test_an_invalid_to_is_refused(self, me: Mail, you: Mail, them: Mail, to: str) -> None:
        first = me.send("fx/you", HELLO)

        with pytest.raises(MailError, match="not a valid address"):
            you.reply(first.id, to, HELLO)

    def test_a_header_value_with_one_quote_or_unlike_quotes_is_kept(self, me: Mail, you: Mail) -> None:
        sent = me.send("fx/you", replace(HELLO, headers=(("why", '"a'), ("how", "'b\""))))
        text = you.read(sent.id)
        assert re.search(r'^why: +"a$', text, re.MULTILINE)
        assert re.search(r"^how: +'b\"$", text, re.MULTILINE)

    def test_the_thread_stops_at_the_limit(self, me: Mail, you: Mail) -> None:
        limited = replace(you, settings=replace(you.settings, thread_limit=2))
        first   = me.send("fx/you", HELLO)
        second  = limited.reply(first.id, None, HELLO)
        third   = me.reply(second.id, None, HELLO)

        with pytest.raises(MailError, match="past the limit of 2"):
            limited.reply(third.id, None, HELLO)

    def test_an_input_file_older_than_the_message_is_refused_unless_forced(self, me: Mail, you: Mail, tmp_path: Path) -> None:
        first = me.send("fx/you", HELLO)
        (old := tmp_path / "reply.md").write_text("old", encoding="utf-8")
        os.utime(old, (0, 0))

        with pytest.raises(MailError, match="probably an old reply"):
            you.reply(first.id, None, HELLO, input=old)

        assert you.reply(first.id, None, HELLO, input=old, force=True).recipient == "fx/me"

    def test_a_new_input_file_is_fine(self, me: Mail, you: Mail, tmp_path: Path) -> None:
        first = me.send("fx/you", HELLO)
        (new := tmp_path / "reply.md").write_text("new", encoding="utf-8")
        assert you.reply(first.id, None, HELLO, input=new).recipient == "fx/me"

    def test_an_unknown_created_skips_the_age_check(self, me: Mail, you: Mail, tmp_path: Path) -> None:
        (you.mailbox.inbox / "x-1.md").write_text(message_text({"from": "fx/me", "to": "fx/you", "created": "yesterday"}, "hi"), encoding="utf-8")
        (old := tmp_path / "reply.md").write_text("old", encoding="utf-8")
        os.utime(old, (0, 0))

        assert you.reply("x-1", None, HELLO, input=old).recipient == "fx/me"

    def test_a_created_without_an_offset_is_taken_as_utc(self, me: Mail, you: Mail, tmp_path: Path) -> None:
        (you.mailbox.inbox / "x-1.md").write_text(message_text({"from": "fx/me", "to": "fx/you", "created": "2999-01-01T00:00:00"}, "hi"), encoding="utf-8")
        (new := tmp_path / "reply.md").write_text("new", encoding="utf-8")

        with pytest.raises(MailError, match="probably an old reply"):
            you.reply("x-1", None, HELLO, input=new)

    def test_an_unreadable_original_is_refused(self, you: Mail) -> None:
        (you.mailbox.inbox / "x-1.md").write_text("no envelope", encoding="utf-8")

        with pytest.raises(MailError, match="x-1 can't be read"):
            you.reply("x-1", None, HELLO)


class TestCheckAndRead:
    def test_check_lists_oldest_first_with_no_reply_needed_last(self, me: Mail, you: Mail) -> None:
        quiet = me.send("fx/you", replace(HELLO, no_reply_needed=True))
        (you.mailbox.inbox / "00000000T000000Z-0000.md").write_text("unreadable", encoding="utf-8")
        loud  = me.send("fx/you", replace(HELLO, priority=Priority.CRITICAL))

        listed = you.check()

        assert [item.id for item in listed] == ["00000000T000000Z-0000", loud.id, quiet.id]
        assert [item.marks for item in listed] == ["", "[critical]", "[no reply needed]"]
        assert listed[0].envelope is None

    def test_read_finds_a_message_in_the_inbox_archive_or_sent(self, me: Mail, you: Mail) -> None:
        sent = me.send("fx/you", HELLO)
        you.archive([sent.id])

        assert "# Hello" in you.read(sent.id)
        assert "# Hello" in me.read(sent.id)

    @pytest.mark.parametrize("id", ["../x", "a/b", ".hidden", ""])
    def test_an_id_that_is_a_path_is_refused(self, me: Mail, id: str) -> None:
        with pytest.raises(MailError, match="is not a message id"):
            me.read(id)

    def test_a_missing_message_is_named(self, me: Mail) -> None:
        with pytest.raises(MailError, match="no message x-1 in your inbox, archive or sent/"):
            me.read("x-1")


class TestKeep:
    def test_it_marks_a_message_kept_once(self, me: Mail, you: Mail, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO)
        sent = me.send("fx/you", HELLO)

        you.keep([sent.id])
        you.keep([sent.id])

        assert Envelope.from_text(you.read(sent.id)).kept
        assert you.read(sent.id).count("kept: true") == 1
        assert f"kept {sent.id} in fx/you" in caplog.text

    def test_a_message_not_in_the_inbox_is_refused_before_any_is_kept(self, me: Mail, you: Mail) -> None:
        sent = me.send("fx/you", HELLO)

        with pytest.raises(MailError, match="no message x-1 in your inbox"):
            you.keep([sent.id, "x-1"])

        assert not Envelope.from_text(you.read(sent.id)).kept

    def test_an_unreadable_message_cant_be_kept(self, you: Mail) -> None:
        (you.mailbox.inbox / "x-1.md").write_text("no envelope", encoding="utf-8")

        with pytest.raises(MailError, match="x-1 can't be kept"):
            you.keep(["x-1"])

    def test_an_unreadable_message_stops_the_keep_before_any_is_kept(self, me: Mail, you: Mail) -> None:
        sent = me.send("fx/you", HELLO)
        (you.mailbox.inbox / "x-1.md").write_text("no envelope", encoding="utf-8")

        with pytest.raises(MailError, match="x-1 can't be kept"):
            you.keep([sent.id, "x-1"])

        assert not Envelope.from_text(you.read(sent.id)).kept


class TestArchive:
    def test_it_moves_the_message_to_the_archive(self, me: Mail, you: Mail) -> None:
        sent = me.send("fx/you", HELLO)

        assert you.archive([sent.id]) == []
        assert names(you.mailbox.inbox) == []
        assert names(you.mailbox.archive) == [f"{sent.id}.md"]

    def test_an_identical_or_only_kept_copy_already_there_just_drops_the_inbox_one(self, me: Mail, you: Mail) -> None:
        sent = me.send("fx/you", HELLO)
        (you.mailbox.archive / f"{sent.id}.md").write_text(you.read(sent.id), encoding="utf-8")
        you.keep([sent.id])

        assert you.archive([sent.id]) == []
        assert names(you.mailbox.archive) == [f"{sent.id}.md"]
        assert names(you.mailbox.inbox) == []

    def test_a_different_one_is_filed_under_a_clash_name(self, me: Mail, you: Mail) -> None:
        sent = me.send("fx/you", HELLO)
        (you.mailbox.archive / f"{sent.id}.md").write_text("other", encoding="utf-8")
        (you.mailbox.archive / f"{sent.id}.clash-1.md").write_text("other", encoding="utf-8")

        assert you.archive([sent.id]) == [f"{sent.id} was already in the archive, different, so it is filed as {sent.id}.clash-2.md"]
        assert names(you.mailbox.inbox) == []

    def test_a_missing_archive_folder_is_made(self, me: Mail, you: Mail) -> None:
        sent = me.send("fx/you", HELLO)
        you.mailbox.archive.rmdir()

        you.archive([sent.id])

        assert names(you.mailbox.archive) == [f"{sent.id}.md"]


class TestParts:
    def test_a_header_is_split_at_the_first_equals(self) -> None:
        assert parse_header("why=a=b") == ("why", "a=b")

    def test_a_header_without_equals_is_refused(self) -> None:
        with pytest.raises(MailError, match="is not KEY=VALUE"):
            parse_header("why")

    def test_the_text_ends_in_one_newline(self) -> None:
        assert message_text({"from": "a", "cc": None}, "hi\n\n") == "---\nfrom: a\n---\n\nhi\n"
