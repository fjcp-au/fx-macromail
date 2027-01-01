"""
Mailboxes: registering a name, which exactly one caller wins; aliases; links refused; and the walk over them all.
"""

import logging
import os

from pathlib import Path

import pytest

from fx_macromail.config   import Registration
from fx_macromail.identity import IDENTITY_NAME, Identity
from fx_macromail.mailbox  import Mailbox, MailboxError, alias, mailboxes_in, register


def identity_in(folder: Path, name: str = "a") -> Identity:
    return Identity(folder / IDENTITY_NAME, name)


@pytest.fixture
def owner(mailboxes: Path, tmp_path: Path) -> Mailbox:
    return register(mailboxes, "fx/owner", identity_in(tmp_path, "fx/owner"))


class TestRegister:
    def test_it_makes_the_mailbox_and_writes_the_identity(self, mailboxes: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO)
        made = register(mailboxes, "fx/arch", identity_in(tmp_path, "fx/arch"))

        assert made.registration().address == "fx/arch"
        assert made.registration().registered.tzinfo is not None
        assert all(folder.is_dir() for folder in (made.inbox, made.sent, made.archive))
        assert Identity.from_path(tmp_path / IDENTITY_NAME).address == "fx/arch"
        assert "registered fx/arch" in caplog.text

    def test_a_taken_name_is_refused_and_no_identity_is_written(self, owner: Mailbox, mailboxes: Path, tmp_path: Path) -> None:
        (other := tmp_path / "other").mkdir()

        with pytest.raises(MailboxError, match="fx/owner is taken"):
            register(mailboxes, "fx/owner", identity_in(other, "fx/owner"))

        assert not (other / IDENTITY_NAME).exists()

    def test_an_invalid_name_is_refused(self, mailboxes: Path, tmp_path: Path) -> None:
        with pytest.raises(MailboxError, match="not a valid address"):
            register(mailboxes, "Fx", identity_in(tmp_path))

    @pytest.mark.parametrize("kind", ["file", "link"])
    def test_an_existing_identity_file_is_refused_before_anything_is_made(self, mailboxes: Path, tmp_path: Path, kind: str) -> None:
        match kind:
            case "file": (tmp_path / IDENTITY_NAME).write_text("", encoding="utf-8")
            case "link": (tmp_path / IDENTITY_NAME).symlink_to(tmp_path / "nowhere")

        with pytest.raises(MailboxError, match="already exists"):
            register(mailboxes, "fx/arch", identity_in(tmp_path))

        assert not (mailboxes / "fx").exists()

    def test_a_folder_that_cant_be_written_is_refused(self, mailboxes: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(os, "access", lambda path, mode: False)

        with pytest.raises(MailboxError, match="can't be written"):
            register(mailboxes, "fx/arch", identity_in(tmp_path))

    def test_a_failed_identity_write_frees_the_name(self, mailboxes: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        def fail(self: Identity) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(Identity, "write_new", fail)

        with pytest.raises(MailboxError, match=r"disk full\), so fx/arch is free again"):
            register(mailboxes, "fx/arch", identity_in(tmp_path))

        assert not Mailbox(mailboxes, "fx/arch").is_registered()
        assert os.listdir(mailboxes) == []

    def test_a_failed_identity_write_keeps_folders_that_were_there(self, owner: Mailbox, mailboxes: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        def fail(self: Identity) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(Identity, "write_new", fail)
        (owner.folder / "child").mkdir()
        (other := tmp_path / "other").mkdir()

        with pytest.raises(MailboxError, match="free again"):
            register(mailboxes, "fx/owner/child", identity_in(other, "fx/owner/child"))

        assert sorted(os.listdir(owner.folder)) == ["archive", "child", "inbox", "mailbox.toml", "sent"]
        assert os.listdir(owner.folder / "child") == []

    def test_a_name_that_is_an_alias_is_refused_leaving_its_folder_as_it_was(self, owner: Mailbox, mailboxes: Path, tmp_path: Path) -> None:
        old = alias(mailboxes, "fx/old", owner)
        (other := tmp_path / "other").mkdir()

        with pytest.raises(MailboxError, match="fx/old is taken"):
            register(mailboxes, "fx/old", identity_in(other, "fx/old"))

        assert os.listdir(old.folder) == ["mailbox.toml"]

    def test_a_mailbox_may_hold_another(self, owner: Mailbox, mailboxes: Path, tmp_path: Path) -> None:
        (other := tmp_path / "other").mkdir()
        register(mailboxes, "fx/owner/child", identity_in(other, "fx/owner/child"))

        assert [found.address for found in mailboxes_in(mailboxes)] == ["fx/owner", "fx/owner/child"]

    def test_of_two_claims_at_once_exactly_one_wins(self, mailboxes: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        (second := tmp_path / "second").mkdir()
        real_claim = Mailbox.claim

        def racing_claim(self: Mailbox, registration: Registration) -> None:
            monkeypatch.setattr(Mailbox, "claim", real_claim)
            register(mailboxes, "fx/arch", identity_in(second, "fx/arch"))
            real_claim(self, registration)

        monkeypatch.setattr(Mailbox, "claim", racing_claim)

        with pytest.raises(MailboxError, match="is taken"):
            register(mailboxes, "fx/arch", identity_in(tmp_path, "fx/arch"))

        assert (second / IDENTITY_NAME).is_file()
        assert not (tmp_path / IDENTITY_NAME).exists()
        assert all(folder.is_dir() for folder in (Mailbox(mailboxes, "fx/arch").inbox, Mailbox(mailboxes, "fx/arch").sent, Mailbox(mailboxes, "fx/arch").archive))


class TestLinks:
    def test_a_linked_mailbox_folder_is_refused(self, mailboxes: Path, tmp_path: Path) -> None:
        (elsewhere := tmp_path / "elsewhere").mkdir()
        (mailboxes / "fx").symlink_to(elsewhere)

        with pytest.raises(MailboxError, match="is a symbolic link"):
            register(mailboxes, "fx/arch", identity_in(tmp_path))

    def test_a_linked_mail_folder_is_refused(self, mailboxes: Path, tmp_path: Path) -> None:
        (elsewhere := tmp_path / "elsewhere").mkdir()
        (mailboxes / "fx").mkdir()
        (mailboxes / "fx" / "inbox").symlink_to(elsewhere)

        with pytest.raises(MailboxError, match="is a symbolic link"):
            register(mailboxes, "fx", identity_in(tmp_path))


class TestRegistration:
    def test_an_unregistered_address_has_none(self, mailboxes: Path) -> None:
        with pytest.raises(MailboxError, match="nobody is not a registered address"):
            Mailbox(mailboxes, "nobody").registration()

    def test_a_folder_registering_another_address_is_refused(self, owner: Mailbox, mailboxes: Path) -> None:
        (mailboxes / "fx" / "copy").mkdir()
        (mailboxes / "fx" / "copy" / "mailbox.toml").write_bytes(owner.registration_path.read_bytes())

        with pytest.raises(MailboxError, match="registers fx/owner, not fx/copy"):
            Mailbox(mailboxes, "fx/copy").registration()


class TestAlias:
    def test_it_registers_another_name_for_the_owner(self, owner: Mailbox, mailboxes: Path, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO)
        made = alias(mailboxes, "fx/old", owner)

        assert made.registration().alias_of == "fx/owner"
        assert not made.inbox.exists()
        assert "registered fx/old as an alias of fx/owner" in caplog.text

    def test_a_taken_name_is_refused(self, owner: Mailbox, mailboxes: Path) -> None:
        alias(mailboxes, "fx/old", owner)

        with pytest.raises(MailboxError, match="fx/old is taken"):
            alias(mailboxes, "fx/old", owner)

    def test_the_owners_own_address_is_refused(self, owner: Mailbox, mailboxes: Path) -> None:
        with pytest.raises(MailboxError, match="already your address"):
            alias(mailboxes, "fx/owner", owner)

    def test_an_alias_cant_have_an_alias(self, owner: Mailbox, mailboxes: Path) -> None:
        old = alias(mailboxes, "fx/old", owner)

        with pytest.raises(MailboxError, match="fx/old is an alias"):
            alias(mailboxes, "fx/older", old)

    def test_an_unregistered_owner_is_refused(self, mailboxes: Path) -> None:
        with pytest.raises(MailboxError, match="not a registered address"):
            alias(mailboxes, "fx/old", Mailbox(mailboxes, "fx/nobody"))

    def test_an_invalid_name_is_refused(self, owner: Mailbox, mailboxes: Path) -> None:
        with pytest.raises(MailboxError, match="not a valid address"):
            alias(mailboxes, "fx/inbox", owner)


class TestOwner:
    def test_an_address_stands_for_itself_and_an_alias_for_its_owner(self, owner: Mailbox, mailboxes: Path) -> None:
        assert owner.owner() == owner
        assert alias(mailboxes, "fx/old", owner).owner() == owner

    def test_an_unregistered_address_has_none(self, mailboxes: Path) -> None:
        with pytest.raises(MailboxError, match="not a registered address"):
            Mailbox(mailboxes, "fx/nobody").owner()


class TestWalk:
    def test_it_skips_links_mail_folders_and_unregistered_folders(self, owner: Mailbox, mailboxes: Path, tmp_path: Path) -> None:
        (linked := tmp_path / "linked").mkdir()
        (linked / "mailbox.toml").write_text("", encoding="utf-8")
        (mailboxes / "link").symlink_to(linked)
        (owner.inbox / "mailbox.toml").write_text("", encoding="utf-8")
        (mailboxes / "empty").mkdir()
        (mailboxes / "mailbox.toml").write_text("", encoding="utf-8")
        (mailboxes / "linked-file").mkdir()
        (mailboxes / "linked-file" / "mailbox.toml").symlink_to(owner.registration_path)

        assert mailboxes_in(mailboxes) == [owner]

    def test_an_empty_post_office_has_none(self, mailboxes: Path) -> None:
        assert mailboxes_in(mailboxes) == []
