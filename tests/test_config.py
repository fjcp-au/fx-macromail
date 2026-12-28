from pathlib import Path

import pytest

from conftest import MICROSPACE_HEADER

from fx_macromail.config import ConfigError, LocalConfig, MailSettings, MicroboxConfig, code_address, conversation_id, is_valid_address, slugify


@pytest.mark.parametrize("address", ["mica", "macs", "a", "isos2", "2mica", "fxmacromail"])
def test_valid_addresses(address: str) -> None:
    assert is_valid_address(address)
    assert MicroboxConfig(address).address == address


@pytest.mark.parametrize("address", ["", "Mica", "mica ", "mi_ca", "fx-mica", "-mica", "café"])
def test_invalid_addresses(address: str) -> None:
    assert not is_valid_address(address)

    with pytest.raises(ConfigError, match="invalid address"):
        MicroboxConfig(address)


@pytest.mark.parametrize(("name", "slug"), [
    ("mica",                "mica"),
    ("fx-macromail",        "fxmacromail"),
    ("FX Agents (Arch)",    "fxagentsarch"),
    ("  my_repo.v2!  ",     "myrepov2"),
    ("2026 -- notes",       "2026notes"),
    ("café",                "caf"),
    ("---",                 ""),
])
def test_slugify(name: str, slug: str) -> None:
    assert slugify(name) == slug
    assert is_valid_address(slug) == bool(slug)


@pytest.mark.parametrize(("text", "address"), [("mica", "mica"), ("MICA", "mica"), ("Isos2", "isos2"), ("2026", "2026")])
def test_code_addresses_are_lowercased(text: str, address: str) -> None:
    assert code_address(text) == address


@pytest.mark.parametrize("text", ["", "fx-mica", "mi_ca", " mica", "café", "a.b"])
def test_code_addresses_are_letters_and_digits_only(text: str) -> None:
    with pytest.raises(ConfigError, match="letters and digits only"):
        code_address(text)


def mail(body: str) -> str:
    return f"{MICROSPACE_HEADER}[mail]\n{body}"


def test_round_trip(tmp_path: Path) -> None:
    path    = tmp_path / "config.toml"
    section = MicroboxConfig("mica").to_section()
    path.write_text(MICROSPACE_HEADER + section, encoding="utf-8")

    assert section.startswith("[mail]\n# This microspace's mail, in .microspace/mail/")
    assert section.endswith('address = "mica"\n')
    assert "{{" not in section
    assert MicroboxConfig.from_path(path) == MicroboxConfig("mica")


def test_unknown_keys_are_ignored() -> None:
    assert MicroboxConfig.from_toml(mail('address = "mica"\nfuture = 1\n') + "[toolbox]\nrules = []\n").address == "mica"


@pytest.mark.parametrize(("text", "message"), [
    ("address = ",                    "invalid TOML"),
    (MICROSPACE_HEADER,               r"no address in \[mail\]"),
    (mail("address = 7"),             "must be a string, not int"),
    (mail('address = "Bad-1"'),       "invalid address"),
    (f"{MICROSPACE_HEADER}mail = 1",  r"mail must be a table, \[mail\]"),
    ('[mail]\naddress = "mica"',      r'not a version 2 fx-microspace-config file: it needs format = "fx-microspace-config" and version = 2, not None and None'),
    ('format = "fx-microspace-config"\nversion = 1\n[mail]\naddress = "mica"', "not 'fx-microspace-config' and 1"),
    ('format = "fx-macrospace-config"\nversion = 2\n[mail]\naddress = "mica"', "not a version 2 fx-microspace-config file"),
])
def test_bad_config(text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        MicroboxConfig.from_toml(text)


def test_unreadable_config(tmp_path: Path) -> None:
    (tmp_path / "missing.toml").mkdir()
    (tmp_path / "binary.toml").write_bytes(b"\xff\xfe")

    for name in ("missing.toml", "binary.toml", "absent.toml"):
        with pytest.raises(ConfigError, match="unreadable"):
            MicroboxConfig.from_path(tmp_path / name)


RECIPIENT = "2026-11-06-130102+1100"


@pytest.mark.parametrize("text", [RECIPIENT, "2026-11-04-212724+1100-rename-convo", "x", "a.b_c"])
def test_valid_conversation_ids(text: str) -> None:
    assert conversation_id(text) == text


@pytest.mark.parametrize("text", ["", "a b", 'a"b', "a\\b", "a/b", ".hidden", "a\x00b", "a\x7f", "tab\there"])
def test_invalid_conversation_ids(text: str) -> None:
    with pytest.raises(ConfigError, match="invalid conversation id"):
        conversation_id(text)


@pytest.mark.parametrize("nominated", [False, True])
def test_a_local_config_round_trip(tmp_path: Path, nominated: bool) -> None:
    path = tmp_path / "config.local.toml"
    path.write_text(MICROSPACE_HEADER + LocalConfig(RECIPIENT, nominated).to_section(), encoding="utf-8")

    assert f'recipient = "{RECIPIENT}"\n' in (text := path.read_text(encoding="utf-8"))
    assert text.endswith(f"nominated = {str(nominated).lower()}\n")
    assert LocalConfig.from_path(path) == LocalConfig(RECIPIENT, nominated)


def test_a_local_config_without_nominated_is_followed() -> None:
    assert LocalConfig.from_toml(mail(f'recipient = "{RECIPIENT}"\n')) == LocalConfig(RECIPIENT, nominated=False)


def test_no_local_config_or_no_mail_in_it_is_no_recipient(tmp_path: Path) -> None:
    assert LocalConfig.from_path(tmp_path / "config.local.toml") == LocalConfig()
    assert LocalConfig.from_toml(MICROSPACE_HEADER) == LocalConfig()
    assert LocalConfig().to_section() == ""


def test_a_local_config_of_another_version_is_refused() -> None:
    with pytest.raises(ConfigError, match="not a version 2 fx-microspace-config file"):
        LocalConfig.from_toml(f'recipient = "{RECIPIENT}"\n')


def test_an_unreadable_local_config(tmp_path: Path) -> None:
    path = tmp_path / "config.local.toml"
    path.write_bytes(b"\xff")

    with pytest.raises(ConfigError, match="unreadable"):
        LocalConfig.from_path(path)


@pytest.mark.parametrize(("text", "message"), [
    ("recipient = 7",     "the recipient must be a string, not int"),
    ('recipient = "a b"', "invalid recipient 'a b'"),
    ("recipient = ",      "invalid TOML"),
    ('nominated = "yes"', "nominated must be true or false, not str"),
])
def test_bad_local_configs(text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        LocalConfig.from_toml(mail(text))


def test_a_missing_tracked_config_is_unreadable(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unreadable"):
        MicroboxConfig.from_path(tmp_path / "config.toml")


@pytest.mark.parametrize(("text", "message"), [
    ('recipient = "x"',             "no address"),
    ('address = 7\nrecipient = "x"', "the address must be a string, not int"),
])
def test_bad_addresses(text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        MicroboxConfig.from_toml(mail(text))


def test_aliases_are_read_and_the_narrower_table_wins_whole() -> None:
    broad  = MailSettings.from_toml(f'{MICROSPACE_HEADER}[mail.aliases]\na = "b"\n')
    narrow = MailSettings.from_toml(f'{MICROSPACE_HEADER}[mail.aliases]\nc = "d"\n')

    assert broad.aliases == {"a": "b"}
    assert broad.over(narrow).aliases == {"c": "d"}
    assert broad.over(MailSettings()).aliases == {"a": "b"}
    assert MailSettings.from_toml(MICROSPACE_HEADER).aliases is None


@pytest.mark.parametrize("body", ['[mail.aliases]\na = 3\n', '[mail.aliases]\n"a b" = "c"\n', '[mail.aliases]\na = "c d"\n', '[mail]\naliases = "x"\n'])
def test_a_bad_alias_table_is_refused(body: str) -> None:
    with pytest.raises(ConfigError, match="alias"):
        MailSettings.from_toml(f"{MICROSPACE_HEADER}{body}")
