"""
The command line, end to end: the post office and addresses, then the mail commands, with their output and exit codes.
"""

import io
import json
import os
import signal

from collections.abc import Iterator
from contextlib      import contextmanager
from datetime        import datetime
from pathlib         import Path

import pytest

from fx_macromail            import __main__ as cli
from fx_macromail.__main__   import main
from fx_macromail.config     import user_config_path
from fx_macromail.log        import CURRENT, logs_folder
from fx_macromail.identity   import IDENTITY_NAME
from fx_macromail.mailbox    import Mailbox
from fx_macromail.postoffice import PostOffice, Source
from fx_macromail.skill      import get_skill
from fx_macromail.templates  import shipped
from fx_macromail.watch      import watch_lock

from test_watch import recorder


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


@pytest.fixture
def other(po: Path, tmp_path: Path) -> Path:
    (work := tmp_path / "other").mkdir()
    assert main(["register", "fx/you", "--post-office", str(po), "--identity", str(work / IDENTITY_NAME)]) == 0
    return work / IDENTITY_NAME


def as_(identity: Path, *args: str) -> int:
    return main([*args, "--identity", str(identity)])


def stdin(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(text))


def sent_id(registered: Path, other: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, *args: str) -> str:
    stdin(monkeypatch, "# Hi\n\nText.\n")
    assert as_(registered, "send", "--to", "fx/you", *args) == 0
    return capsys.readouterr().out.strip()


class TestInit:
    def test_it_makes_the_post_office_and_says_so(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["--post-office", str(tmp_path / "po"), "init"]) == 0
        assert f"made the post office {tmp_path / 'po'}" in capsys.readouterr().err
        assert (tmp_path / "po" / "config.toml").read_text(encoding="utf-8") == shipped("config.toml")

    def test_it_makes_the_user_config_too(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        user_config_path().unlink()

        assert main(["init", "--post-office", str(tmp_path / "po")]) == 0
        assert f"made the user config {user_config_path()}" in capsys.readouterr().err
        assert user_config_path().read_text(encoding="utf-8") == shipped("user-config.toml")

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

    def test_an_unreadable_registration_is_warned_of_and_the_rest_listed(self, registered: Path, other: Path, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        (broken := Mailbox(po / "mailboxes", "fx/me").registration_path).write_text("not toml [", encoding="utf-8")
        capsys.readouterr()

        assert main(["addresses", "--post-office", str(po)]) == 1
        out, err = capsys.readouterr()
        assert out == "fx/you\n"
        assert f"warning: {broken} can't be read:" in err


class TestOptions:
    def test_an_option_before_the_command_is_kept(self, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["--post-office", str(po), "addresses"]) == 0

    def test_given_before_and_after_the_command_the_later_wins(self, po: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["--post-office", str(tmp_path / "none"), "whoami", "--post-office", str(po)]) == 1
        assert "no identity file" in capsys.readouterr().err

    @pytest.mark.parametrize("command", [
        ["register", "fx/x"], ["whoami"], ["alias", "fx/x"], ["addresses"], ["send", "--to", "fx/x"], ["reply", "-m", "x-1"],
        ["check"], ["read", "--new"], ["keep", "-m", "x-1"], ["archive", "-m", "x-1"],
    ])
    def test_every_command_but_init_refuses_a_folder_that_is_not_a_post_office_whatever_the_log_level(self, command: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main([*command, "--log-level", "debug", "--post-office", str(tmp_path / "typo")]) == 1
        assert "is not a post office: run `macromail init`" in capsys.readouterr().err
        assert not (tmp_path / "typo").exists()

    def test_an_empty_path_is_a_usage_error(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exit:
            main(["addresses", "--post-office", ""])

        assert exit.value.code == 2
        assert "an empty path" in capsys.readouterr().err

    def test_skill_prints_the_skill(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exit:
            main(["--skill"])

        assert exit.value.code == 0
        assert capsys.readouterr().out == get_skill() + "\n"

    def test_version_prints_the_version(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit):
            main(["--version"])

        assert capsys.readouterr().out.startswith("macromail ")



class TestSend:
    def test_it_prints_the_id_and_notes_the_copies(self, registered: Path, other: Path, po: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        (third := tmp_path / "third").mkdir()
        assert main(["register", "fx/them", "--post-office", str(po), "--identity", str(third / IDENTITY_NAME)]) == 0
        capsys.readouterr()
        stdin(monkeypatch, "hi")

        assert as_(registered, "send", "-t", "fx/you", "--cc", "fx/them", "-p", "urgent", "--no-reply-needed", "--header", "reason=a test") == 0
        out, err = capsys.readouterr()
        assert "note: copied to fx/them" in err
        text = (Mailbox(po / "mailboxes", "fx/you").inbox / f"{out.strip()}.md").read_text(encoding="utf-8")
        assert "priority:        urgent" in text
        assert "reason:          a test" in text

    def test_it_reads_an_input_file(self, registered: Path, other: Path, po: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        (message := tmp_path / "message.md").write_text("from a file", encoding="utf-8")

        assert as_(registered, "send", "--to", "fx/you", "--input", str(message)) == 0
        assert as_(other, "read", "-m", capsys.readouterr().out.strip()) == 0
        assert capsys.readouterr().out.endswith("\nfrom a file\n")

    def test_an_alias_is_noted(self, registered: Path, other: Path, po: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        assert as_(other, "alias", "fx/old") == 0
        stdin(monkeypatch, "hi")

        assert as_(registered, "send", "--to", "fx/old") == 0
        assert "fx/old is an alias of fx/you" in capsys.readouterr().err

    def test_a_copy_not_made_is_an_error_naming_it(self, registered: Path, other: Path, po: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        (third := tmp_path / "third").mkdir()
        assert main(["register", "fx/them", "--post-office", str(po), "--identity", str(third / IDENTITY_NAME)]) == 0
        (inbox := Mailbox(po / "mailboxes", "fx/them").inbox).rmdir()
        inbox.write_text("", encoding="utf-8")
        stdin(monkeypatch, "hi")

        assert as_(registered, "send", "--to", "fx/you", "--cc", "fx/them") == 1
        err = capsys.readouterr().err
        assert "was delivered to fx/you, but not made:" in err
        assert "  the copy to fx/them:" in err

    def test_a_refusal_is_an_error(self, registered: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        stdin(monkeypatch, "hi")

        assert as_(registered, "send", "--to", "fx/nobody") == 1
        assert "ERROR: macromail: fx/nobody is not a registered address" in capsys.readouterr().err

    def test_an_input_file_that_is_not_utf8_is_an_error(self, registered: Path, other: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        (message := tmp_path / "message.md").write_bytes(b"\xff\xfe")

        assert as_(registered, "send", "--to", "fx/you", "-i", str(message)) == 1
        assert "ERROR: macromail:" in capsys.readouterr().err

    def test_without_an_identity_it_says_to_register(self, po: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        stdin(monkeypatch, "hi")

        assert main(["send", "--to", "fx/you", "--post-office", str(po)]) == 1
        assert "macromail register NAME" in capsys.readouterr().err


class TestReply:
    def test_it_replies_to_the_sender(self, registered: Path, other: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        first = sent_id(registered, other, capsys, monkeypatch)
        stdin(monkeypatch, "thanks")

        assert as_(other, "reply", "-m", first) == 0
        assert as_(registered, "read", "-m", capsys.readouterr().out.strip()) == 0
        assert f"in-reply-to:   {first}" in capsys.readouterr().out

    def test_an_old_input_file_needs_force(self, registered: Path, other: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        (old := tmp_path / "reply.md").write_text("old", encoding="utf-8")
        os.utime(old, (0, 0))
        first = sent_id(registered, other, capsys, monkeypatch)

        assert as_(other, "reply", "-m", first, "-i", str(old)) == 1
        assert "--force sends it anyway" in capsys.readouterr().err
        assert as_(other, "reply", "-m", first, "-i", str(old), "--force", "--to", "fx/me") == 0

    def test_stdin_as_a_dash_skips_the_age_check(self, registered: Path, other: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        first = sent_id(registered, other, capsys, monkeypatch)
        stdin(monkeypatch, "thanks")

        assert as_(other, "reply", "-m", first, "-i", "-") == 0


class TestCheck:
    def test_an_empty_inbox_says_so(self, registered: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert as_(registered, "check") == 0
        assert capsys.readouterr().out == "no mail for fx/me\n"

    def test_it_lists_the_ids_with_no_reply_needed_last_and_notes_priority(self, registered: Path, other: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        quiet = sent_id(registered, other, capsys, monkeypatch, "--no-reply-needed")
        loud  = sent_id(registered, other, capsys, monkeypatch, "-p", "critical")

        assert as_(other, "check") == 0
        out, err = capsys.readouterr()
        assert out == f"{loud}\nno reply needed:\n  {quiet}\n"
        assert f"note: {loud} is critical" in err

    def test_output_goes_to_a_file(self, registered: Path, tmp_path: Path) -> None:
        assert as_(registered, "check", "-o", str(tmp_path / "out.txt")) == 0
        assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "no mail for fx/me\n"


class TestRead:
    def test_new_prints_each_message_under_a_divider_with_its_marks(self, registered: Path, other: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        first  = sent_id(registered, other, capsys, monkeypatch, "-p", "urgent")
        second = sent_id(registered, other, capsys, monkeypatch)

        assert as_(other, "read", "--new") == 0
        out = capsys.readouterr().out
        assert out.startswith("===== ")
        assert f"===== {first} [urgent] =====\n---\n" in out
        assert f"===== {second} =====\n---\n" in out
        assert out.count("Text.\n") == 2

    def test_new_with_nothing_says_so(self, registered: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert as_(registered, "read", "--new") == 0
        assert capsys.readouterr().out == "no new mail\n"

    def test_several_messages_are_divided(self, registered: Path, other: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        first  = sent_id(registered, other, capsys, monkeypatch)
        second = sent_id(registered, other, capsys, monkeypatch)
        (Mailbox(tmp_path / "po" / "mailboxes", "fx/you").archive / "x-1.md").write_text("no newline", encoding="utf-8")

        assert as_(other, "read", "-m", first, second, "x-1", "-o", str(tmp_path / "out.txt")) == 0
        text = (tmp_path / "out.txt").read_text(encoding="utf-8")
        assert text.count("===== ") == 3
        assert text.endswith("===== x-1 =====\nno newline\n")

    def test_a_missing_message_is_an_error(self, registered: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert as_(registered, "read", "-m", "x-1") == 1
        assert "no message x-1" in capsys.readouterr().err


class TestKeepAndArchive:
    def test_keep_marks_the_message_kept(self, registered: Path, other: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        first = sent_id(registered, other, capsys, monkeypatch)

        assert as_(other, "keep", "-m", first) == 0
        assert as_(other, "read", "--new") == 0
        assert f"===== {first} [kept] =====" in capsys.readouterr().out

    def test_archive_moves_it_and_notes_a_clash(self, registered: Path, other: Path, po: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        first  = sent_id(registered, other, capsys, monkeypatch)
        second = sent_id(registered, other, capsys, monkeypatch)
        (Mailbox(po / "mailboxes", "fx/you").archive / f"{second}.md").write_text("other", encoding="utf-8")

        assert as_(other, "archive", "-m", first, second) == 0
        assert f"note: {second} was already in the archive" in capsys.readouterr().err
        assert as_(other, "check") == 0
        assert capsys.readouterr().out == "no mail for fx/you\n"


class TestPresence:
    def test_set_then_show_yours(self, registered: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert as_(registered, "presence", "set", "fx/me", "idle", "--until", "10m") == 0
        assert capsys.readouterr().out.startswith("fx/me: idle since ")
        assert as_(registered, "presence", "show") == 0
        assert capsys.readouterr().out.startswith("fx/me: idle since ")

    def test_an_alias_sets_its_address(self, registered: Path, other: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert as_(other, "alias", "fx/old") == 0
        assert as_(registered, "presence", "set", "fx/old", "offline", "-u", "1h") == 0
        assert capsys.readouterr().out.splitlines()[-1].startswith("fx/you: offline since ")

    def test_show_with_no_presence_says_so(self, registered: Path, other: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert as_(registered, "presence", "show", "fx/you") == 0
        assert capsys.readouterr().out.endswith("fx/you: presence not known\n")

    def test_show_needs_no_identity_given_an_address(self, registered: Path, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["presence", "show", "fx/me", "--post-office", str(po)]) == 0

    def test_show_without_an_address_or_an_identity_says_to_register(self, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["presence", "show", "--post-office", str(po)]) == 1
        assert "macromail register NAME" in capsys.readouterr().err

    @pytest.mark.parametrize(("args", "message"), [
        (["fx/nobody", "idle", "--until", "10m"],                       "not a registered address"),
        (["fx/me",     "idle", "--until", "soon"],                      "neither a date-time with offset nor a duration"),
        (["fx/me",     "idle", "--until", "2000-01-01T00:00:00+00:00"], "is not in the future"),
    ])
    def test_a_bad_set_is_an_error(self, registered: Path, args: list[str], message: str, capsys: pytest.CaptureFixture[str]) -> None:
        assert as_(registered, "presence", "set", *args) == 1
        assert message in capsys.readouterr().err

    def test_addresses_shows_each_owners_presence(self, registered: Path, other: Path, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert as_(other, "alias", "fx/old") == 0
        assert as_(registered, "presence", "set", "fx/me", "working", "-u", "5m") == 0
        capsys.readouterr()

        assert main(["addresses", "--post-office", str(po)]) == 0
        lines = capsys.readouterr().out.splitlines()
        assert lines[0].startswith("fx/me (working since ")
        assert lines[1:] == ["fx/old -> fx/you", "fx/you"]

    def test_send_notes_a_recipient_offline(self, registered: Path, other: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        assert as_(other, "presence", "set", "fx/you", "offline", "-u", "1h") == 0
        stdin(monkeypatch, "hi")

        assert as_(registered, "send", "--to", "fx/you") == 0
        assert "note: fx/you is offline (since " in capsys.readouterr().err


class TestDeadlineAndLog:
    @pytest.fixture
    def deadlines(self, monkeypatch: pytest.MonkeyPatch) -> list[float]:
        armed: list[float] = []

        @contextmanager
        def spy(seconds: float) -> Iterator[None]:
            armed.append(seconds)
            yield

        monkeypatch.setattr(cli, "deadline", spy)
        return armed

    def test_a_command_runs_under_the_post_offices_deadline(self, registered: Path, po: Path, deadlines: list[float]) -> None:
        config = po / "config.toml"
        config.write_text(config.read_text(encoding="utf-8").replace(f"deadline = {cli._shipped_settings().deadline:g}", "deadline = 7"), encoding="utf-8")

        assert as_(registered, "check") == 0
        assert deadlines == [7]

    @pytest.mark.parametrize("command", [["doctor"], ["--check-data"]])
    def test_doctor_and_check_data_run_under_the_shipped_deadline(self, po: Path, deadlines: list[float], command: list[str]) -> None:
        main([*command, "--post-office", str(po)])
        assert deadlines == [cli._shipped_settings().deadline]

    def test_watch_has_no_deadline(self, po: Path, deadlines: list[float]) -> None:
        with watch_lock(PostOffice(po, Source.OPTION)):
            assert main(["watch", "--run", "true", "--post-office", str(po)]) == 1

        assert deadlines == []

    def test_a_log_line_names_the_callers_address(self, registered: Path, other: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        sent_id(registered, other, capsys, monkeypatch)

        last = (logs_folder() / CURRENT).read_text(encoding="utf-8").splitlines()[-1]
        assert " agent fx/me " in last

    def test_a_one_shot_command_keeps_its_log_off_stderr(self, registered: Path, other: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        capsys.readouterr()
        stdin(monkeypatch, "# Hi\n\nText.\n")

        assert as_(registered, "send", "--to", "fx/you") == 0
        assert " mail: sent " in (logs_folder() / CURRENT).read_text(encoding="utf-8")
        assert capsys.readouterr().err == ""

    @pytest.mark.parametrize(("command", "echo"), [(["watch", "--run", "true"], True), (["check"], False)])
    def test_only_watch_echoes_its_log(self, registered: Path, po: Path, monkeypatch: pytest.MonkeyPatch, command: list[str], echo: bool) -> None:
        echoes: list[bool] = []
        monkeypatch.setattr(cli, "init_log", lambda *_, echo, **__: echoes.append(echo))

        with watch_lock(PostOffice(po, Source.OPTION)):
            as_(registered, *command)

        assert echoes == [echo]

    def test_a_command_without_a_user_config_is_refused_naming_init(self, registered: Path, capsys: pytest.CaptureFixture[str]) -> None:
        user_config_path().unlink()

        assert as_(registered, "check") == 1
        assert f"no user config {user_config_path()}: run `macromail init` to make it" in capsys.readouterr().err

    def test_the_users_log_settings_reach_the_log(self, registered: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        path = user_config_path()
        path.write_text(path.read_text(encoding="utf-8").replace("log-keep-days = 30", "log-keep-days = 9") + "log-keep-since = 2027-01-02T09:30:00+11:00\n", encoding="utf-8")
        calls: list[tuple[int, datetime | None]] = []
        monkeypatch.setattr(cli, "init_log", lambda _, keep_days, *, keep_since, **__: calls.append((keep_days, keep_since)))

        as_(registered, "check")

        assert calls == [(9, datetime.fromisoformat("2027-01-02T09:30:00+11:00"))]


class TestWatch:
    def test_it_runs_the_command_for_waiting_mail_and_stops_on_sigterm(self, registered: Path, other: Path, po: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        id     = sent_id(registered, other, capsys, monkeypatch)
        record = tmp_path / "record.txt"
        before = signal.getsignal(signal.SIGTERM)

        assert main(["watch", "--run", recorder(record, "import os, signal; os.kill(os.getppid(), signal.SIGTERM)"), "--post-office", str(po)]) == 0
        assert record.read_text(encoding="utf-8").split()[:3] == ["fx/you", id, "normal"]
        assert signal.getsignal(signal.SIGTERM) is before

    def test_a_second_watch_is_refused(self, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        with watch_lock(PostOffice(po, Source.OPTION)):
            assert main(["watch", "--run", "true", "--post-office", str(po)]) == 1

        assert "another watch is running" in capsys.readouterr().err


class TestTraffic:
    def test_the_text_shows_the_pair_and_the_waiting_thread(self, registered: Path, other: Path, po: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        id = sent_id(registered, other, capsys, monkeypatch)

        assert main(["traffic", "--post-office", str(po), "--since", "1h", "--match", "fx/*"]) == 0
        out = capsys.readouterr().out
        assert out.startswith("Messages, since ")
        assert "fx/me waiting on fx/you: 0m, since " in out
        assert f""""Hi" ({id}, 1 in the thread, in fx/you's inbox)""" in out

    def test_json_and_dot_and_an_output_file(self, registered: Path, other: Path, po: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        sent_id(registered, other, capsys, monkeypatch)

        assert main(["traffic", "--post-office", str(po), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["addresses"] == ["fx/me", "fx/you"]

        assert main(["traffic", "--post-office", str(po), "--dot", "--all", "--output", str(out := tmp_path / "graph.dot")]) == 0
        assert out.read_text(encoding="utf-8").startswith("digraph")

    def test_svg_is_drawn_by_dot_or_falls_back_to_the_graph(self, po: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("fx_macromail.__main__.to_svg", lambda dot: "<svg/>")
        assert main(["traffic", "--post-office", str(po), "--svg"]) == 0
        assert capsys.readouterr().out == "<svg/>"

        monkeypatch.setattr("fx_macromail.__main__.to_svg", lambda dot: None)
        assert main(["traffic", "--post-office", str(po), "--svg"]) == 0
        out, err = capsys.readouterr()
        assert out.startswith("digraph")
        assert "note: Graphviz's dot isn't installed" in err

    def test_a_bad_since_fails(self, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["traffic", "--post-office", str(po), "--since", "soon"]) == 1
        assert "ERROR: macromail:" in capsys.readouterr().err


class TestDoctor:
    def test_a_sound_post_office_passes_with_the_identity_and_its_post_office(self, registered: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert as_(registered, "doctor") == 0
        assert capsys.readouterr().out.splitlines()[-1] == f"ok:      the identity file {registered}: fx/me"

    def test_the_identity_is_found_walking_up(self, registered: Path, po: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(registered.parent)
        assert main(["doctor"]) == 0
        assert f"the identity file {registered}: fx/me" in capsys.readouterr().out

    def test_bad_settings_and_a_bad_identity_are_reported_not_fatal(self, registered: Path, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        (po / "config.toml").write_text('format = "old"\nversion = 1\n', encoding="utf-8")
        registered.write_text("not toml [", encoding="utf-8")

        assert main(["doctor", "--post-office", str(po), "--identity", str(registered)]) == 1
        errors = [line for line in capsys.readouterr().out.splitlines() if line.startswith("error:")]
        assert [error.split(":")[1].strip() for error in errors] == [str(po / "config.toml"), f"the identity file {registered} can't be used"]


class TestCheckData:
    def test_sound_data_prints_nothing(self, registered: Path, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["--check-data", "--post-office", str(po)]) == 0
        assert capsys.readouterr().out == ""

    def test_each_finding_is_a_json_line_and_exit_1(self, registered: Path, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        registered.write_text('format = "old"\nversion = 1\n', encoding="utf-8")

        assert main(["--check-data", "--post-office", str(po), "--identity", str(registered)]) == 1
        assert json.loads(capsys.readouterr().out)["path"] == str(registered)

    def test_what_cant_be_read_fails_the_check(self, registered: Path, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        (config := po / "config.toml").chmod(0o000)

        try:
            assert main(["--check-data", "--post-office", str(po)]) == 2

        finally:
            config.chmod(0o600)

        assert f"ERROR: macromail: can't read {config}, so can't check it" in capsys.readouterr().err

    def test_it_takes_no_command_and_a_command_is_needed_without_it(self, po: Path) -> None:
        for argv in (["--check-data", "doctor"], []):
            with pytest.raises(SystemExit) as exit:
                main(argv)

            assert exit.value.code == 2


class TestStaleData:
    def test_a_mail_command_wont_start_on_an_inbox_message_it_cant_read(self, registered: Path, po: Path, capsys: pytest.CaptureFixture[str]) -> None:
        (bad := Mailbox(po / "mailboxes", "fx/me").inbox / "old.md").write_text("no envelope\n", encoding="utf-8")

        assert as_(registered, "check") == 1
        err = capsys.readouterr().err
        assert json.loads(err.splitlines()[0])["path"] == str(bad)
        assert "ERROR: macromail: will not start: the files above are not in the format this version of macromail reads" in err
