"""
The user's own config.toml: where it is, `init` making or upgrading it, and the log settings every command reads from it.
"""

from datetime import datetime, timedelta, timezone
from pathlib  import Path

import pytest

from fx_macromail.config     import ConfigError, LogSettings, user_config_path
from fx_macromail.templates  import shipped
from fx_macromail.userconfig import init_user_config, log_settings, shipped_log_settings


class TestPath:
    def test_it_is_under_the_home_config_folder(self, home: Path) -> None:
        assert user_config_path() == home / ".config" / "fx-macromail" / "config.toml"

    def test_an_absolute_config_home_is_used(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
        assert user_config_path() == tmp_path / "config" / "fx-macromail" / "config.toml"

    @pytest.mark.parametrize("value", ["", "relative/config"])
    def test_a_config_home_that_is_not_absolute_counts_as_unset(self, value: str, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", value)
        assert user_config_path() == home / ".config" / "fx-macromail" / "config.toml"


class TestInit:
    def test_it_makes_the_file_from_the_shipped_one(self) -> None:
        user_config_path().unlink()

        assert init_user_config() == [f"made the user config {user_config_path()}"]
        assert user_config_path().read_text(encoding="utf-8") == shipped("user-config.toml")

    def test_again_it_changes_nothing(self) -> None:
        assert init_user_config() == [f"{user_config_path()} already has every setting"]

    def test_it_adds_a_missing_setting_and_keeps_the_rest(self) -> None:
        path = user_config_path()
        path.write_text('format = "fx-macromail-user"\nversion = 1\nlog-level = "debug"\n', encoding="utf-8")

        assert init_user_config() == ["added the setting: log-keep-days = 30"]
        assert log_settings() == LogSettings(level="debug", keep_days=30, keep_since=None)


class TestLogSettings:
    def test_the_shipped_ones(self) -> None:
        assert shipped_log_settings() == LogSettings(level="info", keep_days=30, keep_since=None)

    def test_they_are_read_from_the_file(self) -> None:
        path = user_config_path()
        path.write_text(path.read_text(encoding="utf-8") + "log-keep-since = 2027-01-02T09:30:00+11:00\n", encoding="utf-8")

        assert log_settings().keep_since == datetime(2027, 1, 2, 9, 30, tzinfo=timezone(timedelta(hours=11)))

    def test_no_file_is_refused_naming_init(self) -> None:
        user_config_path().unlink()

        with pytest.raises(ConfigError, match="no user config .*: run `macromail init` to make it"):
            log_settings()

    @pytest.mark.parametrize(("line", "message"), [
        ("log-keep-since = 2027-01-02T09:30:00", "'log-keep-since' has no offset"),
        ("log-keep-since = 2027-01-02",          "'log-keep-since' is not a date-time with offset"),
    ])
    def test_a_keep_since_without_an_offset_is_refused(self, line: str, message: str) -> None:
        path = user_config_path()
        path.write_text(path.read_text(encoding="utf-8") + line + "\n", encoding="utf-8")

        with pytest.raises(ConfigError, match=message):
            log_settings()

    @pytest.mark.parametrize(("old", "new", "message"), [
        ('log-level = "info"', 'log-level = "loud"', "not one of"),
        ('log-level = "info"', "",                   "'log-level' is missing"),
        ("log-keep-days = 30", "log-keep-days = 0",  "must be more than 0"),
        ('format  = "fx-macromail-user"', 'format = "fx-macromail-postoffice"', "its format is 'fx-macromail-postoffice'"),
    ])
    def test_a_bad_setting_is_refused_naming_it(self, old: str, new: str, message: str) -> None:
        path = user_config_path()
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")

        with pytest.raises(ConfigError, match=message):
            log_settings()
