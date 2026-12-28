import tomllib

from pathlib import Path

import pytest

from conftest import MACROSPACE_HEADER, make_macrospace

from fx_macromail.config   import ConfigError
from fx_macromail.settings import Settings, SettingsSource, shipped_text, user_config_dir


SHIPPED = (".*", "__*", "node_modules", "target")


def test_the_user_config_is_the_suites(home: Path) -> None:
    assert user_config_dir() == home / ".config" / "fx-agents"


def test_the_shipped_defaults_are_explicit_toml() -> None:
    assert tomllib.loads(shipped_text())["exclude"] == list(SHIPPED)
    assert Settings.shipped() == Settings(SHIPPED)
    assert Settings.shipped().describe() == "exclude .*, __*, node_modules, target (from the shipped defaults)"


@pytest.mark.parametrize(("name", "excluded"), [
    (".git",         True),
    (".venv",        True),
    ("__pycache__",  True),
    ("__build",      True),
    ("_common",      False),
    ("node_modules", True),
    ("target",       True),
    ("targets",      False),
    ("Target",       False),
    ("src",          False),
])
def test_shipped_exclusions(name: str, excluded: bool) -> None:
    assert Settings.shipped().excludes(name) is excluded


def test_with_no_files_the_shipped_defaults_apply(tmp_path: Path, home: Path) -> None:
    source = SettingsSource.for_walk(tmp_path)

    assert source.paths == (home / ".config" / "fx-agents" / "macrospace.toml", home / ".config" / "fx-agents" / "macrospace.local.toml")
    assert source.load() == Settings.shipped()
    assert source.load().origin is None


def test_a_walk_in_a_macrospace_adds_its_config_and_twin(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "group" / "inner"
    root.mkdir(parents=True)
    path = make_macrospace(tmp_path, '["skip*"]')

    source = SettingsSource.for_walk(root)
    assert source.paths[2:] == (path, path.with_name("config.local.toml"))
    assert source.load() == Settings(("skip*",))
    assert source.load().describe() == f"exclude skip* (from {path})"


def _user(name: str, text: str) -> Path:
    path = user_config_dir() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_the_narrowest_file_that_sets_exclude_wins(tmp_path: Path) -> None:
    _user("macrospace.toml",       f'{MACROSPACE_HEADER}exclude = ["user"]\n')
    _user("macrospace.local.toml", f'{MACROSPACE_HEADER}exclude = ["userlocal"]\n')
    assert SettingsSource.for_walk(tmp_path).load().exclude == ("userlocal",)

    config = make_macrospace(tmp_path, '["space"]')
    assert SettingsSource.for_walk(tmp_path).load().exclude == ("space",)

    local = config.with_name("config.local.toml")
    local.write_text(f'{MACROSPACE_HEADER}exclude = []\n', encoding="utf-8")
    assert SettingsSource.for_walk(tmp_path).load() == Settings((), local)
    assert SettingsSource.for_walk(tmp_path).load().describe() == f"exclude nothing (from {local})"


def test_a_file_without_exclude_leaves_the_broader_one(tmp_path: Path) -> None:
    user = _user("macrospace.toml", f'{MACROSPACE_HEADER}exclude = ["user"]\n')
    make_macrospace(tmp_path).write_text(f"{MACROSPACE_HEADER}share-port = 1\n", encoding="utf-8")

    assert SettingsSource.for_walk(tmp_path).load() == Settings(("user",))
    assert SettingsSource.for_walk(tmp_path).load().origin == user


@pytest.mark.parametrize(("text", "message"), [
    ("exclude = ",                          "invalid TOML"),
    (f'{MACROSPACE_HEADER}exclude = "x"',   "exclude must be a list of strings"),
    (f"{MACROSPACE_HEADER}exclude = [1]",   "exclude must be a list of strings"),
    ("exclude = []\n",                      'not a version 2 fx-macrospace-config file: it needs format = "fx-macrospace-config" and version = 2, not None and None'),
    ('format = "fx-macrospace"\nversion = 1\nexclude = []\n', "not a version 2 fx-macrospace-config file"),
    ('format = "fx-macrospace-config"\nversion = true\n',     "not a version 2"),
    ('format = "fx-macrospace-config"\nversion = "2"\n',      "not a version 2"),
    ('format = "fx-microspace-config"\nversion = 2\n',        "not a version 2 fx-macrospace-config file"),
])
def test_bad_settings_name_the_file(tmp_path: Path, text: str, message: str) -> None:
    path = make_macrospace(tmp_path)
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ConfigError, match=message) as caught:
        SettingsSource.for_walk(tmp_path).load()

    assert str(caught.value).startswith(f"{path}: ")


def test_unreadable_settings(tmp_path: Path) -> None:
    (user_config_dir() / "macrospace.toml").mkdir(parents=True)

    with pytest.raises(ConfigError, match=r"macrospace.toml: unreadable"):
        SettingsSource.for_walk(tmp_path).load()


def test_the_coordinator_comes_from_the_narrowest_file_that_names_one(tmp_path: Path, home: Path) -> None:
    path = make_macrospace(tmp_path)
    assert SettingsSource.for_walk(tmp_path).load().coordinator is None

    path.write_text(f'{MACROSPACE_HEADER}exclude = ["skip*"]\ncoordinator = "arch"\n', encoding="utf-8")
    path.with_name("config.local.toml").write_text(f'{MACROSPACE_HEADER}exclude = ["mine*"]\n', encoding="utf-8")

    settings = SettingsSource.for_walk(tmp_path).load()
    assert (settings.exclude, settings.coordinator) == (("mine*",), "arch")

    path.with_name("config.local.toml").write_text(f'{MACROSPACE_HEADER}coordinator = "boss"\n', encoding="utf-8")
    assert SettingsSource.for_walk(tmp_path).load().coordinator == "boss"


def test_a_coordinator_must_be_a_string(tmp_path: Path, home: Path) -> None:
    make_macrospace(tmp_path).write_text(f"{MACROSPACE_HEADER}coordinator = 1\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="coordinator must be a string"):
        SettingsSource.for_walk(tmp_path).load()
