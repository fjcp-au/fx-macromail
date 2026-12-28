import json
import os
import time

from pathlib import Path

import pytest

from conftest import MICROSPACE_HEADER

from fx_macromail          import routing
from fx_macromail.config   import ConfigError, LocalConfig, MicroboxConfig
from fx_macromail.microbox import LOCAL_CONFIG_NAME, OUTBOX_WAIT_SECONDS, Microbox, MicroboxError, MicroboxLock, gitignore_text, has_mail_section, ignores_local_config, missing_mail, new_config_text


@pytest.fixture
def space(tmp_path: Path) -> Path:
    (tmp_path / ".microspace").mkdir()
    return tmp_path


def test_init(space: Path) -> None:
    microbox = Microbox(space)
    assert microbox.directory == space / ".microspace" / "mail"
    assert microbox.config_path == space / ".microspace" / "config.toml"
    assert microbox.local_config_path == space / ".microspace" / "config.local.toml"
    assert not microbox.exists()
    assert not microbox.takes_part()

    assert microbox.init("mica") == MicroboxConfig("mica")
    assert all(folder.is_dir() for folder in microbox.folders)
    assert microbox.gitignore_path.read_text(encoding="utf-8") == gitignore_text()
    assert microbox.space_gitignore_path.read_text(encoding="utf-8") == "/config.local.toml\n"
    assert microbox.config_path.read_text(encoding="utf-8") == new_config_text(MicroboxConfig("mica").to_section())
    assert microbox.config_path.read_text(encoding="utf-8").startswith('# This microspace\'s config, created by fx-macromail for its [mail] section; the microspace\'s other settings may go here too.\nformat  = "fx-microspace-config"\nversion = 2\n\n[mail]\n')
    assert MicroboxConfig.from_path(microbox.config_path).address == "mica"
    assert microbox.takes_part()


def test_init_adds_mail_to_an_existing_config_keeping_the_rest(space: Path) -> None:
    microbox = Microbox(space)
    before   = f'# mine\n{MICROSPACE_HEADER}\n[toolbox]\nrules = [] # kept\n'
    microbox.config_path.write_text(before, encoding="utf-8")
    microbox.space_gitignore_path.write_text("/secrets/", encoding="utf-8")

    microbox.init("mica")
    assert microbox.config_path.read_text(encoding="utf-8") == f"{before}\n{MicroboxConfig('mica').to_section()}"
    assert microbox.space_gitignore_path.read_text(encoding="utf-8") == "/secrets/\n/config.local.toml\n"


def test_init_refuses_mail_already_set_up(space: Path) -> None:
    Microbox(space).init("mica")

    with pytest.raises(MicroboxError, match=r"config.toml already has a \[mail\] section"):
        Microbox(space).init("macs")


def test_init_refuses_a_config_of_another_version_writing_nothing(space: Path) -> None:
    microbox = Microbox(space)
    microbox.config_path.write_text('provider = "x"\n', encoding="utf-8")

    with pytest.raises(ConfigError, match=r"config.toml: not a version 2 fx-microspace-config file"):
        microbox.init("mica")

    assert not microbox.directory.exists()


def test_init_refuses_a_directory_that_is_not_a_microspace(tmp_path: Path) -> None:
    with pytest.raises(MicroboxError, match=r"is not a microspace: it has no .microspace/"):
        Microbox(tmp_path).init("mica")


def test_init_refuses_a_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(MicroboxError, match="is not a directory"):
        Microbox(tmp_path / "absent").init("mica")


def test_init_checks_the_address_before_writing(space: Path) -> None:
    with pytest.raises(ConfigError):
        Microbox(space).init("Not-valid")

    assert not Microbox(space).directory.exists()


def test_a_mail_section_alone_takes_part(space: Path) -> None:
    microbox = Microbox(space)
    microbox.config_path.write_text(f'{MICROSPACE_HEADER}[mail]\naddress = 7\n', encoding="utf-8")
    assert microbox.takes_part()
    assert has_mail_section(microbox.config_path)

    microbox.config_path.write_text('[mail]\naddress = "old"\n', encoding="utf-8")
    assert not microbox.takes_part()


def test_missing_mail_points_to_init(space: Path) -> None:
    assert missing_mail(Microbox(space)) == f"{space} has no .microspace/mail/: run `fx-macromail init --microbox DIR` to set one up"


def test_ensure_folders_recreates_missing_ones(space: Path) -> None:
    microbox = Microbox(space)
    microbox.init("mica")
    microbox.inbox.rmdir()

    microbox.ensure_folders()
    assert microbox.inbox.is_dir()
    assert microbox.exists()


def test_ensure_folders_never_recreates_the_mail_folder_itself(space: Path) -> None:
    with pytest.raises(FileNotFoundError):
        Microbox(space).ensure_folders()

    assert not Microbox(space).exists()


def test_lock_is_exclusive_until_released(tmp_path: Path) -> None:
    path  = tmp_path / ".lock"
    first = MicroboxLock.acquire(path)

    assert first is not None
    assert MicroboxLock.acquire(path) is None

    first.release()
    first.release()

    second = MicroboxLock.acquire(path)
    assert second is not None
    second.release()


def test_the_shipped_gitignore_ignores_the_movers_files() -> None:
    assert [line for line in gitignore_text().splitlines() if not line.startswith("#")] == [".lock", ".*.part"]


@pytest.mark.parametrize(("text", "ignores"), [
    ("/config.local.toml\n",        True),
    ("x\n  config.local.toml  \n", True),
    ("/config.local.toml.bak\n",    False),
    ("",                            False),
])
def test_ignores_local_config(text: str, ignores: bool) -> None:
    assert ignores_local_config(text) is ignores


@pytest.fixture
def mica(space: Path) -> Microbox:
    microbox = Microbox(space)
    microbox.init("mica")
    return microbox


def test_set_recipient_writes_only_the_local_config(mica: Microbox) -> None:
    tracked = mica.config_path.read_bytes()

    mica.set_recipient("one")
    assert mica.recipient == "one"
    assert mica.local_config_path.read_text(encoding="utf-8") == new_config_text(LocalConfig("one").to_section())
    assert mica.config_path.read_bytes() == tracked
    assert [path.name for path in mica.space.iterdir() if path.name.endswith(".part")] == []

    mica.set_recipient(None)
    assert mica.recipient is None
    assert not mica.local_config_path.exists()
    mica.set_recipient(None)
    assert not mica.local_config_path.exists()


def test_set_recipient_keeps_the_rest_of_a_shared_local_config(mica: Microbox) -> None:
    before = f'{MICROSPACE_HEADER}\n[inference]\nprovider = "mine" # this machine\n'
    mica.local_config_path.write_text(before, encoding="utf-8")

    mica.set_recipient("one", nominated=True)
    assert mica.local_config == LocalConfig("one", nominated=True)
    assert mica.local_config_path.read_text(encoding="utf-8") == f"{before}\n{LocalConfig('one', True).to_section()}"

    mica.set_recipient("two")
    assert mica.local_config_path.read_text(encoding="utf-8") == f"{before}\n{LocalConfig('two').to_section()}"

    mica.set_recipient(None)
    assert mica.local_config_path.read_text(encoding="utf-8") == before


def test_set_recipient_refuses_a_local_config_of_another_version(mica: Microbox) -> None:
    mica.local_config_path.write_text('[inference]\nprovider = "mine"\n', encoding="utf-8")

    with pytest.raises(ConfigError, match=r"config.local.toml: not a version 2 fx-microspace-config file"):
        mica.set_recipient("one")

    assert mica.local_config_path.read_text(encoding="utf-8") == '[inference]\nprovider = "mine"\n'


def live(microbox: Microbox, *ids: str) -> None:
    for id in ids:
        (microbox.root / ".microspace" / "convos" / id).mkdir(parents=True)


def test_nominate_stores_the_stamp_when_ids_are_package_paths(mica: Microbox, monkeypatch: pytest.MonkeyPatch) -> None:
    items = [{"id": "comms.agent", "stamp": STAMP, "slug": "comms", "short": "comms"}]
    monkeypatch.setattr(routing, "ask_mica", lambda root: json.dumps(items))

    assert mica.nominate(STAMP).id == "comms.agent"
    assert mica.local_config == LocalConfig(STAMP, nominated=True)
    assert mica.is_in_force(mica.local_config)


def test_nominate_sticks(mica: Microbox) -> None:
    live(mica, "one")
    mica.nominate("one")

    assert mica.local_config == LocalConfig("one", nominated=True)
    assert mica.is_in_force(mica.local_config)


def test_follow_over_a_nomination_changes_nothing(mica: Microbox) -> None:
    live(mica, "one", "two")
    mica.nominate("one")
    before = mica.local_config_path.read_bytes()

    assert not mica.follow("two")
    assert not mica.follow("one")
    assert mica.local_config_path.read_bytes() == before


@pytest.mark.parametrize("gone", ["archived", "missing"])
def test_follow_over_a_nomination_whose_conversation_is_gone_moves_it(mica: Microbox, gone: str) -> None:
    live(mica, "two")

    if gone == "archived":
        live(mica, "z_archive/one")

    mica.set_recipient("one", nominated=True)
    assert not mica.is_in_force(mica.local_config)

    assert mica.follow("two")
    assert mica.local_config == LocalConfig("two", nominated=False)


FULL  = "2026-11-03-100834+1100-dev-claude"
STAMP = "2026-11-03-100834+1100"


OTHER = "2026-11-11-090000+1100-other"


def test_a_nomination_survives_a_rename_no_tool_was_told_of(mica: Microbox) -> None:
    live(mica, FULL, OTHER)
    assert mica.nominate(FULL).id == FULL
    assert mica.local_config == LocalConfig(STAMP, nominated=True)

    convos = mica.root / ".microspace" / "convos"
    (convos / FULL).rename(convos / f"{STAMP}-microprotocol")

    assert mica.is_in_force(mica.local_config)
    assert not mica.follow(OTHER)
    assert mica.local_config == LocalConfig(STAMP, nominated=True)
    assert mica.conversations.resolve(mica.recipient) == STAMP


def test_follow_leaves_a_nomination_in_force_as_it_is(mica: Microbox) -> None:
    live(mica, f"{STAMP}-current", OTHER)
    mica.set_recipient(STAMP, nominated=True)

    assert not mica.follow(OTHER)
    assert mica.local_config == LocalConfig(STAMP, nominated=True)


def test_follow_does_not_rewrite_a_nomination_stored_by_a_full_name(mica: Microbox) -> None:
    live(mica, f"{STAMP}-current", OTHER)
    mica.set_recipient(FULL, nominated=True)

    assert not mica.follow(OTHER)
    assert mica.local_config == LocalConfig(FULL, nominated=True)


@pytest.mark.parametrize("id", [STAMP, FULL, f"{STAMP}-stale-slug"])
def test_nominate_follow_and_release_store_the_stamp_however_named(mica: Microbox, id: str) -> None:
    live(mica, f"{STAMP}-current")

    assert mica.nominate(id).id == f"{STAMP}-current"
    assert mica.local_config == LocalConfig(STAMP, nominated=True)

    assert not mica.release("2026-11-04-000000+1100")
    assert mica.release(id)
    assert mica.local_config == LocalConfig(STAMP)
    assert not mica.release(id)

    mica.set_recipient(None)
    assert mica.follow(id)
    assert mica.local_config == LocalConfig(STAMP)
    assert not mica.follow(f"{STAMP}-current")


def test_nominate_refuses_an_id_naming_none_or_several(mica: Microbox) -> None:
    live(mica, f"{STAMP}-a", f"{STAMP}-b")

    with pytest.raises(MicroboxError, match="names more than one conversation"):
        mica.nominate(STAMP)

    with pytest.raises(MicroboxError, match="names no live conversation"):
        mica.nominate("2026-11-04-000000+1100")

    assert mica.recipient is None


def test_a_nomination_whose_stamp_names_two_conversations_stays_in_force(mica: Microbox) -> None:
    live(mica, FULL, f"{STAMP}-other", "two")
    mica.set_recipient(STAMP, nominated=True)

    assert mica.is_in_force(mica.local_config)
    assert not mica.follow("two")
    assert mica.local_config == LocalConfig(STAMP, nominated=True)


def test_follow_with_none_nominated(mica: Microbox) -> None:
    assert mica.follow("one")
    assert mica.local_config == LocalConfig("one")

    assert not mica.follow("one")

    assert mica.follow("two")
    assert mica.local_config == LocalConfig("two")


def test_waiting_lists_the_outbox_messages_that_are_old_enough_oldest_first(mica: Microbox) -> None:
    now = time.time()

    for name, age in [("b.md", OUTBOX_WAIT_SECONDS + 5), ("a.md", OUTBOX_WAIT_SECONDS + 50), ("fresh.md", 1), (".draft.md", OUTBOX_WAIT_SECONDS + 5), ("notes.txt", OUTBOX_WAIT_SECONDS + 5)]:
        (mica.outbox / name).write_text("", encoding="utf-8")
        os.utime(mica.outbox / name, (now - age, now - age))

    assert mica.waiting(now) == [mica.outbox / "a.md", mica.outbox / "b.md"]


def test_waiting_is_empty_when_the_outbox_cannot_be_listed(mica: Microbox) -> None:
    mica.outbox.rmdir()
    assert mica.waiting(time.time()) == []


def test_a_broken_local_config_is_named(mica: Microbox) -> None:
    mica.local_config_path.write_text(f"{MICROSPACE_HEADER}[mail]\nrecipient = 7\n", encoding="utf-8")

    with pytest.raises(ConfigError, match=f"{LOCAL_CONFIG_NAME}: the recipient must be a string"):
        _ = mica.recipient


def test_setting_a_recipient_recreates_missing_gitignores(mica: Microbox) -> None:
    mica.gitignore_path.unlink()
    mica.space_gitignore_path.unlink()
    mica.set_recipient("one")
    assert mica.gitignore_path.read_text(encoding="utf-8") == gitignore_text()
    assert mica.space_gitignore_path.read_text(encoding="utf-8") == "/config.local.toml\n"


def test_setting_a_recipient_leaves_existing_gitignores_alone(mica: Microbox) -> None:
    mica.gitignore_path.write_text("mine\n", encoding="utf-8")
    mica.space_gitignore_path.write_text("config.local.toml\n", encoding="utf-8")
    mica.set_recipient("one")
    assert mica.gitignore_path.read_text(encoding="utf-8") == "mine\n"
    assert mica.space_gitignore_path.read_text(encoding="utf-8") == "config.local.toml\n"
