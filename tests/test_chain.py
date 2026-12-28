"""
`[mail]` read over the whole microspace-kind config chain: the user's `microspace.toml`, the macrospace's, then the microspace's own, each shared then `.local`.
"""

import re

from pathlib import Path

import pytest

from conftest import Recorder, Space, Spaces, make_macrospace, microspace_config, write_config

from fx_macromail.config   import ConfigError, MailSettings, NoAddressError
from fx_macromail.scanner  import Mover
from fx_macromail.settings import user_config_dir


def put(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(microspace_config(body), encoding="utf-8")
    return path


def user_file(name: str, body: str) -> Path:
    return put(user_config_dir() / name, body)


def macrospace_file(spaces: Spaces, name: str, body: str) -> Path:
    make_macrospace(spaces.directory)
    return put(spaces.directory / ".macrospace" / name, body)


@pytest.fixture
def bare(spaces: Spaces) -> Space:
    """
    A microspace with mail whose own config sets no address, so any address must come from a broader file.
    """

    space = spaces.new("bare", "bare")
    write_config(space, "")
    return space


def test_settings_of_one_file(tmp_path: Path) -> None:
    text = microspace_config('[mail]\naddress = "mica"\nrecipient = "one"\nnominated = false\n')
    assert MailSettings.from_toml(text, tmp_path) == MailSettings("mica", tmp_path)
    assert MailSettings.from_toml(microspace_config(), tmp_path) == MailSettings()


def test_the_narrower_address_wins() -> None:
    broad = MailSettings("broad", Path("broad.toml"))

    assert broad.over(MailSettings()) == broad
    assert broad.over(MailSettings("mica", Path("mica.toml"))) == MailSettings("mica", Path("mica.toml"))


def test_settings_from_paths_skip_files_that_are_not_there(tmp_path: Path) -> None:
    broad  = put(tmp_path / "broad.toml",  '[mail]\naddress = "broad"\n')
    narrow = put(tmp_path / "narrow.toml", '[mail]\nrecipient = "two"\n')

    assert MailSettings.from_paths([broad, tmp_path / "gone.toml", narrow]) == MailSettings("broad", broad)
    assert MailSettings.from_paths([tmp_path / "gone.toml"]) == MailSettings()


def test_a_file_that_cannot_be_used_is_named(tmp_path: Path) -> None:
    broad = put(tmp_path / "broad.toml", '[mail]\naddress = 7\n')

    with pytest.raises(ConfigError, match=f"{re.escape(str(broad))}: the address must be a string, not int"):
        MailSettings.from_paths([broad])


def test_the_chain_runs_broadest_first(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    make_macrospace(spaces.directory)
    user  = user_config_dir()
    macro = spaces.directory / ".macrospace"

    assert mica.microbox.chain_paths == (
        user / "microspace.toml", user / "microspace.local.toml", macro / "microspace.toml", macro / "microspace.local.toml", mica.microbox.config_path, mica.microbox.local_config_path,
    )


def test_a_microspace_outside_a_macrospace_has_the_user_and_its_own_files(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    user = user_config_dir()

    assert mica.microbox.chain_paths == (user / "microspace.toml", user / "microspace.local.toml", mica.microbox.config_path, mica.microbox.local_config_path)


@pytest.mark.parametrize("name", ["microspace.toml", "microspace.local.toml"])
def test_the_address_comes_from_the_users_files(bare: Space, name: str) -> None:
    user_file(name, '[mail]\naddress = "shared"\n')
    assert bare.microbox.config.address == "shared"


@pytest.mark.parametrize("name", ["microspace.toml", "microspace.local.toml"])
def test_the_address_comes_from_the_macrospaces_files(bare: Space, spaces: Spaces, name: str) -> None:
    macrospace_file(spaces, name, '[mail]\naddress = "shared"\n')
    assert bare.microbox.config.address == "shared"


def test_the_narrowest_file_sets_the_address_and_is_named(bare: Space, spaces: Spaces) -> None:
    user_file("microspace.toml", '[mail]\naddress = "user"\n')
    macro = macrospace_file(spaces, "microspace.local.toml", '[mail]\naddress = "macro"\n')
    assert (bare.microbox.config.address, bare.microbox.mail_settings.source) == ("macro", macro)

    write_config(bare, '[mail]\naddress = "mica"\n')
    assert (bare.microbox.config.address, bare.microbox.mail_settings.source) == ("mica", bare.microbox.config_path)


def test_the_recipient_is_the_microspaces_own_and_no_broader_file_sets_it(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    user_file("microspace.local.toml", '[mail]\nrecipient = "one"\nnominated = true\n')
    macrospace_file(spaces, "microspace.toml", '[mail]\nrecipient = 7\n')
    write_config(mica, '[mail]\naddress = "mica"\nrecipient = "two"\n')
    assert (mica.microbox.recipient, mica.microbox.local_config.nominated) == (None, False)

    write_config(mica, '[mail]\nrecipient = "two"\n', local=True)
    assert (mica.microbox.recipient, mica.microbox.local_config.nominated) == ("two", False)


def test_no_address_anywhere_is_named_as_the_microspaces_own(bare: Space) -> None:
    with pytest.raises(NoAddressError, match=f"{re.escape(str(bare.microbox.config_path))}: no address in .mail., here or in a broader config"):
        _ = bare.microbox.config


def test_a_broader_file_that_cannot_be_used_is_a_config_error_naming_it(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    bad  = macrospace_file(spaces, "microspace.toml", '[mail]\naddress = 7\n')

    with pytest.raises(ConfigError, match=f"{re.escape(str(bad))}: the address must be a string, not int"):
        _ = mica.microbox.config


def test_a_broader_files_address_is_the_microboxs_at_load(mover: Mover, recorder: Recorder, bare: Space, spaces: Spaces) -> None:
    macrospace_file(spaces, "microspace.toml", '[mail]\naddress = "shared"\n')
    mover.load([bare.root])

    assert [(status.address, status.state) for status in recorder.last_report()] == [("shared", "ok")]


def test_a_broader_file_that_cannot_be_used_makes_the_microbox_bad_naming_the_file(mover: Mover, recorder: Recorder, spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    bad  = user_file("microspace.toml", '[mail]\naddress = 7\n')
    mover.load([mica.root])

    status = recorder.last_report()[0]
    assert (status.state, status.detail) == ("bad-config", f"{bad}: the address must be a string, not int")


def test_a_broader_files_recipient_is_not_the_microspaces(mover: Mover, recorder: Recorder, spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    mover.load([mica.root])

    macrospace_file(spaces, "microspace.local.toml", '[mail]\nrecipient = "one"\nnominated = true\n')
    mover.scan()
    assert recipient(recorder) == (None, None)

    mica.microbox.set_recipient("two")
    mover.scan()
    assert recipient(recorder)[0] == "two"


def recipient(recorder: Recorder) -> tuple[str | None, bool | None]:
    status = recorder.last_report()[0]
    return status.recipient, status.nominated
