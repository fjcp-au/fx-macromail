import os
import time

from collections.abc import Callable, Iterator
from contextlib      import contextmanager
from pathlib         import Path

import pytest

from conftest import Recorder, Space, Spaces, envelope_text, write_config

from fx_macromail.confined   import folder
from fx_macromail.deliverer  import HoldError, HoldReason, copy_into
from fx_macromail.microbox   import STALE_PART_SECONDS
from fx_macromail.protocol   import Delivered, Held, InboxMessage, MicroboxStatus, Microboxes, Withdrawn
from fx_macromail.scanner    import Mover


ID = "20261031094458-mica-macs.md"


@pytest.fixture
def mica(spaces: Spaces) -> Space:
    return spaces.new("mica", "mica")


@pytest.fixture
def macs(spaces: Spaces) -> Space:
    return spaces.new("macs", "macs")


@contextmanager
def unreadable(path: Path) -> Iterator[None]:
    mode = path.stat().st_mode
    path.chmod(0)

    try:
        yield

    finally:
        path.chmod(mode)


def held(recorder: Recorder) -> list[tuple[str, str]]:
    return [(message.id, message.reason) for message in recorder.of(Held)]


def states(recorder: Recorder) -> list[str]:
    return [status.state for status in recorder.last_report()]


def counts(recorder: Recorder, index: int = 0) -> tuple[int, int]:
    status = recorder.last_report()[index]
    return status.waiting, status.held


class TestDelivery:
    def test_a_settled_message_is_delivered_and_archived(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        text = envelope_text("mica", "macs")
        mica.post(ID, text)

        mover.load([mica.root, macs.root])
        assert recorder.of(Delivered) == []
        assert counts(recorder) == (1, 0)

        mover.scan()
        [delivered] = recorder.of(Delivered)

        assert (delivered.id, delivered.from_, delivered.to) == (ID, "mica", "macs")
        assert delivered.from_path == str(mica.microbox.archive / ID)
        assert delivered.to_path   == str(macs.microbox.inbox / ID)
        assert delivered.at.startswith("20") and delivered.at[-6] in "+-"
        assert (macs.microbox.inbox / ID).read_text(encoding="utf-8") == text
        assert (mica.microbox.archive / ID).read_text(encoding="utf-8") == text
        assert mica.names(mica.microbox.outbox) == []
        assert macs.names(macs.microbox.inbox) == [ID]
        assert counts(recorder) == (0, 0)

    def test_a_changing_file_waits_until_it_settles(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        message = mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])

        with message.open("a", encoding="utf-8") as file:
            file.write("More.\n")

        mover.scan()
        assert recorder.of(Delivered) == []

        mover.scan()
        assert len(recorder.of(Delivered)) == 1
        assert (macs.microbox.inbox / ID).read_text(encoding="utf-8").endswith("More.\n")

    def test_messages_go_in_name_order(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        for name in ("b.md", "a.md", "c.md"):
            mica.post(name, envelope_text("mica", "macs"))

        mover.load([mica.root, macs.root])
        mover.scan()
        assert [message.id for message in recorder.of(Delivered)] == ["a.md", "b.md", "c.md"]

    def test_only_plain_md_files_are_messages(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        outbox = mica.microbox.outbox
        mica.post(".draft.md", envelope_text("mica", "macs"))
        mica.post("notes.txt", envelope_text("mica", "macs"))
        (outbox / "folder.md").mkdir()
        (outbox / "link.md").symlink_to(outbox / ".draft.md")

        mover.load([mica.root, macs.root])
        mover.scan()

        assert recorder.of(Delivered) == []
        assert counts(recorder) == (0, 0)
        assert macs.names(macs.microbox.inbox) == []

    def test_a_locked_recipient_still_receives(self, recorder: Recorder, mica: Space, macs: Space) -> None:
        owner = Mover(Recorder())
        owner.load([macs.root])

        mover = Mover(recorder)
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])
        mover.scan()

        assert states(recorder) == ["ok", "locked"]
        assert macs.names(macs.microbox.inbox) == [ID]
        mover.close()
        owner.close()

    def test_a_first_message_from_another_conversation_writes_nothing_to_the_reports_folder(self, mover: Mover, mica: Space, macs: Space, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        # The old run log went under $HOME/.local/state and ignored XDG_STATE_HOME, so the home assertion is the one that bites.
        state = tmp_path / "state"
        monkeypatch.setenv("XDG_STATE_HOME", str(state))
        agent = macs.root / ".microspace" / "agents" / "2026-11-20-065200+1100-helper"
        agent.mkdir(parents=True)
        (agent / "meta.json").write_text('{"starter": "arch/2026-11-20-065100+1100"}', encoding="utf-8")
        text = envelope_text("mica", "macs").replace("\n---\n\n", "\nfrom-conversation: 2026-11-20-065000+1100\nto-conversation: 2026-11-20-065200+1100\n---\n\n", 1)
        mica.post(ID, text)

        mover.load([mica.root, macs.root])
        mover.scan()

        assert macs.names(macs.microbox.inbox) == [ID]
        assert not state.exists()
        assert not (home / ".local").exists()

    def test_the_mover_copies_rather_than_moves(self, mover: Mover, mica: Space, macs: Space) -> None:
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])
        mover.scan()

        assert (macs.microbox.inbox / ID).stat().st_ino != (mica.microbox.archive / ID).stat().st_ino
        assert [name for name in os.listdir(macs.microbox.inbox) if name.endswith(".part")] == []


class TestCrashRecovery:
    @pytest.mark.parametrize("folder", ["inbox", "archive"])
    def test_an_identical_copy_at_the_recipient_counts_as_delivered(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space, folder: str) -> None:
        text = envelope_text("mica", "macs")
        mica.post(ID, text)
        copy = macs.microbox.directory / folder / ID
        copy.write_text(text, encoding="utf-8")
        before = copy.stat().st_mtime_ns

        mover.load([mica.root, macs.root])
        mover.scan()

        [delivered] = recorder.of(Delivered)
        assert delivered.to_path == str(copy)
        assert copy.stat().st_mtime_ns == before
        assert mica.names(mica.microbox.outbox) == []
        assert mica.names(mica.microbox.archive) == [ID]

    def test_an_identical_copy_in_the_senders_archive_is_replaced(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        text = envelope_text("mica", "macs")
        mica.post(ID, text)
        (mica.microbox.archive / ID).write_text(text, encoding="utf-8")

        mover.load([mica.root, macs.root])
        mover.scan()

        assert len(recorder.of(Delivered)) == 1
        assert macs.names(macs.microbox.inbox) == [ID]

    def test_stale_part_files_are_swept_once(self, mover: Mover, macs: Space) -> None:
        box   = macs.microbox
        stale = [box.inbox / f".{ID}.1.part", box.outbox / f".{ID}.2.part", box.space / ".config.local.toml.3.part"]
        fresh = box.inbox / ".other.md.2.part"
        old   = time.time() - STALE_PART_SECONDS - 5

        for part in stale:
            part.write_text("half", encoding="utf-8")
            os.utime(part, (old, old))

        fresh.write_text("half", encoding="utf-8")

        mover.load([macs.root])
        assert not any(part.exists() for part in stale)
        assert fresh.exists()

        os.utime(fresh, (old, old))
        mover.scan()
        assert fresh.exists()


class TestHolds:
    @pytest.mark.parametrize(("text", "reason", "detail"), [
        ("no envelope\n",                   HoldReason.BAD_ENVELOPE,    "no front matter"),
        ("---\nfrom: mica\nto: macs\n---\n", HoldReason.BAD_ENVELOPE,    "missing created"),
        (envelope_text("macs", "mica"),     HoldReason.WRONG_SENDER,    "from is 'macs', but this outbox belongs to 'mica'"),
        (envelope_text("mica", "isos"),     HoldReason.UNKNOWN_ADDRESS, "no microbox has the address 'isos'"),
        (envelope_text("mica", "mica"),     HoldReason.SELF_ADDRESSED,  "to is the sender's own address 'mica'"),
        (envelope_text("mica", "macs, x"),  HoldReason.UNKNOWN_ADDRESS, "'macs, x'"),
    ])
    def test_undeliverable_messages_are_held(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space, text: str, reason: HoldReason, detail: str) -> None:
        mica.post(ID, text)
        mover.load([mica.root, macs.root])
        mover.scan()

        [hold] = recorder.of(Held)
        assert (hold.id, hold.path, hold.reason) == (ID, str(mica.microbox.outbox / ID), reason)
        assert hold.detail is not None and detail in hold.detail
        assert mica.names(mica.microbox.outbox) == [ID]
        assert counts(recorder) == (0, 1)

    def test_a_recipient_with_a_broken_config_is_down(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mover.load([mica.root, macs.root])
        write_config(macs, "[mail]\naddress = ")
        mover.load([mica.root, macs.root])
        mica.post(ID, envelope_text("mica", "macs"))

        mover.scan()
        mover.scan()

        assert held(recorder) == [(ID, "recipient-down")]
        assert recorder.of(Held)[0].detail == f"{macs.path} is bad-config"

    def test_a_recipient_with_a_duplicate_address_is_down(self, mover: Mover, recorder: Recorder, spaces: Spaces, mica: Space, macs: Space) -> None:
        twin = spaces.new("twin", "macs")
        mica.post(ID, envelope_text("mica", "macs"))

        mover.load([mica.root, macs.root, twin.root])
        mover.scan()

        assert held(recorder) == [(ID, "recipient-down")]
        assert recorder.of(Held)[0].detail == "'macs' is claimed by more than one microbox"

    def test_a_renamed_recipient_does_not_receive_its_old_mail(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mover.load([mica.root, macs.root])
        write_config(macs, '[mail]\naddress = "arch"\n')
        mover.load([mica.root, macs.root])
        mica.post(ID, envelope_text("mica", "macs"))

        mover.scan()
        mover.scan()

        assert held(recorder) == [(ID, "unknown-address")]

    @pytest.mark.parametrize(("owner", "folder", "where"), [
        ("mica", "archive", "the sender's archive"),
        ("macs", "inbox",   "the recipient's inbox"),
        ("macs", "archive", "the recipient's archive"),
    ])
    def test_a_different_file_with_the_same_name_is_a_collision(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space, owner: str, folder: str, where: str) -> None:
        space = {"mica": mica, "macs": macs}[owner]
        (space.microbox.directory / folder / ID).write_text("someone else's\n", encoding="utf-8")
        mica.post(ID, envelope_text("mica", "macs"))

        mover.load([mica.root, macs.root])
        mover.scan()

        [hold] = recorder.of(Held)
        assert (hold.reason, hold.detail) == ("collision", f"{where} already has a different {ID}")
        assert mica.names(mica.microbox.outbox) == [ID]

    def test_a_file_appearing_during_delivery_is_a_collision(self, tmp_path: Path) -> None:
        target = tmp_path / ID
        target.write_text("first", encoding="utf-8")

        with pytest.raises(HoldError) as caught, folder(tmp_path.parent, tmp_path.name) as fd:
            copy_into(b"second", fd, ID)

        assert caught.value.reason is HoldReason.COLLISION
        assert target.read_text(encoding="utf-8") == "first"
        assert os.listdir(tmp_path) == [ID]

    def test_an_unreadable_message_is_an_io_error(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        message = mica.post(ID, envelope_text("mica", "macs"))

        with unreadable(message):
            mover.load([mica.root, macs.root])
            mover.scan()

        [hold] = recorder.of(Held)
        assert hold.reason == "io-error"
        assert hold.detail is not None and "Permission denied" in hold.detail

    def test_an_archive_failure_leaves_the_message_to_recover(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])

        with unreadable(mica.microbox.archive):
            mica.microbox.archive.chmod(0o500)
            mover.scan()

        assert held(recorder) == [(ID, "io-error")]
        assert macs.names(macs.microbox.inbox) == [ID]

        mover.scan()
        assert len(recorder.of(Delivered)) == 1
        assert mica.names(mica.microbox.archive) == [ID]

    def test_a_hold_is_reported_once_per_reason(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        message = mica.post(ID, envelope_text("mica", "isos"))
        mover.load([mica.root, macs.root])

        mover.scan()
        mover.scan()
        assert held(recorder) == [(ID, "unknown-address")]

        message.write_text(envelope_text("mica", "mica", body="Edited at length.\n"), encoding="utf-8")
        mover.scan()
        assert counts(recorder) == (0, 1)

        mover.scan()
        assert held(recorder) == [(ID, "unknown-address"), (ID, "self-addressed")]

    def test_a_held_message_goes_through_once_its_recipient_opens(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root])
        mover.scan()
        assert held(recorder) == [(ID, "unknown-address")]

        mover.load([mica.root, macs.root])
        assert len(recorder.of(Delivered)) == 1
        assert recorder.of(Withdrawn) == []
        assert counts(recorder) == (0, 0)


class TestWithdrawals:
    def test_a_held_message_removed_from_the_outbox_is_withdrawn(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        message = mica.post(ID, envelope_text("mica", "isos"))
        mover.load([mica.root])
        mover.scan()

        message.unlink()
        mover.scan()

        assert [(withdrawn.id, withdrawn.path) for withdrawn in recorder.of(Withdrawn)] == [(ID, str(message))]
        assert counts(recorder) == (0, 0)

    def test_a_waiting_message_removed_from_the_outbox_is_just_forgotten(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        message = mica.post(ID, envelope_text("mica", "isos"))
        mover.load([mica.root])
        assert counts(recorder) == (1, 0)

        message.unlink()
        mover.scan()

        assert recorder.of(Withdrawn) == []
        assert counts(recorder) == (0, 0)

    def test_held_messages_are_withdrawn_when_their_microbox_leaves(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, envelope_text("mica", "isos"))
        mover.load([mica.root, macs.root])
        mover.scan()

        mover.load([macs.root])
        assert [withdrawn.id for withdrawn in recorder.of(Withdrawn)] == [ID]
        assert [status.path for status in recorder.last_report()] == [macs.path]

    def test_held_messages_are_withdrawn_when_their_microbox_goes_missing(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        mica.post(ID, envelope_text("mica", "isos"))
        mover.load([mica.root])
        mover.scan()

        mica.root.rename(mica.root.with_name("moved"))
        mover.scan()

        assert [withdrawn.id for withdrawn in recorder.of(Withdrawn)] == [ID]
        assert states(recorder) == ["missing"]

    def test_an_unreadable_outbox_is_skipped_without_withdrawing(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        mica.post(ID, envelope_text("mica", "isos"))
        mover.load([mica.root])
        mover.scan()

        with unreadable(mica.microbox.outbox):
            mover.scan()

        assert recorder.of(Withdrawn) == []
        assert counts(recorder) == (0, 1)


class TestMicroboxStates:
    def test_every_state_at_load(self, mover: Mover, recorder: Recorder, spaces: Spaces, mica: Space) -> None:
        broken = spaces.new("broken", "brkn")
        one    = spaces.new("one", "twin")
        two    = spaces.new("two", "twin")
        taken  = spaces.new("taken", "tkn")
        write_config(broken, "[mail]\naddress = 7\n")

        owner = Mover(Recorder())
        owner.load([taken.root])
        mover.load([mica.root, broken.root, one.root, two.root, taken.root])
        owner.close()

        assert recorder.last_report() == [
            MicroboxStatus(path=mica.path,   address="mica", state="ok",                                                                 waiting=0, held=0, inbox=0),
            MicroboxStatus(path=broken.path,                 state="bad-config",        detail=f"{broken.microbox.config_path}: the address must be a string, not int", waiting=0, held=0, inbox=0),
            MicroboxStatus(path=one.path,    address="twin", state="duplicate-address", detail=f"also claimed by {two.path}",           waiting=0, held=0, inbox=0),
            MicroboxStatus(path=two.path,    address="twin", state="duplicate-address", detail=f"also claimed by {one.path}",           waiting=0, held=0, inbox=0),
            MicroboxStatus(path=taken.path,  address="tkn",  state="locked",            detail="another mover holds the lock",           waiting=0, held=0, inbox=0),
        ]

        mover.scan()
        assert states(recorder)[4] == "ok"

    def test_a_microbox_that_disappears_is_missing_and_down(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mover.load([mica.root, macs.root])
        macs.microbox.directory.rename(macs.root / "old-microbox")
        mica.post(ID, envelope_text("mica", "macs"))

        mover.scan()
        mover.scan()

        assert recorder.last_report()[1] == MicroboxStatus(path=macs.path, address="macs", state="missing", detail=f"{macs.microbox.directory} no longer exists", waiting=0, held=0, inbox=0)
        assert held(recorder) == [(ID, "recipient-down")]
        assert not macs.microbox.exists()

    def test_a_duplicate_address_neither_sends_nor_receives(self, mover: Mover, recorder: Recorder, spaces: Spaces, mica: Space) -> None:
        one = spaces.new("one", "twin")
        two = spaces.new("two", "twin")
        one.post(ID, envelope_text("twin", "mica"))

        mover.load([mica.root, one.root, two.root])
        mover.scan()

        assert one.names(one.microbox.outbox) == [ID]
        assert recorder.of(Held) == []

        write_config(one, '[mail]\naddress = "solo"\n')
        mover.load([mica.root, one.root, two.root])
        assert states(recorder) == ["ok", "ok", "ok"]

    def test_a_microbox_that_cannot_be_set_up_is_a_bad_config(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        mica.microbox.inbox.rmdir()

        with unreadable(mica.microbox.directory):
            mica.microbox.directory.chmod(0o500)
            mover.load([mica.root])

        [status] = recorder.last_report()
        assert status.state == "bad-config"
        assert status.detail is not None and status.detail.startswith("cannot set up the microbox")

        mover.scan()
        assert states(recorder) == ["ok"]
        assert mica.microbox.inbox.is_dir()

    def test_configs_are_read_at_load_not_at_each_scan(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        mover.load([mica.root])
        write_config(mica, '[mail]\naddress = "mica2"\n')

        mover.scan()
        assert recorder.last_report()[0].address == "mica"

        mover.load([mica.root])
        assert recorder.last_report()[0].address == "mica2"

    def test_missing_folders_are_recreated(self, mover: Mover, mica: Space) -> None:
        mover.load([mica.root])
        mica.microbox.archive.rmdir()

        mover.scan()
        assert mica.microbox.archive.is_dir()

    def test_reports_only_on_change(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        mover.load([mica.root])
        mover.scan()
        mover.load([mica.root])
        assert len(recorder.of(Microboxes)) == 2

        mica.post(ID, envelope_text("mica", "isos"))
        mover.scan()
        assert len(recorder.of(Microboxes)) == 3

    def test_repeated_paths_are_covered_once(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        mover.load([mica.root, mica.root])
        assert states(recorder) == ["ok"]
        assert [box.path for box in mover.boxes] == [mica.root]


class TestLocks:
    def test_two_movers_contend_for_one_outbox(self, mica: Space, macs: Space) -> None:
        first, second = Recorder(), Recorder()
        one, two      = Mover(first), Mover(second)
        mica.post(ID, envelope_text("mica", "macs"))

        one.load([mica.root, macs.root])
        two.load([mica.root, macs.root])
        assert states(first)  == ["ok", "ok"]
        assert states(second) == ["locked", "locked"]

        two.scan()
        one.scan()
        assert second.of(Delivered) == []
        assert len(first.of(Delivered)) == 1

        one.close()
        two.scan()
        assert states(second) == ["ok", "ok"]
        two.close()

    def test_a_microbox_no_longer_found_releases_its_lock(self, mover: Mover, mica: Space, macs: Space) -> None:
        other = Recorder()
        mover.load([mica.root, macs.root])
        mover.load([macs.root])

        rival = Mover(other)
        rival.load([mica.root])
        assert states(other) == ["ok"]
        rival.close()

    def test_close_releases_every_lock(self, recorder: Recorder, mica: Space) -> None:
        mover = Mover(recorder)
        mover.load([mica.root])
        mover.close()

        rival = Mover(recorder)
        rival.load([mica.root])
        assert states(recorder) == ["ok"]
        rival.close()


REPLY = "---\nfrom: mica\nto: {to}\ncreated: 2026-11-03\nin-reply-to: 20261103085001-macs-mica.md\nthread-length: 2\n---\n\n# Backlog summary\n"


def inboxes(recorder: Recorder) -> dict[str, int]:
    return {status.address or status.path: status.inbox for status in recorder.last_report()}


class TestThreadsAndInboxes:
    def test_delivered_names_the_subject_and_the_original(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, REPLY.format(to="macs"))
        mover.load([mica.root, macs.root])
        mover.scan()

        [delivered] = recorder.of(Delivered)
        assert (delivered.subject, delivered.in_reply_to) == ("Backlog summary", "20261103085001-macs-mica.md")

    def test_delivered_omits_what_a_message_lacks(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, envelope_text("mica", "macs", body="No heading.\n"))
        mover.load([mica.root, macs.root])
        mover.scan()

        [delivered] = recorder.of(Delivered)
        assert '"subject"' not in delivered.to_line() and '"in_reply_to"' not in delivered.to_line()

    def test_delivered_carries_what_fx_macroscope_routes_by(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        text = "---\nfrom: mica\nto: macs\ncreated: 2026-11-06\nfrom-conversation: mine\nto-conversation: theirs\n---\n\n# Done\n"
        mica.post(ID, text)
        mover.load([mica.root, macs.root])
        macs.microbox.set_recipient("nominee")
        mover.scan()

        [delivered] = recorder.of(Delivered)
        assert (delivered.to_microbox, delivered.recipient, delivered.from_conversation, delivered.to_conversation) == (macs.path, "nominee", "mine", "theirs")
        assert delivered.nominated is False and '"nominated":false' in delivered.to_line()

    def test_delivered_says_whether_the_recipient_was_nominated(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])
        macs.microbox.set_recipient("nominee", nominated=True)
        mover.scan()

        [delivered] = recorder.of(Delivered)
        assert (delivered.recipient, delivered.nominated) == ("nominee", True)

    def test_delivered_without_conversations_still_names_the_recipient_microbox(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])
        mover.scan()

        [delivered] = recorder.of(Delivered)
        assert (delivered.to_microbox, delivered.recipient, delivered.from_conversation, delivered.to_conversation) == (macs.path, None, None, None)
        assert delivered.nominated is None and '"nominated"' not in delivered.to_line()

    def test_a_local_config_broken_before_the_scan_names_no_recipient(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])
        write_config(macs, "[mail]\nrecipient = 7\n", local=True)
        mover.scan()

        [delivered] = recorder.of(Delivered)
        assert (delivered.to_microbox, delivered.recipient) == (macs.path, None)

    def test_held_names_the_subject_and_the_original(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, REPLY.format(to="isos"))
        mover.load([mica.root, macs.root])
        mover.scan()

        [hold] = recorder.of(Held)
        assert (hold.reason, hold.subject, hold.in_reply_to) == (HoldReason.UNKNOWN_ADDRESS, "Backlog summary", "20261103085001-macs-mica.md")

    def test_an_io_error_hold_still_names_the_subject(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, REPLY.format(to="macs"))
        mover.load([mica.root, macs.root])

        with unreadable(macs.microbox.inbox):
            mover.scan()

        [hold] = recorder.of(Held)
        assert (hold.reason, hold.subject) == (HoldReason.IO_ERROR, "Backlog summary")

    def test_a_bad_envelope_hold_has_no_subject(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, "# Just a heading\n")
        mover.load([mica.root, macs.root])
        mover.scan()

        [hold] = recorder.of(Held)
        assert (hold.reason, hold.subject, hold.in_reply_to) == (HoldReason.BAD_ENVELOPE, None, None)

    def test_the_inbox_count_follows_deliveries_and_archiving(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])
        assert inboxes(recorder) == {"mica": 0, "macs": 0}

        mover.scan()
        assert inboxes(recorder) == {"mica": 0, "macs": 1}

        (macs.microbox.inbox / ID).rename(macs.microbox.archive / ID)
        mover.scan()
        assert inboxes(recorder) == {"mica": 0, "macs": 0}

    def test_the_inbox_count_ignores_what_is_not_a_message(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        for name in (".a.md.1.part", "notes.txt", "b.md"):
            (mica.microbox.inbox / name).write_text("x", encoding="utf-8")

        mover.load([mica.root])
        assert inboxes(recorder) == {"mica": 1}

    def test_the_inbox_is_counted_whatever_the_state(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        (mica.microbox.inbox / ID).write_text("x", encoding="utf-8")
        write_config(mica, "[mail]\naddress = 7\n")

        mover.load([mica.root])
        [status] = recorder.last_report()
        assert (status.state, status.inbox) == ("bad-config", 1)

    def test_an_unreadable_inbox_counts_as_empty(self, mover: Mover, recorder: Recorder, mica: Space) -> None:
        (mica.microbox.inbox / ID).write_text("x", encoding="utf-8")

        with unreadable(mica.microbox.inbox):
            mover.load([mica.root])

        assert inboxes(recorder) == {"mica": 0}


ROUTED = "---\nfrom: mica\nto: macs\ncreated: 2026-11-06\nfrom-conversation: mine\nto-conversation: theirs\n---\n\n# Done\n"


def routing(recorder: Recorder, address: str) -> list[InboxMessage]:
    return next(status.inbox_messages for status in recorder.last_report() if status.address == address)


def recipient_of(recorder: Recorder, address: str) -> str | None:
    return next(status.recipient for status in recorder.last_report() if status.address == address)


def standing_of(recorder: Recorder, address: str) -> tuple[str | None, bool | None]:
    return next((status.recipient, status.nominated) for status in recorder.last_report() if status.address == address)


class TestRouting:
    def test_each_inbox_message_reports_its_routing_oldest_first(self, mover: Mover, recorder: Recorder, macs: Space) -> None:
        (macs.microbox.inbox / "20261106000002-mica-macs.md").write_text(ROUTED, encoding="utf-8")
        (macs.microbox.inbox / "20261106000001-isos-macs.md").write_text(envelope_text("isos", "macs"), encoding="utf-8")
        (macs.microbox.inbox / "20261106000003-bad-macs.md").write_text("no front matter\n", encoding="utf-8")
        mover.load([macs.root])

        assert routing(recorder, "macs") == [
            InboxMessage("20261106000001-isos-macs.md"),
            InboxMessage("20261106000002-mica-macs.md", "mine", "theirs", subject="Done"),
            InboxMessage("20261106000003-bad-macs.md"),
        ]

    def test_a_delivery_reports_its_routing_in_the_inbox(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, ROUTED)
        mover.load([mica.root, macs.root])
        mover.scan()

        assert routing(recorder, "macs") == [InboxMessage(ID, "mine", "theirs", subject="Done")]

    def test_an_urgent_message_is_reported_urgent_in_the_inbox_and_on_delivery(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, ROUTED.replace("---\n\n", "urgent: true\n---\n\n"))
        mover.load([mica.root, macs.root])
        mover.scan()

        assert routing(recorder, "macs") == [InboxMessage(ID, "mine", "theirs", True, "Done")]
        assert [message.urgent for message in recorder.of(Delivered)] == [True]

    def test_a_kept_message_is_reported_kept_in_the_inbox(self, mover: Mover, recorder: Recorder, macs: Space) -> None:
        (macs.microbox.inbox / ID).write_text(ROUTED.replace("---\n\n", "kept: true\n---\n\n"), encoding="utf-8")
        mover.load([macs.root])

        assert routing(recorder, "macs") == [InboxMessage(ID, "mine", "theirs", subject="Done", kept=True)]

    def test_a_low_message_is_reported_low_in_the_inbox_and_on_delivery(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, ROUTED.replace("---\n\n", "low: true\n---\n\n"))
        mover.load([mica.root, macs.root])
        mover.scan()

        assert routing(recorder, "macs") == [InboxMessage(ID, "mine", "theirs", subject="Done", low=True)]
        assert [message.low for message in recorder.of(Delivered)] == [True]

    def test_the_routing_follows_an_edit_and_an_archive(self, mover: Mover, recorder: Recorder, macs: Space) -> None:
        message = macs.microbox.inbox / ID
        message.write_text(envelope_text("mica", "macs"), encoding="utf-8")
        mover.load([macs.root])
        assert routing(recorder, "macs") == [InboxMessage(ID)]

        message.write_text(ROUTED, encoding="utf-8")
        os.utime(message, ns=(time.time_ns() + 10**9, time.time_ns() + 10**9))
        mover.scan()
        assert routing(recorder, "macs") == [InboxMessage(ID, "mine", "theirs", subject="Done")]

        message.rename(macs.microbox.archive / ID)
        mover.scan()
        assert routing(recorder, "macs") == []

    def test_an_unchanged_message_is_not_read_again(self, mover: Mover, recorder: Recorder, macs: Space) -> None:
        message = macs.microbox.inbox / ID
        message.write_text(ROUTED, encoding="utf-8")
        mover.load([macs.root])

        with unreadable(message):
            mover.scan()

        assert routing(recorder, "macs") == [InboxMessage(ID, "mine", "theirs", subject="Done")]

    def test_a_message_that_cannot_be_read_is_listed_without_routing(self, mover: Mover, recorder: Recorder, macs: Space) -> None:
        message = macs.microbox.inbox / ID
        message.write_text(ROUTED, encoding="utf-8")

        with unreadable(message):
            mover.load([macs.root])

        assert routing(recorder, "macs") == [InboxMessage(ID)]

    def test_a_microbox_no_longer_found_is_forgotten(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        (macs.microbox.inbox / ID).write_text(ROUTED, encoding="utf-8")
        mover.load([mica.root, macs.root])
        mover.load([mica.root])

        assert [status.address for status in recorder.last_report()] == ["mica"]
        assert mover._inboxes == {}

    def test_the_recipient_is_reported_and_followed_without_a_restart(self, mover: Mover, recorder: Recorder, macs: Space) -> None:
        mover.load([macs.root])
        assert recipient_of(recorder, "macs") is None

        macs.microbox.set_recipient("one")
        mover.scan()
        assert recipient_of(recorder, "macs") == "one"

        macs.microbox.set_recipient(None)
        mover.scan()
        assert recipient_of(recorder, "macs") is None

    def test_nominated_follows_set_follow_and_release(self, mover: Mover, recorder: Recorder, macs: Space) -> None:
        for id in ("one", "two"):
            (macs.root / ".microspace" / "convos" / id).mkdir(parents=True)

        mover.load([macs.root])
        assert standing_of(recorder, "macs") == (None, None)
        assert '"nominated"' not in recorder.of(Microboxes)[-1].to_line()

        steps: list[tuple[Callable[[], object], tuple[str | None, bool | None]]] = [
            (lambda: macs.microbox.follow("one"),   ("one", False)),
            (lambda: macs.microbox.nominate("one"), ("one", True)),
            (lambda: macs.microbox.follow("two"),   ("one", True)),
            (lambda: macs.microbox.release("two"),  ("one", True)),
            (lambda: macs.microbox.release("one"),  ("one", False)),
            (lambda: macs.microbox.follow("two"),   ("two", False)),
            (lambda: macs.microbox.set_recipient(None), (None, None)),
        ]

        for step, standing in steps:
            step()
            mover.scan()
            assert standing_of(recorder, "macs") == standing

    @pytest.mark.parametrize("stored", ["2026-11-03-100834+1100", "2026-11-03-100834+1100-dev-claude", "2026-11-03-100834+1100-stale"])
    def test_the_recipient_is_reported_by_its_stamp_through_a_rename(self, mover: Mover, recorder: Recorder, macs: Space, stored: str) -> None:
        convos = macs.microbox.root / ".microspace" / "convos"
        for id in ("2026-11-03-100834+1100-dev-claude", "2026-11-11-090000+1100"):
            (convos / id).mkdir(parents=True)

        macs.microbox.set_recipient(stored, nominated=True)
        mover.load([macs.root])
        assert standing_of(recorder, "macs") == ("2026-11-03-100834+1100", True)

        (convos / "2026-11-03-100834+1100-dev-claude").rename(convos / "2026-11-03-100834+1100-microprotocol")
        assert not macs.microbox.follow("2026-11-11-090000+1100")
        mover.scan()
        assert standing_of(recorder, "macs") == ("2026-11-03-100834+1100", True)

    def test_delivered_and_inbox_routing_report_the_agents(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        agents = "from-agent: mica/boss\nto-agent: macs/comms\n---"
        mica.post(ID, envelope_text("mica", "macs").replace("---\n\n", f"{agents}\n\n", 1))
        mover.load([mica.root, macs.root])
        mover.scan()

        [delivered] = recorder.of(Delivered)
        assert (delivered.from_agent, delivered.to_agent) == ("mica/boss", "macs/comms")
        assert [(m.from_agent, m.to_agent) for m in routing(recorder, "macs")] == [("mica/boss", "macs/comms")]

    def test_delivered_and_inbox_routing_report_conversations_by_stamp(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        conversations = "from-conversation: 2026-11-03-100834+1100-dev-claude\nto-conversation: 2026-11-04-000000+1100-x\n---"
        mica.post(ID, envelope_text("mica", "macs").replace("---\n\n", f"{conversations}\n\n", 1))
        mover.load([mica.root, macs.root])
        mover.scan()

        [delivered] = recorder.of(Delivered)
        assert (delivered.from_conversation, delivered.to_conversation) == ("2026-11-03-100834+1100", "2026-11-04-000000+1100")
        assert [(m.from_conversation, m.to_conversation) for m in routing(recorder, "macs")] == [("2026-11-03-100834+1100", "2026-11-04-000000+1100")]

    def test_a_broken_local_config_reports_no_nomination(self, mover: Mover, recorder: Recorder, macs: Space) -> None:
        macs.microbox.set_recipient("one", nominated=True)
        mover.load([macs.root])
        assert standing_of(recorder, "macs") == ("one", True)

        write_config(macs, '[mail]\nrecipient = "one"\nnominated = 7\n', local=True)
        mover.scan()
        assert standing_of(recorder, "macs") == (None, None)

    def test_an_unchanged_config_is_not_read_again(self, mover: Mover, recorder: Recorder, macs: Space) -> None:
        macs.microbox.set_recipient("one")
        mover.load([macs.root])

        with unreadable(macs.microbox.config_path):
            mover.scan()

        assert recipient_of(recorder, "macs") == "one"

    def test_a_recipient_whose_config_breaks_or_goes_is_none(self, mover: Mover, recorder: Recorder, macs: Space) -> None:
        macs.microbox.set_recipient("one")
        mover.load([macs.root])

        write_config(macs, "[mail]\nrecipient = 7\n", local=True)
        mover.scan()
        assert recipient_of(recorder, "macs") is None

        write_config(macs, '[mail]\nrecipient = "two"\n', local=True)
        mover.scan()
        assert recipient_of(recorder, "macs") == "two"

        macs.microbox.local_config_path.unlink()
        mover.scan()
        assert recipient_of(recorder, "macs") is None


def test_a_message_to_a_conversation_of_its_own_microspace_is_delivered_to_its_own_inbox(mover: Mover, recorder: Recorder, mica: Space) -> None:
    text = "---\nfrom:            mica\nto:              mica\ncreated:         2026-10-31T09:44:58+11:00\nfrom-conversation: 2026-11-07-100000+1100\nto-conversation: 2026-11-07-212456+1100\n---\n\nHello.\n"
    mica.post(ID, text)

    mover.load([mica.root])
    mover.scan()
    [delivered] = recorder.of(Delivered)

    assert (delivered.from_, delivered.to, delivered.to_conversation) == ("mica", "mica", "2026-11-07-212456+1100")
    assert (mica.microbox.inbox / ID).read_text(encoding="utf-8") == text
    assert mica.names(mica.microbox.outbox) == []
    assert recorder.of(Held) == []
