import os

from pathlib import Path

import pytest

from conftest import Recorder, Space, Spaces, envelope_text

from fx_macromail import confined, scanner
from fx_macromail.microbox  import Microbox
from fx_macromail.protocol  import Delivered, Held
from fx_macromail.scanner   import MessageSignature, Mover


ID = "20261031094458-mica-macs.md"


@pytest.fixture
def mica(spaces: Spaces) -> Space:
    return spaces.new("mica", "mica")


@pytest.fixture
def macs(spaces: Spaces) -> Space:
    return spaces.new("macs", "macs")


@pytest.fixture
def elsewhere(tmp_path: Path) -> Path:
    target = tmp_path / "elsewhere"
    target.mkdir()
    return target


def link_folder(folder: Path, target: Path) -> None:
    folder.rename(folder.with_name(f"{folder.name}.aside"))
    folder.symlink_to(target)


class TestLinkedFolders:
    @pytest.mark.parametrize(("owner", "name"), [
        ("macs", "inbox"),
        ("macs", "archive"),
        ("mica", "archive"),
    ])
    def test_a_link_in_the_way_holds_the_message_and_writes_nothing_through_it(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space, elsewhere: Path, owner: str, name: str) -> None:
        space = {"mica": mica, "macs": macs}[owner]
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])
        link_folder(space.microbox.directory / name, elsewhere)

        mover.scan()

        [hold] = recorder.of(Held)
        assert (hold.id, hold.reason) == (ID, "linked-folder")
        assert hold.detail is not None and hold.detail.endswith(f"{name} is a link")
        assert mica.names(mica.microbox.outbox) == [ID]
        assert os.listdir(elsewhere) == []
        assert recorder.of(Delivered) == []

    def test_a_held_message_goes_once_the_link_is_gone(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space, elsewhere: Path) -> None:
        inbox = macs.microbox.directory / "inbox"
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])
        link_folder(inbox, elsewhere)
        mover.scan()

        inbox.unlink()
        inbox.with_name("inbox.aside").rename(inbox)
        mover.scan()

        assert macs.names(inbox) == [ID]
        assert len(recorder.of(Delivered)) == 1

    def test_a_linked_mail_folder_receives_nothing(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space, elsewhere: Path) -> None:
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])
        link_folder(macs.microbox.directory, elsewhere)

        mover.scan()
        mover.scan()

        assert recorder.of(Delivered) == []
        assert len(recorder.of(Held)) == 1
        assert os.listdir(elsewhere) == []
        assert mica.names(mica.microbox.outbox) == [ID]

    def test_a_linked_mail_folder_cannot_be_set_up(self, mover: Mover, recorder: Recorder, mica: Space, elsewhere: Path) -> None:
        link_folder(mica.microbox.directory, elsewhere)

        mover.load([mica.root])

        assert [status.state for status in recorder.last_report()] == ["bad-config"]
        assert os.listdir(elsewhere) == []

    def test_a_linked_outbox_is_not_listed_and_not_read(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space, elsewhere: Path) -> None:
        (elsewhere / ID).write_text(envelope_text("mica", "macs"), encoding="utf-8")
        mover.load([mica.root, macs.root])
        link_folder(mica.microbox.outbox, elsewhere)

        mover.scan()

        assert recorder.of(Delivered) == []
        assert recorder.of(Held) == []
        assert os.listdir(elsewhere) == [ID]
        assert macs.names(macs.microbox.inbox) == []

    def test_a_linked_inbox_is_not_listed(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space, elsewhere: Path) -> None:
        (elsewhere / ID).write_text(envelope_text("mica", "macs"), encoding="utf-8")
        mover.load([mica.root, macs.root])
        link_folder(macs.microbox.inbox, elsewhere)

        mover.scan()

        assert recorder.last_report()[1].inbox == 0
        assert os.listdir(elsewhere) == [ID]

    def test_a_linked_lock_is_not_taken(self, mover: Mover, recorder: Recorder, mica: Space, elsewhere: Path) -> None:
        (mica.microbox.directory / ".lock").symlink_to(elsewhere / "lock")

        mover.load([mica.root])

        assert [status.state for status in recorder.last_report()] != ["ok"]
        assert os.listdir(elsewhere) == []

    def test_a_link_in_the_message_name_is_not_read(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space, elsewhere: Path) -> None:
        (elsewhere / "secret").write_text(envelope_text("mica", "macs"), encoding="utf-8")
        (mica.microbox.outbox / ID).symlink_to(elsewhere / "secret")
        mover.load([mica.root, macs.root])

        mover.scan()

        assert recorder.of(Delivered) == []
        assert macs.names(macs.microbox.inbox) == []
        assert (elsewhere / "secret").exists()


    def test_a_message_that_is_a_hard_link_to_another_file_is_held_and_not_delivered(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space, elsewhere: Path) -> None:
        (elsewhere / "secret").write_text(envelope_text("mica", "macs"), encoding="utf-8")
        os.link(elsewhere / "secret", mica.microbox.outbox / ID)
        mover.load([mica.root, macs.root])

        mover.scan()
        mover.scan()

        [hold] = recorder.of(Held)
        assert hold.reason == "io-error"
        assert hold.detail is not None and "more than one hard link" in hold.detail
        assert macs.names(macs.microbox.inbox) == []
        assert mica.names(mica.microbox.outbox) == [ID]


class TestSwappedAfterOpening:
    def test_a_link_planted_between_the_open_and_the_write_is_not_followed(self, monkeypatch: pytest.MonkeyPatch, mover: Mover, recorder: Recorder, mica: Space, macs: Space, elsewhere: Path) -> None:
        inbox  = macs.microbox.inbox
        real   = confined.create_new
        swaps: list[str] = []

        def swap_then_create(folder: int, name: str, data: bytes) -> None:
            if not swaps:  # pragma: no branch
                swaps.append(name)
                link_folder(inbox, elsewhere)

            real(folder, name, data)

        monkeypatch.setattr("fx_macromail.deliverer.create_new", swap_then_create)
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])

        mover.scan()

        assert swaps == [ID]
        assert os.listdir(elsewhere) == []
        assert macs.names(inbox.with_name("inbox.aside")) == [ID]
        assert len(recorder.of(Delivered)) == 1


    def test_an_outbox_linked_after_it_was_listed_holds_the_message_it_listed(self, monkeypatch: pytest.MonkeyPatch, mover: Mover, recorder: Recorder, mica: Space, macs: Space, elsewhere: Path) -> None:
        real = scanner._list_messages

        def list_then_link(microbox: Microbox, name: str) -> dict[Path, MessageSignature] | None:
            listing = real(microbox, name)

            if name == "outbox" and listing:
                lists.append(name)

                if len(lists) == 2:
                    link_folder(microbox.outbox, elsewhere)

            return listing

        lists: list[str] = []
        monkeypatch.setattr(scanner, "_list_messages", list_then_link)
        mover.load([mica.root, macs.root])
        mica.post(ID, envelope_text("mica", "macs"))

        mover.scan()
        mover.scan()

        [hold] = recorder.of(Held)
        assert hold.reason == "linked-folder"
        assert os.listdir(elsewhere) == []


class TestSpaceReachedThroughLinks:
    def test_a_linked_microspace_root_is_walked_from_its_real_path(self, mover: Mover, recorder: Recorder, tmp_path: Path, mica: Space, macs: Space) -> None:
        front = tmp_path / "front"
        front.symlink_to(macs.root)
        mica.post(ID, envelope_text("mica", "macs"))

        mover.load([mica.root, front])
        mover.scan()

        assert macs.names(macs.microbox.inbox) == [ID]
        assert len(recorder.of(Delivered)) == 1


class TestNormalFlow:
    def test_send_read_and_archive_still_work(self, mover: Mover, recorder: Recorder, mica: Space, macs: Space) -> None:
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])

        mover.scan()

        assert macs.names(macs.microbox.inbox)   == [ID]
        assert mica.names(mica.microbox.outbox)  == []
        assert mica.names(mica.microbox.archive) == [ID]
        assert (macs.microbox.inbox / ID).read_text(encoding="utf-8") == envelope_text("mica", "macs")
        assert recorder.of(Held) == []
