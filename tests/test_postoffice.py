"""
The post office: which one is used, `init` making one or adding settings to it, and refusing a folder that isn't one.
"""

import tomllib

from pathlib import Path

import pytest

from fx_macromail.address    import AddressError
from fx_macromail.config     import ConfigError
from fx_macromail.identity   import Identity
from fx_macromail.mailbox    import register
from fx_macromail.postoffice import SETTING, PostOffice, PostOfficeError, Source, default_root, settings_of
from fx_macromail.templates  import shipped


class TestLocate:
    def test_the_option_wins(self, tmp_path: Path) -> None:
        identity = Identity(tmp_path / "id", "a", Path("/from/identity"))
        assert PostOffice.locate(Path("/from/option"), identity) == PostOffice(Path("/from/option"), Source.OPTION)

    def test_then_the_identity_files(self, tmp_path: Path) -> None:
        identity = Identity(tmp_path / "id", "a", Path("/from/identity"))
        assert PostOffice.locate(None, identity) == PostOffice(Path("/from/identity"), Source.IDENTITY)

    @pytest.mark.parametrize("identity", [None, Identity(Path("/id"), "a")])
    def test_then_the_default(self, identity: Identity | None, home: Path) -> None:
        assert PostOffice.locate(None, identity) == PostOffice(home / ".local" / "share" / "fx-macromail" / "postoffice", Source.DEFAULT)

    def test_an_absolute_data_home_is_used(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
        assert default_root() == tmp_path / "data" / "fx-macromail" / "postoffice"

    @pytest.mark.parametrize("value", ["", "relative/data"])
    def test_a_data_home_that_is_not_absolute_counts_as_unset(self, value: str, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("XDG_DATA_HOME", value)
        assert default_root() == home / ".local" / "share" / "fx-macromail" / "postoffice"


class TestInit:
    def test_it_makes_a_post_office_with_the_shipped_settings(self, tmp_path: Path) -> None:
        office = PostOffice(tmp_path / "a" / "po", Source.OPTION)

        assert office.init() == [f"made the post office {office.root}"]
        assert office.config_path.read_text(encoding="utf-8") == shipped("config.toml")
        assert office.mailboxes.is_dir()
        assert office.settings().thread_limit == 30

    def test_again_it_changes_nothing(self, office: PostOffice) -> None:
        before = office.config_path.read_text(encoding="utf-8")

        assert office.init() == [f"{office.root} is already a post office, with every setting"]
        assert office.config_path.read_text(encoding="utf-8") == before

    def test_it_adds_each_missing_setting_and_keeps_the_rest(self, office: PostOffice) -> None:
        kept = "".join(line + "\n" for line in shipped("config.toml").splitlines() if not line.startswith(("deadline", "log-level"))).rstrip("\n")
        office.config_path.write_text(kept.replace("thread-limit = 30", "thread-limit = 12"), encoding="utf-8")

        added = office.init()

        assert [line.split(":")[0] for line in added] == ["added the setting"] * 2
        assert office.settings().thread_limit == 12
        assert office.settings().deadline == 20.0
        assert office.settings().log_level == "info"

    def test_each_added_setting_comes_with_its_comment(self, office: PostOffice) -> None:
        office.config_path.write_text(shipped("config.toml").replace("log-keep-days = 30", ""), encoding="utf-8")

        office.init()

        assert office.config_path.read_text(encoding="utf-8").endswith("\n\n# How many days of log files are kept.\nlog-keep-days = 30\n")

    def test_the_shipped_config_is_flat_so_the_upgrade_can_append_to_it(self) -> None:
        lines = [line for line in shipped("config.toml").splitlines() if line and not line.startswith("#")]

        assert all(SETTING.match(line) and len(tomllib.loads(line)) == 1 for line in lines)
        assert [setting.key for setting in settings_of(shipped("config.toml"))] == list(tomllib.loads(shipped("config.toml")))

    def test_a_setting_after_a_blank_line_has_no_comment(self) -> None:
        assert settings_of("# header\n\nformat = 1\n")[0].block == "format = 1\n"

    def test_it_makes_a_missing_mailboxes_folder(self, office: PostOffice) -> None:
        office.mailboxes.rmdir()
        office.init()
        assert office.mailboxes.is_dir()

    def test_it_refuses_a_config_of_another_format(self, tmp_path: Path) -> None:
        office = PostOffice(tmp_path, Source.OPTION)
        office.config_path.write_text('format = "other"\nversion = 1\n', encoding="utf-8")

        with pytest.raises(ConfigError, match="its format is 'other'"):
            office.init()


class TestSettings:
    @pytest.mark.parametrize("missing", ["config.toml", "mailboxes"])
    def test_a_folder_that_is_not_a_post_office_is_refused_naming_init(self, office: PostOffice, missing: str) -> None:
        target = office.root / missing

        if target.is_dir():
            target.rmdir()
        else:
            target.unlink()

        with pytest.raises(PostOfficeError, match="is not a post office: run `macromail init`"):
            office.settings()


class TestMailboxes:
    def test_it_lists_the_registered_mailboxes(self, office: PostOffice, tmp_path: Path) -> None:
        register(office.mailboxes, "a", Identity(tmp_path / ".macromail", "a"))
        assert office.all_mailboxes() == [office.mailbox("a")]

    @pytest.mark.parametrize("name", ["../x", "a/../../x", "A"])
    def test_a_mailbox_is_only_ever_of_a_valid_address(self, office: PostOffice, name: str) -> None:
        with pytest.raises(AddressError, match="not a valid address"):
            office.mailbox(name)
