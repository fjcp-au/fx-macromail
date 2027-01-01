"""
The command line: init, register, whoami, alias and addresses, end to end, with their output and exit codes.
"""

from pathlib import Path

import pytest

from fx_macromail.__main__  import main
from fx_macromail.identity  import IDENTITY_NAME
from fx_macromail.templates import shipped


@pytest.fixture
def po(tmp_path: Path) -> Path:
    root = tmp_path / "po"
    assert main(["init", "--post-office", str(root)]) == 0
    return root


@pytest.fixture
def registered(po: Path, tmp_path: Path) -> Path:
    (work := tmp_path / "work").mkdir()
    assert main(["register", "fx/me", "--post-office", str(po), "--identity", str(work / IDENTITY_NAME)]) == 0
    return work / IDENTITY_NAME


class TestInit:
    def test_it_makes_the_post_office_and_says_so(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["--post-office", str(tmp_path / "po"), "init"]) == 0
        assert f"made the post office {tmp_path / 'po'}" in capsys.readouterr().err
        assert (tmp_path / "po" / "config.toml").read_text(encoding="utf-8") == shipped("config.toml")

    def test_it_makes_the_default_one(self, home: Path) -> None:
        assert main(["init"]) == 0
        assert (home / ".local" / "share" / "fx-macromail" / "postoffice" / "mailboxes").is_dir()

    def test_the_log_level_option_is_used(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["init", "--post-office", str(tmp_path / "po"), "--log-level", "error"]) == 0
        assert "INFO" not in capsys.readouterr().err

    def test_a_broken_post_office_fails(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        (root := tmp_path / "po").mkdir()
        (root / "config.toml").write_text('format = "other"\nversion = 1\n', encoding="utf-8")

        assert main(["init", "--post-office", str(root)]) == 1
        assert "ERROR: macromail:" in capsys.readouterr().err


class TestRegister:
    def test_it_writes_the_identity_here_by_default(self, po: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["register", "fx/here", "--post-office", str(po)]) == 0
        assert f"registered fx/here; identity file {tmp_path / IDENTITY_NAME}" in capsys.readouterr().out
        assert f'post-office = "{po}"' in (tmp_path / IDENTITY_NAME).read_text(encoding="utf-8")

    def test_without_the_option_the_identity_names_no_post_office(self, home: Path, tmp_path: Path) -> None:
        assert main(["init"]) == 0
        assert main(["register", "fx/here"]) == 0
        assert "post-office" not in (tmp_path / IDENTITY_NAME).read_text(encoding="utf-8")

    def test_a_taken_name_fails(self, registered: Path, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["register", "fx/me", "--post-office", str(po)]) == 1
        assert "fx/me is taken" in capsys.readouterr().err

    def test_a_folder_that_is_not_a_post_office_fails_naming_init(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["register", "fx/me", "--post-office", str(tmp_path / "none")]) == 1
        assert "run `macromail init`" in capsys.readouterr().err

    def test_an_identity_file_above_is_not_used(self, registered: Path, po: Path) -> None:
        (below := registered.parent / "below").mkdir()
        assert main(["register", "fx/below", "--post-office", str(po), "--identity", str(below / IDENTITY_NAME)]) == 0


class TestWhoami:
    def test_it_prints_the_address_the_identity_and_the_post_office(self, registered: Path, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["whoami", "--identity", str(registered)]) == 0
        out = capsys.readouterr().out
        assert "address:     fx/me" in out
        assert f"identity:    {registered}" in out
        assert f"post office: {po} (from the identity file)" in out

    def test_it_finds_the_identity_walking_up(self, registered: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        (deep := registered.parent / "a" / "b").mkdir(parents=True)
        monkeypatch.chdir(deep)

        assert main(["whoami"]) == 0
        assert "address:     fx/me" in capsys.readouterr().out

    def test_without_an_identity_it_fails_naming_register(self, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["whoami", "--post-office", str(po)]) == 1
        assert "run `macromail register NAME` first" in capsys.readouterr().err

    def test_an_address_not_registered_there_fails(self, registered: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        main(["init", "--post-office", str(other := tmp_path / "other")])

        assert main(["whoami", "--identity", str(registered), "--post-office", str(other)]) == 1
        assert "which is not registered at" in capsys.readouterr().err


class TestAlias:
    def test_it_registers_an_alias_and_addresses_lists_it(self, registered: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["alias", "fx/old", "--identity", str(registered)]) == 0
        assert "registered fx/old as an alias of fx/me" in capsys.readouterr().out

        assert main(["addresses", "--identity", str(registered)]) == 0
        assert capsys.readouterr().out == "fx/me\nfx/old -> fx/me\n"

    def test_an_invalid_alias_fails(self, registered: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["alias", "Old", "--identity", str(registered)]) == 1
        assert "not a valid address" in capsys.readouterr().err


class TestAddresses:
    def test_match_keeps_only_the_matching_addresses(self, registered: Path, po: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["register", "other/one", "--post-office", str(po)]) == 0
        capsys.readouterr()

        assert main(["addresses", "--post-office", str(po), "--match", "fx/*"]) == 0
        assert capsys.readouterr().out == "fx/me\n"

    def test_it_works_without_an_identity(self, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["addresses", "--post-office", str(po)]) == 0
        assert capsys.readouterr().out == ""


class TestOptions:
    def test_an_option_before_the_command_is_kept(self, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["--post-office", str(po), "addresses"]) == 0

    def test_an_empty_path_is_a_usage_error(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exit:
            main(["addresses", "--post-office", ""])

        assert exit.value.code == 2
        assert "an empty path" in capsys.readouterr().err

    def test_skill_prints_the_skill(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exit:
            main(["--skill"])

        assert exit.value.code == 0
        assert capsys.readouterr().out == shipped("skill", "SKILL.md")

    def test_version_prints_the_version(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit):
            main(["--version"])

        assert capsys.readouterr().out.startswith("macromail ")
