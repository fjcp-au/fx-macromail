"""
The TOML files macromail owns: settings, registrations and identity files, read, checked and written.
"""

from datetime import datetime, timedelta, timezone
from pathlib  import Path

import pytest

from fx_macromail.config    import ConfigError, IdentityFile, Registration, Settings, read, toml_lines
from fx_macromail.templates import shipped


SHIPPED = shipped("config.toml")
SOURCE  = Path("config.toml")
OFFSET  = timezone(timedelta(hours=11))


def settings_text(**changes: str | None) -> str:
    """
    The shipped settings with the named ones (underscores for hyphens) set to the given TOML value, or left out when None.
    """

    lines = []

    for line in SHIPPED.splitlines():
        key = line.split("=")[0].strip().replace("-", "_")

        match changes.get(key, ...):
            case None:     continue
            case str(new): lines.append(f"{key.replace('_', '-')} = {new}")
            case _:        lines.append(line)

    return "\n".join(lines) + "\n"


class TestRead:
    def test_a_missing_file_is_an_error_naming_it(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="can't be read"):
            read(tmp_path / "none.toml", "x")

    def test_bad_toml_is_an_error(self, tmp_path: Path) -> None:
        (path := tmp_path / "a.toml").write_text("= =", encoding="utf-8")

        with pytest.raises(ConfigError, match="can't be read"):
            read(path, "x")

    def test_another_format_is_refused(self, tmp_path: Path) -> None:
        (path := tmp_path / "a.toml").write_text('format = "y"\nversion = 1\n', encoding="utf-8")

        with pytest.raises(ConfigError, match="its format is 'y', not 'x'"):
            read(path, "x")

    def test_another_version_is_refused(self, tmp_path: Path) -> None:
        (path := tmp_path / "a.toml").write_text('format = "x"\nversion = 2\n', encoding="utf-8")

        with pytest.raises(ConfigError, match="its version is 2, not 1"):
            read(path, "x")


class TestSettings:
    def test_the_shipped_settings_are_read(self) -> None:
        assert Settings.from_text(SHIPPED, SOURCE) == Settings(thread_limit=30, watch_interval=1.0, watch_timeout=30.0, deadline=20.0, log_level="info", log_keep_days=30)

    def test_seconds_may_be_fractions(self) -> None:
        assert Settings.from_text(settings_text(watch_interval="0.5"), SOURCE).watch_interval == 0.5

    def test_they_are_read_from_a_file(self, tmp_path: Path) -> None:
        (path := tmp_path / "config.toml").write_text(SHIPPED, encoding="utf-8")
        assert Settings.from_path(path).thread_limit == 30

    @pytest.mark.parametrize("key", ["thread_limit", "watch_interval", "watch_timeout", "deadline", "log_level", "log_keep_days"])
    def test_every_setting_is_required(self, key: str) -> None:
        with pytest.raises(ConfigError, match=f"the setting '{key.replace('_', '-')}' is missing"):
            Settings.from_text(settings_text(**{key: None}), SOURCE)

    @pytest.mark.parametrize(("key", "value", "message"), [
        ("thread_limit",   '"30"', "is not a whole number"),
        ("thread_limit",   "true", "is not a whole number"),
        ("thread_limit",   "1.5",  "is not a whole number"),
        ("thread_limit",   "0",    "must be more than 0"),
        ("watch_interval", '"1"',  "is not a number"),
        ("watch_interval", "true", "is not a number"),
        ("deadline",       "-1",   "must be more than 0"),
        ("log_level",      "3",    "is not a string"),
        ("log_level",      '"loud"', "not one of"),
        ("log_keep_days",  "0",    "must be more than 0"),
    ])
    def test_a_bad_value_is_refused(self, key: str, value: str, message: str) -> None:
        with pytest.raises(ConfigError, match=message):
            Settings.from_text(settings_text(**{key: value}), SOURCE)


class TestRegistration:
    def test_it_round_trips(self, tmp_path: Path) -> None:
        registration = Registration("a/b", datetime(2027, 1, 2, 9, 0, tzinfo=OFFSET), alias_of="c")
        (path := tmp_path / "mailbox.toml").write_text(registration.to_text(), encoding="utf-8")

        assert Registration.from_path(path) == registration

    def test_it_is_written_aligned_without_the_missing_alias(self) -> None:
        text = Registration("a", datetime(2027, 1, 2, 9, 0, tzinfo=OFFSET)).to_text()
        assert text == 'format     = "fx-macromail-mailbox"\nversion    = 1\naddress    = "a"\nregistered = 2027-01-02T09:00:00+11:00\n'

    def test_a_time_without_an_offset_is_refused(self, tmp_path: Path) -> None:
        (path := tmp_path / "mailbox.toml").write_text('format = "fx-macromail-mailbox"\nversion = 1\naddress = "a"\nregistered = 2027-01-02T09:00:00\n', encoding="utf-8")

        with pytest.raises(ConfigError, match="'registered' has no offset"):
            Registration.from_path(path)

    def test_a_bad_address_is_refused(self, tmp_path: Path) -> None:
        (path := tmp_path / "mailbox.toml").write_text('format = "fx-macromail-mailbox"\nversion = 1\naddress = "A"\nregistered = 2027-01-02T09:00:00+11:00\n', encoding="utf-8")

        with pytest.raises(ConfigError, match="'address': 'A' is not a valid address"):
            Registration.from_path(path)

    def test_a_registered_that_is_no_time_is_refused(self, tmp_path: Path) -> None:
        (path := tmp_path / "mailbox.toml").write_text('format = "fx-macromail-mailbox"\nversion = 1\naddress = "a"\nregistered = "today"\n', encoding="utf-8")

        with pytest.raises(ConfigError, match="is not a date-time with offset"):
            Registration.from_path(path)


class TestIdentityFile:
    @pytest.mark.parametrize("office", [None, Path("/po")])
    def test_it_round_trips(self, tmp_path: Path, office: Path | None) -> None:
        identity = IdentityFile("a/b", office)
        (path := tmp_path / ".macromail").write_text(identity.to_text(), encoding="utf-8")

        assert IdentityFile.from_path(path) == identity

    def test_a_relative_post_office_is_refused(self, tmp_path: Path) -> None:
        (path := tmp_path / ".macromail").write_text('format = "fx-macromail-identity"\nversion = 1\naddress = "a"\npost-office = "po"\n', encoding="utf-8")

        with pytest.raises(ConfigError, match="not an absolute path"):
            IdentityFile.from_path(path)

    def test_strings_are_written_as_toml_strings(self) -> None:
        assert toml_lines({"a": 'x "y" é'}) == 'a = "x \\"y\\" é"\n'
