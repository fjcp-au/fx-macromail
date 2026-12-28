import json
import threading

from datetime import UTC, datetime, timedelta, timezone
from pathlib  import Path

import pytest

from conftest import CONVOS_DIR, Space, Spaces, envelope_text, write_config

from fx_macromail           import mail as mail_module, routing
from fx_macromail.box       import Box
from fx_macromail.deliverer import deliver
from fx_macromail.envelope  import Envelope
from fx_macromail.files     import replace_whole
from fx_macromail.mail      import MAX_THREAD_LENGTH, Inbox, Mail, MailError, Reply, message_id, message_text
from fx_macromail.routing   import ARCHIVED_CONVOS


NOW = datetime(2026, 11, 3, 9, 14, 22, 123456, tzinfo=UTC)
ID  = "20261103091422-mica-macs.md"


@pytest.fixture
def mica(spaces: Spaces) -> Space:
    return spaces.new("mica", "mica")


@pytest.fixture
def mail(mica: Space) -> Mail:
    return Mail.from_root(mica.root)


def test_a_directory_without_a_microbox_has_no_mail(spaces: Spaces) -> None:
    with pytest.raises(MailError, match="has no .microspace/mail/: run `fx-macromail init --microbox DIR`"):
        Mail.from_root(spaces.new("plain").root)


def test_mail_creates_any_missing_folders(mica: Space) -> None:
    for folder in mica.microbox.folders:
        folder.rmdir()

    Mail.from_root(mica.root).send("macs", "Hello.\n", now=NOW)
    assert mica.names(mica.microbox.outbox) == [ID]
    assert all(folder.is_dir() for folder in mica.microbox.folders)


def test_send_posts_an_enveloped_message_to_the_outbox(mica: Space, mail: Mail) -> None:
    assert mail.send("macs", "# Hello\n\nThe backlog, please.\n", now=NOW) == ID

    text = (mica.microbox.outbox / ID).read_text(encoding="utf-8")
    assert text == "---\nfrom:    mica\nto:      macs\ncreated: 2026-11-03 09:14:22+00:00\n---\n\n# Hello\n\nThe backlog, please.\n"
    assert Envelope.from_text(text) == Envelope("mica", "macs", "2026-11-03 09:14:22+00:00", subject="Hello")


def test_send_leaves_no_part_file(mica: Space, mail: Mail) -> None:
    mail.send("macs", "Hello.\n", now=NOW)
    assert mica.names(mica.microbox.outbox) == [ID]


def test_send_ends_the_content_with_a_newline(mica: Space, mail: Mail) -> None:
    mail.send("macs", "Hello.", now=NOW)
    assert (mica.microbox.outbox / ID).read_text(encoding="utf-8").endswith("\n\nHello.\n")


def test_send_stamps_the_time_in_utc() -> None:
    sydney = datetime(2026, 11, 3, 20, 14, 22, tzinfo=timezone(timedelta(hours=11)))
    assert "created: 2026-11-03 09:14:22+00:00\n" in message_text("mica", "macs", sydney.astimezone(UTC), "Hi.\n")


def test_send_defaults_to_now(mica: Space, mail: Mail) -> None:
    name = mail.send("macs", "Hello.\n")
    assert name.endswith("-mica-macs.md")
    assert mica.names(mica.microbox.outbox) == [name]


def test_send_bumps_the_id_when_the_second_is_taken(mica: Space, mail: Mail) -> None:
    ids = [mail.send("macs", f"Message {n}.\n", now=NOW) for n in range(3)]
    assert ids == [ID, "20261103091422-mica-macs-2.md", "20261103091422-mica-macs-3.md"]


def test_send_bumps_past_an_id_already_delivered_and_archived(mica: Space, mail: Mail) -> None:
    (mica.microbox.archive / ID).write_text("delivered\n", encoding="utf-8")
    assert mail.send("macs", "Hello.\n", now=NOW) == "20261103091422-mica-macs-2.md"


def test_send_refuses_the_microbox_own_address(mail: Mail) -> None:
    with pytest.raises(MailError, match="'mica' is this microbox's own address"):
        mail.send("mica", "Hello.\n", now=NOW)


@pytest.mark.parametrize("content", ["", "  \n\n"])
def test_send_refuses_an_empty_message(mail: Mail, content: str) -> None:
    with pytest.raises(MailError, match="the message is empty"):
        mail.send("macs", content, now=NOW)


def test_send_needs_a_usable_config(mica: Space, mail: Mail) -> None:
    write_config(mica, "[mail]\naddress = 7\n")

    with pytest.raises(MailError, match="config.toml: the address must be a string"):
        mail.send("macs", "Hello.\n", now=NOW)


def test_check_lists_the_inbox_messages_oldest_first(mica: Space, mail: Mail) -> None:
    inbox = mica.microbox.inbox

    for name in ["20261103091500-macs-mica.md", "20261103091422-macs-mica.md", ".20261103091600-macs-mica.md.1.part", "notes.txt"]:
        (inbox / name).write_text("x", encoding="utf-8")

    (inbox / "folder.md").mkdir()
    assert mail.check() == ["20261103091422-macs-mica.md", "20261103091500-macs-mica.md"]


def test_check_an_empty_inbox(mail: Mail) -> None:
    assert mail.check() == []


def routed(mica: Space, recipient: str | None = "two") -> None:
    """
    mica has live conversations one and two, and an archived one, old; its inbox holds a message for each case.
    """

    for id in ["one", "two", f"{ARCHIVED_CONVOS}/old"]:
        (mica.root / CONVOS_DIR / id).mkdir(parents=True)

    mica.microbox.set_recipient(recipient)

    for name, to_conversation in [("1-to-one", "one"), ("2-to-two", "two"), ("3-to-old", "old"), ("4-to-gone", "gone"), ("5-to-none", None)]:
        header = f"to-conversation: {to_conversation}\n" if to_conversation else ""
        text   = envelope_text("macs", "mica").replace("---\n\n", f"{header}---\n\n")
        (mica.microbox.inbox / f"{name}.md").write_text(text, encoding="utf-8")

    (mica.microbox.inbox / "6-unreadable.md").write_bytes(b"\xff")


EVERYTHING = ["1-to-one.md", "2-to-two.md", "3-to-old.md", "4-to-gone.md", "5-to-none.md", "6-unreadable.md"]


def test_check_without_a_conversation_lists_everything(mica: Space, mail: Mail) -> None:
    routed(mica)
    assert mail.check() == EVERYTHING


def test_check_lists_only_the_conversation_own_mail(mica: Space) -> None:
    routed(mica)
    assert Mail.from_root(mica.root, "one").check() == ["1-to-one.md"]
    assert Mail.from_root(mica.root, "two").check() == ["2-to-two.md", "3-to-old.md", "4-to-gone.md", "5-to-none.md", "6-unreadable.md"]


def test_check_counts_what_it_leaves_out_for_each_conversation(mica: Space) -> None:
    routed(mica)
    (mica.root / CONVOS_DIR / "three").mkdir()

    assert Mail.from_root(mica.root, "one").inbox() == Inbox(["1-to-one.md"], {"two": 5}, "two")
    assert Mail.from_root(mica.root, "two").inbox() == Inbox(["2-to-two.md", "3-to-old.md", "4-to-gone.md", "5-to-none.md", "6-unreadable.md"], {"one": 1}, "two")
    assert Mail.from_root(mica.root, "three").inbox().elsewhere == {"one": 1, "two": 5}


def test_check_leaves_nothing_out_without_a_conversation_or_with_everything(mica: Space) -> None:
    routed(mica)
    assert Mail.from_root(mica.root).inbox() == Inbox(EVERYTHING)
    assert Mail.from_root(mica.root, "one").inbox(everything=True) == Inbox(EVERYTHING)


def test_the_note_names_each_conversation_and_the_recipient() -> None:
    assert Inbox(["a.md"]).note() is None
    assert Inbox([], {"old": 1}, "old").note() == "1 more message in the inbox is for another conversation, so not listed: 1 for old (this microbox's recipient); it is another agent's to handle, not yours (`fx-macromail check --all` lists it)"
    assert Inbox([], {"a": 2, "b": 1}, "b").note() == "3 more messages in the inbox are for another conversation, so not listed: 2 for a, 1 for b (this microbox's recipient); they are other agents' to handle, not yours (`fx-macromail check --all` lists them)"


def test_check_everything_ignores_the_conversation(mica: Space) -> None:
    routed(mica)
    assert Mail.from_root(mica.root, "one").check(everything=True) == EVERYTHING


@pytest.mark.parametrize("recipient", [None, "old", "gone"])
def test_without_a_live_recipient_unrouted_mail_is_everyone_s(mica: Space, recipient: str | None) -> None:
    routed(mica, recipient)
    assert Mail.from_root(mica.root, "one").check() == ["1-to-one.md", "3-to-old.md", "4-to-gone.md", "5-to-none.md", "6-unreadable.md"]


def test_a_broken_local_config_nominates_no_recipient(mica: Space) -> None:
    routed(mica)
    write_config(mica, "[mail]\nrecipient = 7\n", local=True)
    assert Mail.from_root(mica.root, "one").check() == ["1-to-one.md", "3-to-old.md", "4-to-gone.md", "5-to-none.md", "6-unreadable.md"]


def test_a_conversation_outside_a_microspace_sees_everything(mica: Space) -> None:
    for name in ["a.md", "b.md"]:
        (mica.microbox.inbox / name).write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert Mail.from_root(mica.root, "one").check() == ["a.md", "b.md"]


def test_read_returns_the_message_as_it_stands(mica: Space, mail: Mail) -> None:
    text = envelope_text("macs", "mica")
    (mica.microbox.inbox / ID).write_text(text, encoding="utf-8")
    assert mail.read(ID) == text


def test_read_falls_back_to_the_archive(mica: Space, mail: Mail) -> None:
    (mica.microbox.archive / ID).write_text("archived\n", encoding="utf-8")
    assert mail.read(ID) == "archived\n"


def test_read_prefers_the_inbox(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox   / ID).write_text("inbox\n",   encoding="utf-8")
    (mica.microbox.archive / ID).write_text("archive\n", encoding="utf-8")
    assert mail.read(ID) == "inbox\n"


def test_read_an_unknown_message(mail: Mail) -> None:
    with pytest.raises(MailError, match=f"there is no {ID} in the inbox or the archive"):
        mail.read(ID)


def test_read_refuses_a_message_that_is_not_utf8(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox / ID).write_bytes(b"\xff\xfe")

    with pytest.raises(MailError, match="is not UTF-8"):
        mail.read(ID)


def test_archive_moves_the_message(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox / ID).write_text("Hello.\n", encoding="utf-8")

    assert mail.archive(ID) == mica.microbox.archive / ID
    assert mica.names(mica.microbox.inbox) == []
    assert (mica.microbox.archive / ID).read_text(encoding="utf-8") == "Hello.\n"


def test_archive_finishes_an_interrupted_archive(mica: Space, mail: Mail) -> None:
    for folder in (mica.microbox.inbox, mica.microbox.archive):
        (folder / ID).write_text("Hello.\n", encoding="utf-8")

    mail.archive(ID)
    assert mica.names(mica.microbox.inbox) == []


CLASH_1 = ID.removesuffix(".md") + ".clash-1.md"
CLASH_2 = ID.removesuffix(".md") + ".clash-2.md"


def test_archive_keeps_a_different_message_under_a_new_name(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox   / ID).write_text("new\n", encoding="utf-8")
    (mica.microbox.archive / ID).write_text("old\n", encoding="utf-8")

    assert mail.archive(ID) == mica.microbox.archive / CLASH_1
    assert mica.names(mica.microbox.inbox) == []
    assert (mica.microbox.archive / ID).read_text(encoding="utf-8") == "old\n"
    assert (mica.microbox.archive / CLASH_1).read_text(encoding="utf-8") == "new\n"


def test_archive_drops_an_inbox_copy_that_differs_only_by_the_kept_line(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox   / ID).write_text("---\nsubject: x\nkept: true\n---\nBody.\n", encoding="utf-8")
    (mica.microbox.archive / ID).write_text("---\nsubject: x\n---\nBody.\n", encoding="utf-8")

    assert mail.archive(ID) == mica.microbox.archive / ID
    assert mica.names(mica.microbox.inbox) == []
    assert mica.names(mica.microbox.archive) == [ID]
    assert (mica.microbox.archive / ID).read_text(encoding="utf-8") == "---\nsubject: x\n---\nBody.\n"


def test_archive_uses_the_next_free_clash_name_and_overwrites_nothing(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox   / ID).write_text("new\n", encoding="utf-8")
    (mica.microbox.archive / ID).write_text("old\n", encoding="utf-8")
    (mica.microbox.archive / CLASH_1).write_text("older\n", encoding="utf-8")

    assert mail.archive(ID) == mica.microbox.archive / CLASH_2
    assert (mica.microbox.archive / ID).read_text(encoding="utf-8") == "old\n"
    assert (mica.microbox.archive / CLASH_1).read_text(encoding="utf-8") == "older\n"
    assert (mica.microbox.archive / CLASH_2).read_text(encoding="utf-8") == "new\n"


def test_archive_reuses_a_clash_copy_that_is_identical(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox   / ID).write_text("new\n", encoding="utf-8")
    (mica.microbox.archive / ID).write_text("old\n", encoding="utf-8")
    (mica.microbox.archive / CLASH_1).write_text("new\n", encoding="utf-8")

    assert mail.archive(ID) == mica.microbox.archive / CLASH_1
    assert mica.names(mica.microbox.inbox) == []
    assert mica.names(mica.microbox.archive) == sorted([ID, CLASH_1])


def test_archive_an_unknown_message(mail: Mail) -> None:
    with pytest.raises(MailError, match=f"there is no {ID} in the inbox$"):
        mail.archive(ID)


def test_archive_says_when_a_message_is_already_archived(mica: Space, mail: Mail) -> None:
    (mica.microbox.archive / ID).write_text("Hello.\n", encoding="utf-8")

    with pytest.raises(MailError, match=r"in the inbox \(it is already archived\)"):
        mail.archive(ID)


@pytest.mark.parametrize(("text", "id"), [("20261103091422-mica-macs", ID), (ID, ID)])
def test_a_message_id_may_leave_out_its_suffix(text: str, id: str) -> None:
    assert message_id(text) == id


@pytest.mark.parametrize("text", ["", ".md", ".hidden", "../inbox/x", "inbox/x.md"])
def test_a_message_id_is_a_plain_file_name(text: str) -> None:
    with pytest.raises(MailError, match="not a message id"):
        message_id(text)


def test_a_sent_message_is_one_the_mover_accepts(spaces: Spaces, mica: Space, mail: Mail) -> None:
    macs  = spaces.new("macs", "macs")
    sent  = mica.microbox.outbox / mail.send("macs", "Hello.\n", now=NOW)
    boxes = [Box.from_path(mica.root), Box.from_path(macs.root)]

    for box in boxes:
        box.load()

    result = deliver(sent, boxes[0], boxes)

    assert result.to_path == macs.microbox.inbox / ID
    assert Mail.from_root(macs.root).check() == [ID]


ORIGINAL = "20261103085001-macs-mica.md"


def receive(mica: Space, *, thread_length: int | None = None, name: str = ORIGINAL, folder: str = "inbox") -> None:
    extra = f"thread-length: {thread_length}\n" if thread_length else ""
    text  = f"---\nfrom: macs\nto: mica\ncreated: 2026-11-03 08:50:01+00:00\n{extra}---\n\n# Please summarise the backlog\n"
    (getattr(mica.microbox, folder) / name).write_text(text, encoding="utf-8")


def test_a_reply_goes_to_the_original_sender_and_names_the_original(mica: Space, mail: Mail) -> None:
    receive(mica)

    assert mail.reply(ORIGINAL, "# Backlog summary\n", now=NOW) == ID
    assert (mica.microbox.outbox / ID).read_text(encoding="utf-8") == (
        "---\n"
        "from:          mica\n"
        "to:            macs\n"
        "created:       2026-11-03 09:14:22+00:00\n"
        f"in-reply-to:   {ORIGINAL}\n"
        "thread-length: 2\n"
        "---\n\n# Backlog summary\n"
    )


def test_a_reply_to_an_archived_message(mica: Space, mail: Mail) -> None:
    receive(mica, folder="archive")
    assert mail.reply(ORIGINAL, "# Later\n", now=NOW) == ID


def test_each_reply_is_one_further_along_the_thread(mica: Space, mail: Mail) -> None:
    receive(mica, thread_length=4)
    mail.reply(ORIGINAL, "# Next\n", now=NOW)
    assert Envelope.from_text((mica.microbox.outbox / ID).read_text(encoding="utf-8")).thread_length == 5


def test_a_thread_may_reach_the_cap(mica: Space, mail: Mail) -> None:
    receive(mica, thread_length=MAX_THREAD_LENGTH - 1)
    mail.reply(ORIGINAL, "# The last word\n", now=NOW)
    assert Envelope.from_text((mica.microbox.outbox / ID).read_text(encoding="utf-8")).thread_length == MAX_THREAD_LENGTH


def test_a_thread_stops_at_the_cap(mica: Space, mail: Mail) -> None:
    receive(mica, thread_length=MAX_THREAD_LENGTH)

    with pytest.raises(MailError, match=f"has reached {MAX_THREAD_LENGTH} messages: ask the human before going on"):
        mail.reply(ORIGINAL, "# One more\n", now=NOW)

    assert mica.names(mica.microbox.outbox) == []


def test_a_reply_to_an_unknown_message(mail: Mail) -> None:
    with pytest.raises(MailError, match=f"there is no {ORIGINAL} in the inbox or the archive"):
        mail.reply(ORIGINAL, "# Hi\n", now=NOW)


def test_a_reply_to_a_message_without_an_envelope(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox / ORIGINAL).write_text("no front matter\n", encoding="utf-8")

    with pytest.raises(MailError, match=f"cannot reply to {ORIGINAL}: no front matter"):
        mail.reply(ORIGINAL, "# Hi\n", now=NOW)


@pytest.mark.parametrize(("folder", "envelope"), [("inbox", "from: Macs Two\nto: mica"), ("archive", "from: mica\nto: ../../evil")])
def test_a_reply_refuses_a_recipient_that_is_not_an_address(mica: Space, mail: Mail, folder: str, envelope: str) -> None:
    (getattr(mica.microbox, folder) / ORIGINAL).write_text(f"---\n{envelope}\ncreated: c\n---\n\n# Hi\n", encoding="utf-8")

    with pytest.raises(MailError, match="cannot send to .*: an address is lowercase letters and digits only"):
        mail.reply(ORIGINAL, "# Re\n", now=NOW)

    assert mica.names(mica.microbox.outbox) == []


def test_a_reply_to_your_own_sent_message_follows_it_up_to_its_recipient(mica: Space, mail: Mail) -> None:
    (mica.microbox.archive / "20261103080000-mica-macs.md").write_text(message_text("mica", "macs", NOW, "# Sent\n"), encoding="utf-8")
    assert mail.reply("20261103080000-mica-macs.md", "# Follow-up\n", now=NOW) == ID


def test_message_text_aligns_a_reply_at_its_longest_key() -> None:
    text = message_text("mica", "macs", NOW.replace(microsecond=0), "Hi.\n", Reply(ORIGINAL, 2))
    assert text.splitlines()[1:6] == ["from:          mica", "to:            macs", "created:       2026-11-03 09:14:22+00:00", f"in-reply-to:   {ORIGINAL}", "thread-length: 2"]


CONVERSATION = "2026-11-06-130102+1100"
REQUESTER    = "2026-11-05-091500+1100"
STAMPED      = "2026-11-07-212931+1100"


def test_send_records_the_sending_conversation(mica: Space) -> None:
    Mail.from_root(mica.root, CONVERSATION).send("macs", "# Hello\n", now=NOW)
    assert (mica.microbox.outbox / ID).read_text(encoding="utf-8") == (
        "---\n"
        "from:              mica\n"
        "to:                macs\n"
        "created:           2026-11-03 09:14:22+00:00\n"
        f"from-conversation: {CONVERSATION}\n"
        "---\n\n# Hello\n"
    )


def test_send_without_a_conversation_leaves_it_out(mica: Space, mail: Mail) -> None:
    mail.send("macs", "# Hello\n", now=NOW)
    assert "conversation" not in (mica.microbox.outbox / ID).read_text(encoding="utf-8")


def test_a_reply_goes_to_the_conversation_that_sent_the_request(mica: Space) -> None:
    text = f"---\nfrom: macs\nto: mica\ncreated: 2026-11-03 08:50:01+00:00\nfrom-conversation: {REQUESTER}\n---\n\n# Please\n"
    (mica.microbox.inbox / ORIGINAL).write_text(text, encoding="utf-8")

    Mail.from_root(mica.root, CONVERSATION).reply(ORIGINAL, "# Done\n", now=NOW)
    envelope = Envelope.from_text((mica.microbox.outbox / ID).read_text(encoding="utf-8"))
    assert (envelope.from_conversation, envelope.to_conversation) == (CONVERSATION, REQUESTER)


def test_envelopes_carry_conversations_by_stamp(mica: Space) -> None:
    text = f"---\nfrom: macs\nto: mica\ncreated: 2026-11-03 08:50:01+00:00\nfrom-conversation: {REQUESTER}-dev-claude\n---\n\n# Please\n"
    (mica.microbox.inbox / ORIGINAL).write_text(text, encoding="utf-8")

    Mail.from_root(mica.root, f"{CONVERSATION}-microprotocol").reply(ORIGINAL, "# Done\n", now=NOW)
    envelope = Envelope.from_text((mica.microbox.outbox / ID).read_text(encoding="utf-8"))
    assert (envelope.from_conversation, envelope.to_conversation) == (CONVERSATION, REQUESTER)


@pytest.mark.parametrize("to_conversation", [STAMPED, f"{STAMPED}-dev-claude", f"{STAMPED}-renamed"])
@pytest.mark.parametrize("recipient",       [STAMPED, f"{STAMPED}-dev-claude", "two"])
def test_check_reaches_a_renamed_conversation_by_its_stamp(mica: Space, to_conversation: str, recipient: str) -> None:
    for id in [f"{STAMPED}-renamed", "two"]:
        (mica.root / CONVOS_DIR / id).mkdir(parents=True)

    mica.microbox.set_recipient(recipient, nominated=True)
    (mica.microbox.inbox / "1-reply.md").write_text(envelope_text("macs", "mica").replace("---\n\n", f"to-conversation: {to_conversation}\n---\n\n"), encoding="utf-8")
    (mica.microbox.inbox / "2-new.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    renamed = Mail.from_root(mica.root, f"{STAMPED}-renamed").inbox()
    assert renamed.listed == (["1-reply.md", "2-new.md"] if recipient != "two" else ["1-reply.md"])
    assert Mail.from_root(mica.root, "two").check() == ([] if recipient != "two" else ["2-new.md"])
    assert renamed.recipient == (STAMPED if recipient != "two" else "two")


def test_a_reply_to_a_request_from_no_conversation_has_no_to_conversation(mica: Space, mail: Mail) -> None:
    receive(mica)
    mail.reply(ORIGINAL, "# Done\n", now=NOW)
    assert "conversation" not in (mica.microbox.outbox / ID).read_text(encoding="utf-8")


@pytest.mark.parametrize("requester", ["has space", ".hidden", "a/b", "back\\slash"])
def test_a_reply_drops_a_conversation_id_that_is_not_one(mica: Space, mail: Mail, requester: str) -> None:
    text = f"---\nfrom: macs\nto: mica\ncreated: c\nfrom-conversation: {requester}\n---\n\n# Please\n"
    (mica.microbox.inbox / ORIGINAL).write_text(text, encoding="utf-8")

    mail.reply(ORIGINAL, "# Done\n", now=NOW)
    assert Envelope.from_text((mica.microbox.outbox / ID).read_text(encoding="utf-8")).to_conversation is None


def test_a_follow_up_goes_to_the_conversation_the_original_went_to(mica: Space) -> None:
    original = "20261103080000-mica-macs.md"
    text     = message_text("mica", "macs", NOW, "# Sent\n", Reply("20261103070000-macs-mica.md", 2, REQUESTER), CONVERSATION)
    (mica.microbox.archive / original).write_text(text, encoding="utf-8")

    Mail.from_root(mica.root, CONVERSATION).reply(original, "# Follow-up\n", now=NOW)
    envelope = Envelope.from_text((mica.microbox.outbox / ID).read_text(encoding="utf-8"))
    assert (envelope.recipient, envelope.from_conversation, envelope.to_conversation) == ("macs", CONVERSATION, REQUESTER)


def test_message_text_puts_the_conversations_with_their_message_and_reply() -> None:
    text = message_text("mica", "macs", NOW.replace(microsecond=0), "Hi.\n", Reply(ORIGINAL, 2, REQUESTER), CONVERSATION)
    assert text.splitlines()[1:8] == [
        "from:              mica",
        "to:                macs",
        "created:           2026-11-03 09:14:22+00:00",
        f"from-conversation: {CONVERSATION}",
        f"in-reply-to:       {ORIGINAL}",
        "thread-length:     2",
        f"to-conversation:   {REQUESTER}",
    ]


def sent_envelopes(mica: Space) -> dict[str, Envelope]:
    return {name: Envelope.from_text((mica.microbox.outbox / name).read_text(encoding="utf-8")) for name in mica.names(mica.microbox.outbox)}


COPY = "---\nfrom: macs\nto: mica\ncopy-of: mama\ncreated: x\n---\n\n# Hi\n"


def test_send_copies_the_coordinator(mica: Space) -> None:
    mail = Mail.from_root(mica.root, coordinator="arch")
    assert mail.send("macs", "Hello.\n", now=NOW) == ID

    sent = sent_envelopes(mica)
    assert list(sent) == ["20261103091422-mica-arch.md", ID]
    assert sent[ID].cc == ("arch",) and sent[ID].copy_of is None
    assert sent["20261103091422-mica-arch.md"].copy_of == "macs"
    assert sent["20261103091422-mica-arch.md"].cc == ("arch",)
    assert mail.copied_to(ID) == ("arch",)


def test_send_takes_explicit_copies_once_each_and_never_the_parties(mica: Space) -> None:
    mail = Mail.from_root(mica.root, coordinator="arch")
    mail.send("macs", "Hello.\n", now=NOW, cc=["mama", "mama", "macs", "mica", "arch"])

    assert sorted(sent_envelopes(mica)) == ["20261103091422-mica-arch.md", ID, "20261103091422-mica-mama.md"]
    assert sent_envelopes(mica)[ID].cc == ("mama", "arch")


@pytest.mark.parametrize(("sender", "to"), [("arch", "macs"), ("mica", "arch")])
def test_the_coordinator_is_not_copied_on_its_own_mail(spaces: Spaces, sender: str, to: str) -> None:
    space = spaces.new(sender, sender)
    Mail.from_root(space.root, coordinator="arch").send(to, "Hello.\n", now=NOW)

    assert next(iter(sent_envelopes(space).values())).cc == ()
    assert len(sent_envelopes(space)) == 1


def test_a_bad_copy_address_is_refused(mica: Space) -> None:
    with pytest.raises(MailError, match="cannot copy to 'No Good'"):
        Mail.from_root(mica.root).send("macs", "Hello.\n", now=NOW, cc=["No Good"])

    assert mica.names(mica.microbox.outbox) == []


def test_a_reply_is_copied_and_keeps_the_thread(mica: Space) -> None:
    receive(mica)
    Mail.from_root(mica.root, coordinator="arch").reply(ORIGINAL, "# Done\n", now=NOW)

    sent = sent_envelopes(mica)
    assert sent[ID].cc == ("arch",)
    assert (sent["20261103091422-mica-arch.md"].in_reply_to, sent["20261103091422-mica-arch.md"].thread_length) == (ORIGINAL, 2)


def test_a_reply_to_a_copy_goes_to_its_sender_unless_given_an_address(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox / ORIGINAL).write_text(COPY, encoding="utf-8")

    assert mail.reply(ORIGINAL, "# Noted\n", now=NOW) == ID
    assert mail.reply(ORIGINAL, "# Noted\n", now=NOW, address="mama") == "20261103091422-mica-mama.md"


def test_check_lists_copies_apart_and_read_knows_them(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox / "1-macs-mama.md").write_text(COPY, encoding="utf-8")
    (mica.microbox.inbox / "2-macs-mica.md").write_text(COPY.replace("copy-of: mama\n", ""), encoding="utf-8")
    (mica.microbox.inbox / "3-bad.md").write_text("no front matter", encoding="utf-8")

    inbox = mail.inbox()
    assert (inbox.listed, inbox.no_reply) == (["2-macs-mica.md", "3-bad.md"], ["1-macs-mama.md"])
    assert (mail.copy_of("1-macs-mama.md"), mail.copy_of("2-macs-mica.md"), mail.copy_of("3-bad.md")) == ("mama", None, None)
    assert mail.copied_to("nothing.md") == ()


def test_with_package_path_ids_each_conversation_sees_only_its_own_mail(mica: Space, monkeypatch: pytest.MonkeyPatch) -> None:
    items = [{"id": f"{stamp}.agent", "stamp": stamp, "slug": None, "short": stamp} for stamp in (CONVERSATION, REQUESTER)]
    monkeypatch.setattr(routing, "ask_mica", lambda root: json.dumps(items))

    for name, to in (("1-macs-mica.md", CONVERSATION), ("2-macs-mica.md", REQUESTER)):
        (mica.microbox.inbox / name).write_text(f"---\nfrom: macs\nto: mica\ncreated: 2026-11-03 08:50:01+00:00\nto-conversation: {to}\n---\n\n# Hi\n", encoding="utf-8")

    mail = Mail.from_root(mica.root, CONVERSATION)
    assert mail.inbox().listed == ["1-macs-mica.md"]
    assert mail.other_owner("2-macs-mica.md") == REQUESTER
    assert mail.other_owner("1-macs-mica.md") is None


def test_only_copies_are_not_the_empty_inbox() -> None:
    assert Inbox([], no_reply=["1.md"]).none_line("mica") == "No mail for mica that needs a reply: only mail that needs no reply."


def test_with_a_conversation_the_copies_are_listed_apart_too(mica: Space) -> None:
    mail = Mail.from_root(mica.root, "20261103000000-one")
    (mica.microbox.inbox / "1-macs-mama.md").write_text(COPY, encoding="utf-8")

    assert mail.inbox().no_reply == ["1-macs-mama.md"]


def test_a_message_to_a_conversation_records_its_stamp(mica: Space) -> None:
    Mail.from_root(mica.root, CONVERSATION).send("macs", "# Hi\n", now=NOW, to_conversation=f"{REQUESTER}-dev-claude")

    envelope = Envelope.from_text((mica.microbox.outbox / ID).read_text(encoding="utf-8"))
    assert (envelope.recipient, envelope.from_conversation, envelope.to_conversation) == ("macs", CONVERSATION, REQUESTER)


def test_a_conversation_may_mail_another_of_its_own_microspace(mica: Space) -> None:
    Mail.from_root(mica.root, CONVERSATION).send("mica", "# Hi\n", now=NOW, to_conversation=REQUESTER)

    envelope = Envelope.from_text((mica.microbox.outbox / "20261103091422-mica-mica.md").read_text(encoding="utf-8"))
    assert (envelope.sender, envelope.recipient, envelope.from_conversation, envelope.to_conversation) == ("mica", "mica", CONVERSATION, REQUESTER)


def test_a_message_to_its_own_address_without_a_conversation_is_still_refused(mica: Space) -> None:
    with pytest.raises(MailError, match=r"unless it is to a conversation of it \(mica/<conversation>\)"):
        Mail.from_root(mica.root, CONVERSATION).send("mica", "# Hi\n", now=NOW)


def test_the_coordinator_copy_of_a_message_to_a_conversation_is_for_no_conversation(mica: Space) -> None:
    Mail.from_root(mica.root, CONVERSATION, "arch").send("macs", "# Hi\n", now=NOW, to_conversation=REQUESTER)

    copy = Envelope.from_text((mica.microbox.outbox / "20261103091422-mica-arch.md").read_text(encoding="utf-8"))
    assert (copy.copy_of, copy.to_conversation) == ("macs", None)


def test_a_reply_to_a_message_from_another_conversation_of_its_own_microspace_goes_back_to_it(mica: Space) -> None:
    text = f"---\nfrom: mica\nto: mica\ncreated: 2026-11-03 08:50:01+00:00\nfrom-conversation: {REQUESTER}\nto-conversation: {CONVERSATION}\n---\n\n# Please\n"
    (mica.microbox.inbox / "20261103085001-mica-mica.md").write_text(text, encoding="utf-8")

    Mail.from_root(mica.root, CONVERSATION).reply("20261103085001-mica-mica.md", "# Done\n", now=NOW)

    envelope = Envelope.from_text((mica.microbox.outbox / "20261103091422-mica-mica.md").read_text(encoding="utf-8"))
    assert (envelope.recipient, envelope.from_conversation, envelope.to_conversation) == ("mica", CONVERSATION, REQUESTER)


def test_a_reply_to_its_own_microspace_from_no_conversation_is_refused(mica: Space) -> None:
    (mica.microbox.inbox / "x-mica-mica.md").write_text("---\nfrom: mica\nto: mica\ncreated: 2026-11-03 08:50:01+00:00\n---\n\n# Note\n", encoding="utf-8")

    with pytest.raises(MailError, match="is this microbox's own address"):
        Mail.from_root(mica.root, CONVERSATION).reply("x-mica-mica.md", "# Done\n", now=NOW)


def _agents(mica: Space) -> None:
    (mica.root / CONVOS_DIR / CONVERSATION).mkdir(parents=True)
    (mica.root / CONVOS_DIR / f"{REQUESTER}-boss").mkdir()


def test_send_names_both_agents_after_routing(mica: Space) -> None:
    _agents(mica)
    mail = Mail.from_root(mica.root, CONVERSATION, locate=lambda code: mica.root if code == "macs" else None)

    mail.send("macs", "# Hello\n", now=NOW, to_conversation=CONVERSATION)
    text = (mica.microbox.outbox / ID).read_text(encoding="utf-8")
    assert "from-agent:        mica/130102\n" in text
    assert "to-agent:          macs/130102\n" in text


def test_to_agent_is_the_recipient_the_address_resolves_to(mica: Space) -> None:
    _agents(mica)
    mica.microbox.set_recipient(REQUESTER)
    Mail.from_root(mica.root, locate=lambda code: mica.root).send("macs", "# Hello\n", now=NOW)
    text = (mica.microbox.outbox / ID).read_text(encoding="utf-8")
    assert "to-agent: macs/boss\n" in text
    assert "from-agent" not in text


@pytest.mark.parametrize("locate", [None, lambda code: None])
def test_to_agent_is_left_out_when_nothing_resolves(mica: Space, locate: object) -> None:
    _agents(mica)
    Mail.from_root(mica.root, CONVERSATION, locate=locate).send("macs", "# Hello\n", now=NOW, to_conversation=CONVERSATION)  # type: ignore[arg-type]
    text = (mica.microbox.outbox / ID).read_text(encoding="utf-8")
    assert "to-agent" not in text
    assert "from-agent" in text


def test_the_envelope_reads_the_agents_and_old_mail_has_none() -> None:
    envelope = Envelope.from_text("---\nfrom: a\nto: b\ncreated: c\nfrom-agent: a/x\nto-agent: b/y\n---\n\n# Hi\n")
    assert (envelope.from_agent, envelope.to_agent) == ("a/x", "b/y")
    old = Envelope.from_text("---\nfrom: a\nto: b\ncreated: c\n---\n\n# Hi\n")
    assert (old.from_agent, old.to_agent) == (None, None)


def test_a_listing_that_fails_leaves_the_agents_out(mica: Space, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(root: object) -> str:
        raise routing.ConvoError("MICA can't answer")

    monkeypatch.setattr(routing, "ask_mica", broken)
    Mail.from_root(mica.root, CONVERSATION).send("macs", "# Hello\n", now=NOW)
    assert "agent" not in (mica.microbox.outbox / ID).read_text(encoding="utf-8")


@pytest.mark.parametrize(("requester", "named"), [(REQUESTER, "macs/boss"), (STAMPED, "macs/130102")])
def test_a_reply_names_the_agents_and_falls_back_to_the_recipient_when_the_conversation_is_gone(mica: Space, requester: str, named: str) -> None:
    _agents(mica)
    mica.microbox.set_recipient(CONVERSATION)
    text = f"---\nfrom: macs\nto: mica\ncreated: 2026-11-03 08:50:01+00:00\nfrom-conversation: {requester}\n---\n\n# Please\n"
    (mica.microbox.inbox / ORIGINAL).write_text(text, encoding="utf-8")
    Mail.from_root(mica.root, CONVERSATION, locate=lambda code: mica.root).reply(ORIGINAL, "# Done\n", now=NOW)
    sent = (mica.microbox.outbox / ID).read_text(encoding="utf-8")
    assert "from-agent:" in sent
    assert "to-agent:" in sent and named in sent


def test_a_named_cc_is_a_copy_for_that_one_conversation(mica: Space) -> None:
    _agents(mica)
    Mail.from_root(mica.root, CONVERSATION, locate=lambda code: mica.root).send("macs", "# Hello\n", now=NOW, cc=["arch/boss"])

    sent = sent_envelopes(mica)
    copy = sent["20261103091422-mica-arch.md"]
    assert copy.recipient == "arch" and copy.copy_of == "macs"
    assert copy.to_conversation == REQUESTER and copy.to_agent == "arch/boss"
    assert sent[ID].cc == ("arch/boss",)


def test_a_named_cc_to_the_recipients_own_code_is_still_sent(mica: Space) -> None:
    _agents(mica)
    Mail.from_root(mica.root, CONVERSATION, locate=lambda code: mica.root).send("macs", "# Hello\n", now=NOW, cc=["macs/boss"])

    assert sorted(sent_envelopes(mica)) == ["20261103091422-mica-macs-2.md", ID]


def test_a_named_cc_that_names_no_conversation_is_refused(mica: Space) -> None:
    _agents(mica)

    with pytest.raises(MailError, match="cannot copy to arch/nobody"):
        Mail.from_root(mica.root, CONVERSATION, locate=lambda code: mica.root).send("macs", "# Hello\n", now=NOW, cc=["arch/nobody"])

    assert mica.names(mica.microbox.outbox) == []


@pytest.mark.parametrize("locate", [None, lambda code: None])
def test_a_named_cc_to_a_microspace_that_cannot_be_found_is_refused(mica: Space, locate: object) -> None:
    with pytest.raises(MailError, match="can't be found"):
        Mail.from_root(mica.root, locate=locate).send("macs", "# Hello\n", now=NOW, cc=["arch/boss"])  # type: ignore[arg-type]


def test_a_cc_with_a_bad_conversation_name_is_refused(mica: Space) -> None:
    with pytest.raises(MailError, match="cannot copy to 'arch/ x'"):
        Mail.from_root(mica.root).send("macs", "# Hello\n", now=NOW, cc=["arch/ x"])


def test_keep_marks_an_inbox_message_once(mica: Space, mail: Mail) -> None:
    path = mica.microbox.inbox / ID
    path.write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert mail.kept_among([ID]) == []

    mail.keep(ID)
    mail.keep(ID)

    assert path.read_text(encoding="utf-8").count("kept: true") == 1
    assert Envelope.from_text(path.read_text(encoding="utf-8")).kept
    assert mail.kept_among([ID]) == [ID]
    assert mail.check() == [ID]
    assert mica.names(mica.microbox.inbox) == [ID]


def test_an_archive_waits_for_a_keep_and_so_nothing_is_left_in_the_inbox(mica: Space, mail: Mail, monkeypatch: pytest.MonkeyPatch) -> None:
    path = mica.microbox.inbox / ID
    path.write_text(envelope_text("macs", "mica"), encoding="utf-8")
    racer = threading.Thread(target=mail.archive, args=(ID,))
    waited: list[bool] = []
    real = replace_whole

    def write_while_an_archive_tries(data: bytes, target: Path) -> None:
        racer.start()
        racer.join(0.3)
        waited.append(racer.is_alive())
        real(data, target)

    monkeypatch.setattr(mail_module, "replace_whole", write_while_an_archive_tries)
    mail.keep(ID)
    racer.join(5)

    assert waited == [True]
    assert mica.names(mica.microbox.inbox) == []
    assert Envelope.from_text((mica.microbox.archive / ID).read_text(encoding="utf-8")).kept


def test_keep_and_archive_are_logged(mica: Space, mail: Mail, caplog: pytest.LogCaptureFixture) -> None:
    (mica.microbox.inbox / ID).write_text(envelope_text("macs", "mica"), encoding="utf-8")

    with caplog.at_level("INFO", logger="fx_macromail.mail"):
        mail.keep(ID)
        mail.archive(ID)

    assert [record.getMessage() for record in caplog.records] == [f"kept {ID}", f"archived {ID} as {ID} (kept)"]


def test_keep_refuses_what_is_not_in_the_inbox_or_has_no_envelope(mica: Space, mail: Mail) -> None:
    (mica.microbox.inbox / "bad.md").write_text("no header\n", encoding="utf-8")

    with pytest.raises(MailError, match="there is no nothing.md in the inbox"):
        mail.keep("nothing.md")

    with pytest.raises(MailError, match="cannot keep bad.md"):
        mail.keep("bad.md")
