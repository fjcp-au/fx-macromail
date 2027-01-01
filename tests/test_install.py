"""
Making a config file from its shipped copy, or adding the settings it lacks: the shipped files are flat, so each setting can be appended alone.
"""

import tomllib

from pathlib import Path

import pytest

from fx_macromail.install   import SETTING, Installed, install, settings_of
from fx_macromail.templates import shipped


FORMAT = "fx-macromail-test"
TEXT   = f'format  = "{FORMAT}"\nversion = 1\n\n# A comment.\nsize = 3\n'


@pytest.mark.parametrize("name", ["config.toml", "user-config.toml"])
def test_each_shipped_config_is_flat_so_the_upgrade_can_append_to_it(name: str) -> None:
    text  = shipped(name)
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]

    assert all(SETTING.match(line) and len(tomllib.loads(line)) == 1 for line in lines)
    assert [setting.key for setting in settings_of(text)] == list(tomllib.loads(text))


def test_a_setting_after_a_blank_line_has_no_comment() -> None:
    assert settings_of("# header\n\nformat = 1\n")[0].block == "format = 1\n"


def test_a_comment_with_no_setting_after_it_is_no_setting() -> None:
    assert [setting.key for setting in settings_of("a = 1\n\n# b = 2\n")] == ["a"]


def test_it_makes_the_file_and_its_folders(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "config.toml"

    assert install(path, TEXT, FORMAT) == Installed(made=True, added=[])
    assert path.read_text(encoding="utf-8") == TEXT


def test_it_adds_a_missing_setting_with_its_comment(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(f'format = "{FORMAT}"\nversion = 1', encoding="utf-8")

    installed = install(path, TEXT, FORMAT)

    assert installed.added_lines() == ["added the setting: size = 3"]
    assert path.read_text(encoding="utf-8") == f'format = "{FORMAT}"\nversion = 1\n\n# A comment.\nsize = 3\n'


def test_a_complete_file_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(TEXT, encoding="utf-8")

    assert install(path, TEXT, FORMAT) == Installed(made=False, added=[])
