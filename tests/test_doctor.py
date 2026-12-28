import os
import time

from collections.abc import Iterable
from pathlib         import Path

import pytest

from conftest import MACROSPACE_HEADER, Space, Spaces, envelope_text, make_macrospace, microspace_config, write_config

from fx_macromail.doctor   import Finding, Level, check_microbox, check_settings, examine_microbox, examine_tree
from fx_macromail.microbox import OUTBOX_WAIT_SECONDS, STALE_PART_SECONDS, MicroboxLock
from fx_macromail.settings import SettingsSource, user_config_dir


ID = "20261031094458-mica-macs.md"


def lines(findings: Iterable[Finding]) -> list[str]:
    return [finding.to_line() for finding in findings]


@pytest.fixture
def settings() -> Path:
    path = user_config_dir() / "macrospace.toml"
    path.parent.mkdir(parents=True)
    path.write_text(f'{MACROSPACE_HEADER}exclude = [".*", "__*", "node_modules", "target"]\n', encoding="utf-8")
    return path


def source(path: Path) -> SettingsSource:
    return SettingsSource((path,))


@pytest.fixture
def box(spaces: Spaces) -> Space:
    return spaces.new("mica", "mica")


class TestFinding:
    def test_labels_line_up(self) -> None:
        assert [finding.to_line() for finding in (Finding.ok("a"), Finding.warning("b"), Finding.error("c"))] == [
            "ok:      a",
            "warning: b",
            "error:   c",
        ]


class TestSettings:
    def test_good_settings(self, settings: Path) -> None:
        assert lines(check_settings(source(settings))) == [f"ok:      settings: exclude .*, __*, node_modules, target (from {settings})"]

    def test_settings_that_exclude_nothing(self, settings: Path) -> None:
        settings.write_text(f"{MACROSPACE_HEADER}exclude = []\n", encoding="utf-8")
        assert lines(check_settings(source(settings))) == [f"ok:      settings: exclude nothing (from {settings})"]

    def test_missing_settings_are_the_shipped_defaults(self, settings: Path) -> None:
        settings.unlink()
        assert lines(check_settings(source(settings))) == ["ok:      settings: exclude .*, __*, node_modules, target (from the shipped defaults)"]

    def test_bad_settings(self, settings: Path) -> None:
        settings.write_text("exclude = []\n", encoding="utf-8")
        assert lines(check_settings(source(settings)))[0].startswith(f"error:   {settings}: not a version 2 fx-macrospace-config file")


class TestMicrobox:
    def test_a_healthy_microbox(self, box: Space) -> None:
        assert lines(check_microbox(box.root)) == [
            f"ok:      {box.microbox.config_path}: address mica",
            f"ok:      {box.microbox.directory}: no mover has run here yet",
        ]

    def test_the_local_config_recipient_is_shown(self, box: Space) -> None:
        box.microbox.set_recipient("one")
        assert f"ok:      {box.microbox.local_config_path}: recipient one" in lines(check_microbox(box.root))

    def test_a_broken_local_config(self, box: Space) -> None:
        write_config(box, "[mail]\nrecipient = 7\n", local=True)
        assert f"warning: {box.microbox.local_config_path}: the recipient must be a string, not int: the microspace has no recipient until it is fixed, e.g. with `fx-macromail recipient --set ID`" in lines(check_microbox(box.root))

    def test_an_address_set_in_a_broader_file_is_the_microspaces(self, box: Space, spaces: Spaces) -> None:
        make_macrospace(spaces.directory)
        broad = spaces.directory / ".macrospace" / "microspace.toml"
        broad.write_text(microspace_config('[mail]\naddress = "shared"\n'), encoding="utf-8")
        box.microbox.config_path.unlink()

        assert f"ok:      {broad}: address shared" in lines(check_microbox(box.root))

    def test_whether_a_mover_is_running(self, box: Space) -> None:
        lock = MicroboxLock.acquire(box.microbox.lock_path)
        assert lock is not None

        try:
            assert lines(check_microbox(box.root))[-1] == f"ok:      {box.microbox.directory}: a mover is running here"

        finally:
            lock.release()

        assert lines(check_microbox(box.root))[-1] == f"ok:      {box.microbox.directory}: no mover is running here"

    def test_an_unreadable_lock_is_a_warning(self, box: Space) -> None:
        box.microbox.lock_path.touch()
        box.microbox.lock_path.chmod(0o000)

        assert lines(check_microbox(box.root))[-1].startswith(f"warning: cannot check {box.microbox.lock_path}: ")

    def test_not_a_directory(self, tmp_path: Path) -> None:
        assert lines(check_microbox(tmp_path / "nowhere")) == [f"error:   {tmp_path / 'nowhere'} is not a directory"]

    def test_no_mail(self, spaces: Spaces) -> None:
        plain = spaces.new("plain")
        assert lines(check_microbox(plain.root)) == [f"error:   {plain.root} has no .microspace/mail/: run `fx-macromail init --microbox DIR` to set one up"]

    def test_a_mail_folder_that_is_a_file(self, spaces: Spaces) -> None:
        plain = spaces.new("plain")
        (plain.root / ".microspace" / "mail").touch()
        assert lines(check_microbox(plain.root)) == [f"error:   {plain.root / '.microspace' / 'mail'} is not a directory"]

    def test_a_missing_config_and_everything_else_is_still_checked(self, box: Space) -> None:
        box.microbox.config_path.unlink()
        box.microbox.inbox.rmdir()

        assert lines(check_microbox(box.root)) == [
            f"error:   {box.microbox.config_path} is missing, so the microspace has no address: run `fx-macromail init --microbox {box.root}` to add one",
            f"warning: {box.microbox.inbox}/ is missing: the mover or a mail command will create it",
            f"ok:      {box.microbox.directory}: no mover has run here yet",
        ]

    @pytest.mark.parametrize(("body", "error"), [
        ("[mail]\naddress = 7\n", "the address must be a string, not int"),
        ("[toolbox]\n",           "no address in [mail], here or in a broader config"),
        ("mail = 7\n",            "mail must be a table, [mail]"),
    ])
    def test_a_bad_config(self, box: Space, body: str, error: str) -> None:
        write_config(box, body)
        findings = [*check_microbox(box.root)]

        assert findings[0] == Finding.error(f"{box.microbox.config_path}: {error}")
        assert [finding.level for finding in findings] == [Level.ERROR, Level.OK]

    def test_a_config_of_another_version(self, box: Space) -> None:
        box.microbox.config_path.write_text('[mail]\naddress = "mica"\n', encoding="utf-8")
        assert lines(check_microbox(box.root))[0].startswith(f"error:   {box.microbox.config_path}: not a version 2 fx-microspace-config file")

    def test_folders_that_are_files_or_read_only_are_errors(self, box: Space) -> None:
        box.microbox.archive.rmdir()
        box.microbox.archive.touch()
        box.microbox.outbox.chmod(0o500)

        try:
            assert lines(check_microbox(box.root))[1:3] == [
                f"error:   {box.microbox.outbox} is not writable: the mover cannot use it",
                f"error:   {box.microbox.archive} is not a directory: the mover cannot use the mail",
            ]

        finally:
            box.microbox.outbox.chmod(0o700)

    def test_a_read_only_microbox_is_an_error(self, box: Space) -> None:
        box.microbox.directory.chmod(0o500)

        try:
            assert lines(check_microbox(box.root))[0] == f"error:   {box.microbox.directory} is not writable: the mover cannot use it"

        finally:
            box.microbox.directory.chmod(0o700)

    def test_a_missing_gitignore(self, box: Space) -> None:
        box.microbox.gitignore_path.unlink()
        assert f"warning: {box.microbox.gitignore_path} is missing: it should ignore .lock and .*.part, so the mover's lock and part files are never committed" in lines(check_microbox(box.root))

    def test_a_gitignore_missing_a_pattern(self, box: Space) -> None:
        box.microbox.gitignore_path.write_text(".lock\n", encoding="utf-8")
        assert f"warning: {box.microbox.gitignore_path} should also ignore .*.part, so the mover's lock and part files are never committed" in lines(check_microbox(box.root))

    def test_an_unreadable_gitignore(self, box: Space) -> None:
        box.microbox.gitignore_path.write_bytes(b"\xff")
        found = lines(check_microbox(box.root))
        assert any(line.startswith(f"warning: cannot read {box.microbox.gitignore_path}: ") for line in found)
        assert not any("is missing" in line for line in found)

    @pytest.mark.parametrize("text", [None, "/secrets/\n"])
    def test_a_microspace_gitignore_not_ignoring_the_local_config(self, box: Space, text: str | None) -> None:
        path = box.microbox.space_gitignore_path

        if text is None:
            path.unlink()

        else:
            path.write_text(text, encoding="utf-8")

        assert f"warning: {path} should ignore /config.local.toml, so the recipient, local to this checkout, is never committed" in lines(check_microbox(box.root))

    def test_an_unreadable_microspace_gitignore(self, box: Space) -> None:
        box.microbox.space_gitignore_path.write_bytes(b"\xff")
        assert any(line.startswith(f"warning: cannot read {box.microbox.space_gitignore_path}: ") for line in lines(check_microbox(box.root)))

    def test_stale_part_files(self, box: Space) -> None:
        microbox = box.microbox
        stale    = [microbox.inbox / ".a.md.1.part", microbox.outbox / ".c.md.1.part", microbox.space / ".config.local.toml.1.part"]
        fresh    = microbox.inbox / ".b.md.1.part"
        old      = time.time() - STALE_PART_SECONDS - 5

        for part in stale:
            part.touch()
            os.utime(part, (old, old))

        fresh.touch()

        assert [line for line in lines(check_microbox(box.root)) if "interrupted write" in line] == [
            f"warning: {part} is left from an interrupted write: the mover removes it when it starts" for part in stale
        ]

    def test_a_part_file_that_vanishes_is_skipped(self, box: Space) -> None:
        (box.microbox.inbox / ".a.md.1.part").symlink_to(box.root / "nowhere")
        assert len(lines(check_microbox(box.root))) == 2


class TestOutbox:
    def test_a_message_that_has_waited_over_a_minute(self, box: Space) -> None:
        waiting = box.post("waiting.md", envelope_text("mica", "macs"))
        box.post("fresh.md", envelope_text("mica", "macs"))
        old = time.time() - OUTBOX_WAIT_SECONDS - 5
        os.utime(waiting, (old, old))

        assert [line for line in lines(check_microbox(box.root)) if "waited in the outbox" in line] == [
            f"warning: {waiting} has waited in the outbox for over a minute, so it is not being delivered: it is held (a finding above says why), or no mover is running"
        ]

    def test_messages_that_will_be_held(self, box: Space) -> None:
        box.post("1-bad.md",   "no envelope\n")
        box.post("2-wrong.md", envelope_text("macs", "mics"))
        box.post("3-self.md",  envelope_text("mica", "mica"))
        box.post("4-good.md",  envelope_text("mica", "macs"))
        box.post(".5-draft.md", "")
        box.post("6-notes.txt", "")
        (box.microbox.outbox / "7-folder.md").mkdir()
        (box.microbox.outbox / "8-link.md").symlink_to(box.microbox.outbox / "4-good.md")
        outbox = box.microbox.outbox

        assert lines(check_microbox(box.root))[1:-1] == [
            f"warning: {outbox / '1-bad.md'} will be held: bad envelope: no front matter: the first line must be ---",
            f"warning: {outbox / '2-wrong.md'} will be held: from is 'macs', but this outbox belongs to 'mica'",
            f"warning: {outbox / '3-self.md'} will be held: it is addressed to its own sender",
            f"warning: {outbox / '6-notes.txt'} is not a message (a regular .md file), so the mover ignores it",
            f"warning: {outbox / '7-folder.md'} is not a message (a regular .md file), so the mover ignores it",
            f"warning: {outbox / '8-link.md'} is not a message (a regular .md file), so the mover ignores it",
        ]

    def test_without_an_address_only_envelopes_are_checked(self, box: Space) -> None:
        box.microbox.config_path.unlink()
        box.post("1-bad.md",   "no envelope\n")
        box.post("2-wrong.md", envelope_text("macs", "mics"))

        assert [line.split(" will")[0] for line in lines(check_microbox(box.root)) if "will be held" in line] == [f"warning: {box.microbox.outbox / '1-bad.md'}"]

    def test_an_unreadable_message(self, box: Space) -> None:
        box.post(ID, envelope_text("mica", "macs")).chmod(0o000)
        assert lines(check_microbox(box.root))[1].startswith(f"warning: cannot read {box.microbox.outbox / ID}: ")

    def test_an_unreadable_outbox_is_skipped(self, box: Space) -> None:
        box.post(ID, "no envelope\n")
        box.microbox.outbox.chmod(0o000)

        try:
            assert not any(ID in line for line in lines(check_microbox(box.root)))

        finally:
            box.microbox.outbox.chmod(0o700)


class TestExamine:
    def test_a_microbox_checks_the_settings_first(self, settings: Path, box: Space) -> None:
        settings.write_text("exclude = 7\n", encoding="utf-8")
        assert [finding.level for finding in examine_microbox(source(settings), box.root)] == [Level.ERROR, Level.OK, Level.OK]

    def test_a_tree(self, settings: Path, spaces: Spaces) -> None:
        mica, macs = spaces.new("mica", "mica"), spaces.new("macs", "macs")
        mica.post(ID, envelope_text("mica", "macs"))
        mica.post("lost.md", envelope_text("mica", "isos"))

        assert lines(examine_tree(source(settings), spaces.directory)) == [
            f"ok:      settings: exclude .*, __*, node_modules, target (from {settings})",
            f"ok:      {spaces.directory}: found 2 microspaces with mail",
            f"ok:      {macs.microbox.config_path}: address macs",
            f"ok:      {macs.microbox.directory}: no mover has run here yet",
            f"ok:      {mica.microbox.config_path}: address mica",
            f"warning: {mica.microbox.outbox / 'lost.md'} will be held: no microspace found has the address 'isos'",
            f"ok:      {mica.microbox.directory}: no mover has run here yet",
        ]

    def test_a_tree_of_one(self, settings: Path, box: Space) -> None:
        assert lines(examine_tree(source(settings), box.root))[1] == f"ok:      {box.root}: found 1 microspace with mail"

    def test_duplicate_addresses_and_broken_configs(self, settings: Path, spaces: Spaces) -> None:
        one, two, broken = spaces.new("one", "twin"), spaces.new("two", "twin"), spaces.new("broken", "brkn")
        write_config(broken, "[mail]\naddress = ")
        found = lines(examine_tree(source(settings), spaces.directory))

        assert f"error:   the address twin is also claimed by {two.root}: none of them can send or receive" in found
        assert f"error:   the address twin is also claimed by {one.root}: none of them can send or receive" in found
        assert any(line.startswith(f"error:   {broken.microbox.config_path}: ") for line in found)

    def test_a_tree_it_may_not_look_all_through(self, settings: Path, spaces: Spaces) -> None:
        shut = spaces.new("shut")
        spaces.new("shut/box", "box")
        spaces.new("open", "open")
        shut.root.chmod(0)

        try:
            found = lines(examine_tree(source(settings), spaces.directory))

        finally:
            shut.root.chmod(0o700)

        assert found[1:3] == [
            f"warning: not allowed to look in {shut.root}, so any microspaces under it are left out (a sandbox may be denying it)",
            f"ok:      {spaces.directory}: found 1 microspace with mail",
        ]

    def test_an_empty_tree(self, settings: Path, spaces: Spaces) -> None:
        spaces.new("plain")
        assert lines(examine_tree(source(settings), spaces.directory))[1:] == [f"warning: no microspaces with mail in or under {spaces.directory}: run `fx-macromail init --microbox DIR` to set one up"]

    def test_a_root_that_is_not_a_directory(self, settings: Path, tmp_path: Path) -> None:
        assert lines(examine_tree(source(settings), tmp_path / "nowhere"))[1:] == [f"error:   {tmp_path / 'nowhere'} is not a directory"]

    def test_bad_settings_still_walk_with_the_shipped_patterns(self, settings: Path, spaces: Spaces) -> None:
        settings.write_text(f"{MACROSPACE_HEADER}exclude = 7\n", encoding="utf-8")
        spaces.new("mica", "mica")
        spaces.new(".hidden/macs", "macs")
        found = lines(examine_tree(source(settings), spaces.directory))

        assert found[0].startswith("error:   ")
        assert found[1] == f"warning: walking {spaces.directory} with the shipped exclude patterns instead: .*, __*, node_modules, target"
        assert found[2] == f"ok:      {spaces.directory}: found 1 microspace with mail"


def test_doctor_creates_nothing(box: Space) -> None:
    box.microbox.inbox.rmdir()
    before = sorted(box.root.rglob("*"))
    list(check_microbox(box.root))
    assert sorted(box.root.rglob("*")) == before


def test_a_message_to_a_conversation_of_its_own_microspace_is_not_warned_of(spaces: Spaces) -> None:
    box = spaces.new("mica", "mica")
    box.post("1-conversation.md", envelope_text("mica", "mica").replace("created:", "to-conversation: 2026-11-07-212456+1100\ncreated:"))

    assert lines(check_microbox(box.root))[1:-1] == []
