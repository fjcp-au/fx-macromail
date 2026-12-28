import io
import json
import os
import re
import sys
import time

from datetime import datetime
from pathlib  import Path

import pytest

from conftest import MACROSPACE_HEADER, Space, Spaces, envelope_text, make_macrospace, write_config

from fx_macromail          import routing
from fx_macromail.__main__ import EXIT_USAGE, main, skill_text
from fx_macromail.config   import LocalConfig, MicroboxConfig
from fx_macromail.mail     import MAX_THREAD_LENGTH, Mail
from fx_macromail.microbox import OUTBOX_WAIT_SECONDS, Microbox
from fx_macromail.routing  import ConvoError
from fx_macromail.runner   import EXIT_FAILURE
from fx_macromail.settings import user_config_dir


ID = "20261031094458-mica-macs.md"


def lines(out: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in out.splitlines()]


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_version(flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main([flag])

    assert caught.value.code == 0
    assert capsys.readouterr().out.startswith("fx-macromail ")


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_lists_the_commands(flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main([flag])

    assert caught.value.code == 0
    assert "{init,run,doctor,heal,send,reply,check,read,archive,keep,addresses,traffic,recipient}" in capsys.readouterr().out


def test_init_sets_up_a_microspaces_mail(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("mica")

    assert main(["init", "-b", space.path]) == 0
    assert capsys.readouterr().out == f"set up {space.microbox.directory} with the address mica, in {space.microbox.config_path}\n"
    assert MicroboxConfig.from_path(space.microbox.config_path) == MicroboxConfig("mica")
    assert not user_config_dir().exists()


def test_no_command_prints_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == EXIT_USAGE
    assert "usage: fx-macromail" in capsys.readouterr().err


@pytest.mark.parametrize("interval", ["0", "-1", "soon", "nan"])
def test_the_interval_must_be_positive(interval: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["run", "--once", "--interval", interval])

    assert caught.value.code == EXIT_USAGE
    assert "--interval" in capsys.readouterr().err


def test_init_a_given_path(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("space")
    assert main(["init", "--address", "mica", "--microbox", space.path]) == 0

    assert capsys.readouterr().out == f"set up {space.microbox.directory} with the address mica, in {space.microbox.config_path}\n"
    assert space.microbox.config_path.is_file()


def test_init_refuses_a_directory_that_is_not_a_microspace(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["init", "--address", "mica", "--microbox", str(tmp_path)]) == EXIT_FAILURE
    assert capsys.readouterr().err == f"ERROR: fx-macromail: {tmp_path} is not a microspace: it has no .microspace/\n"


def test_init_alone_sets_up_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    assert main(["init"]) == 0
    assert capsys.readouterr().out == (
        "nothing to set up: fx-macromail's settings come from the macrospace config, with defaults built in\n"
        "hint: run `fx-macromail init --microbox DIR` to set up the mail of the microspace in DIR\n"
    )
    assert list(tmp_path.iterdir()) == []


def test_init_b_dot_sets_up_the_current_directory(spaces: Spaces, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(spaces.new("space").root)
    assert main(["init", "-b", ".", "--address", "mica"]) == 0
    assert Microbox(Path(".")).config_path.is_file()


def test_an_address_needs_a_microbox(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as caught:
        main(["init", "-a", "mica"])

    assert caught.value.code == EXIT_USAGE
    assert "--address/-a needs --microbox/-b DIR" in capsys.readouterr().err
    assert not Microbox(tmp_path).directory.exists()


def test_init_sets_up_a_microspace_whose_config_has_no_mail_section_yet(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("new")
    write_config(space, "")

    assert main(["init", "-b", space.path, "--address", "new"]) == 0
    assert MicroboxConfig.from_path(space.microbox.config_path).address == "new"
    assert "set up " in capsys.readouterr().out


def test_init_still_refuses_a_microspace_whose_mail_is_not_in_the_current_format(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("new")
    write_config(space, "")
    space.microbox.inbox.mkdir(parents=True)
    (space.microbox.inbox / "1-macs-new.md").write_text("no header\n", encoding="utf-8")

    assert main(["init", "-b", space.path, "--address", "new"]) == EXIT_FAILURE
    assert "will not start" in capsys.readouterr().err


def test_the_address_defaults_to_the_directory_name(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("arch")

    assert main(["init", "-b", space.path]) == 0
    assert MicroboxConfig.from_path(space.microbox.config_path).address == "arch"
    assert "with the address arch, in " in capsys.readouterr().out


def test_the_default_address_uses_the_current_directory_name(spaces: Spaces, monkeypatch: pytest.MonkeyPatch) -> None:
    space = spaces.new("mics")
    monkeypatch.chdir(space.root)

    assert main(["init", "-b", "."]) == 0
    assert MicroboxConfig.from_path(space.microbox.config_path).address == "mics"


def test_the_default_address_is_the_slugified_directory_name(spaces: Spaces) -> None:
    space = spaces.new("FX Agents (Arch)")

    assert main(["init", "-b", space.path]) == 0
    assert MicroboxConfig.from_path(space.microbox.config_path).address == "fxagentsarch"


def test_a_directory_name_without_letters_or_digits_needs_an_address(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("---")

    assert main(["init", "-b", space.path]) == EXIT_FAILURE
    assert "invalid address ''" in (err := capsys.readouterr().err)
    assert "give one with --address" in err
    assert not space.microbox.directory.exists()


def test_init_takes_no_positional_path(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["init", "--address", "mica", str(tmp_path)])

    assert caught.value.code == EXIT_USAGE
    assert "unrecognized arguments" in capsys.readouterr().err
    assert not Microbox(tmp_path).directory.exists()


def test_init_refuses_mail_already_set_up(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("space", "mica")

    assert main(["init", "--address", "macs", "-b", space.path]) == EXIT_FAILURE
    assert "already has a [mail] section" in capsys.readouterr().err


def test_init_refuses_a_microspace_config_of_another_version(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("space")
    space.microbox.config_path.write_text("[toolbox]\n", encoding="utf-8")

    assert main(["init", "--address", "macs", "-b", space.path]) == EXIT_FAILURE
    assert "not a version 2 fx-microspace-config file" in capsys.readouterr().err
    assert not space.microbox.directory.exists()


def test_init_refuses_an_address_already_used_in_the_macrospace(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    make_macrospace(spaces.directory)
    mica  = spaces.new("group/mica", "mica")
    space = spaces.new("space")

    assert main(["init", "--address", "mica", "-b", space.path]) == EXIT_FAILURE
    err = capsys.readouterr().err
    assert f"the address mica is already used in the macrospace {spaces.directory} by {mica.path}" in err
    assert "give another with --address" in err
    assert not space.microbox.directory.exists()


def test_init_refuses_a_default_address_already_used(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    make_macrospace(spaces.directory)
    spaces.new("one/notes", "notes")
    space = spaces.new("two/notes")

    assert main(["init", "-b", space.path]) == EXIT_FAILURE
    assert "the address notes (the default, from the directory's name) is already used" in capsys.readouterr().err
    assert not space.microbox.directory.exists()


def test_init_names_every_microbox_with_a_duplicated_address(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    make_macrospace(spaces.directory)
    one, two = spaces.new("one", "mica"), spaces.new("two", "mica")

    assert main(["init", "--address", "mica", "-b", spaces.new("space").path]) == EXIT_FAILURE
    assert f"by {one.path}, {two.path}:" in capsys.readouterr().err


def test_init_accepts_a_free_address_in_the_macrospace(spaces: Spaces) -> None:
    make_macrospace(spaces.directory)
    spaces.new("mica", "mica")
    space = spaces.new("space")

    assert main(["init", "--address", "macs", "-b", space.path]) == 0
    assert MicroboxConfig.from_path(space.microbox.config_path).address == "macs"


def test_init_outside_a_macrospace_checks_no_address(spaces: Spaces) -> None:
    spaces.new("mica", "mica")
    space = spaces.new("space")

    assert main(["init", "--address", "mica", "-b", space.path]) == 0


def test_an_explicit_address_is_lowercased_not_slugified(spaces: Spaces) -> None:
    space = spaces.new("fx-microharness")

    assert main(["init", "-b", space.path, "-a", "MICA"]) == 0
    assert MicroboxConfig.from_path(space.microbox.config_path).address == "mica"


@pytest.mark.parametrize("address", ["fx-mica", "mi_ca", ""])
def test_an_explicit_address_must_be_letters_and_digits(spaces: Spaces, capsys: pytest.CaptureFixture[str], address: str) -> None:
    space = spaces.new("space")

    with pytest.raises(SystemExit) as caught:
        main(["init", "--address", address, "-b", space.path])

    assert caught.value.code == EXIT_USAGE
    assert "letters and digits only" in capsys.readouterr().err
    assert not space.microbox.directory.exists()


def test_init_reports_os_errors(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("space")
    space.microbox.space.chmod(0o500)

    try:
        assert main(["init", "--address", "mica", "--microbox", space.path]) == EXIT_FAILURE

    finally:
        space.microbox.space.chmod(0o700)

    assert "Permission denied" in capsys.readouterr().err


def test_run_once(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica, macs = spaces.new("mica", "mica"), spaces.new("macs", "macs")
    mica.post(ID, envelope_text("mica", "macs"))

    assert main(["run", "--root", str(spaces.directory), "-n", "0.01", "--once"]) == 0

    assert [line["type"] for line in lines(capsys.readouterr().out)] == ["hello", "microboxes", "delivered", "microboxes", "bye"]
    assert macs.names(macs.microbox.inbox) == [ID]


def test_run_requires_a_root(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["run", "--once"])

    assert caught.value.code == EXIT_USAGE
    assert "the following arguments are required: --root/-r" in capsys.readouterr().err


def test_run_refuses_a_dir_that_is_not_a_directory(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "-r", str(tmp_path / "nowhere"), "--once"]) == EXIT_FAILURE
    assert f"{tmp_path / 'nowhere'} is not a directory" in capsys.readouterr().err


def user_settings(text: str) -> Path:
    path = user_config_dir() / "macrospace.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


REFUSAL = ("ERROR: fx-macromail: will not start: the files above are not in the format this version of fx-macromail reads; "
           "fx-agents-install archives them when it installs a version, and fx-microscope's safe mode helps put the rest right")


def test_run_refuses_bad_settings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    settings = user_settings(f"{MACROSPACE_HEADER}exclude = 7\n")

    assert main(["run", "-r", str(tmp_path), "--once"]) == EXIT_FAILURE
    assert capsys.readouterr() == ("", f'{json.dumps({"path": str(settings), "reason": "exclude must be a list of strings"})}\n{REFUSAL}\n')


def test_run_stops_on_settings_it_cannot_read(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    settings = make_macrospace(tmp_path)
    settings.chmod(0)

    try:
        assert main(["run", "-r", str(tmp_path), "--once"]) == EXIT_FAILURE

    finally:
        settings.chmod(0o600)

    assert str(settings) in capsys.readouterr().err


def test_addresses_warns_of_a_microspace_whose_conversations_cannot_be_listed(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    def unavailable(root: Path) -> str:
        raise ConvoError("fx-microharness is not installed")

    monkeypatch.setattr(routing, "ask_mica", unavailable)

    assert main(["addresses", "-b", mica.path]) == 0

    captured = capsys.readouterr()

    assert captured.out == f"mica  {mica.root}\n"
    assert f"the conversations of {mica.root} are not listed: fx-microharness is not installed" in captured.err


def test_run_refuses_settings_of_another_version(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    settings = make_macrospace(tmp_path)
    settings.write_text('format = "fx-macrospace"\nversion = 1\nexclude = []\n', encoding="utf-8")

    assert main(["run", "-r", str(tmp_path), "--once"]) == EXIT_FAILURE
    err = capsys.readouterr().err
    assert json.loads(err.splitlines()[0])["path"] == str(settings)
    assert "not a version 2 fx-macrospace-config file" in err.splitlines()[0]
    assert err.splitlines()[-1] == REFUSAL


def test_run_serves_stdin_with_a_relative_root(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    monkeypatch.chdir(spaces.directory)
    read_fd, write_fd = os.pipe()
    os.write(write_fd, b'{"type":"collect-deliver"}\n')
    os.close(write_fd)

    with open(read_fd, encoding="utf-8") as stdin:
        monkeypatch.setattr(sys, "stdin", stdin)
        assert main(["run", "-r", ".", "--interval", "60"]) == 0

    messages = lines(capsys.readouterr().out)
    assert [line["type"] for line in messages] == ["hello", "microboxes", "bye"]
    assert messages[1]["microboxes"] == [{"path": mica.path, "address": "mica", "state": "ok", "waiting": 0, "held": 0, "inbox": 0, "inbox_messages": []}]


SHIPPED_SETTINGS = "ok:      settings: exclude .*, __*, node_modules, target (from the shipped defaults)\n"


def test_doctor_alone_checks_only_the_settings(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(spaces.new("plain").root)

    assert main(["doctor"]) == 0
    assert capsys.readouterr().out == (
        SHIPPED_SETTINGS +
        "hint:    run `fx-macromail doctor --microbox DIR` to check the mail of the microspace in DIR too, or `--root DIR` for every one in or under it\n"
    )


def test_doctor_alone_checks_the_settings_of_the_macrospace_it_is_in(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    config = make_macrospace(spaces.directory, '["x"]')
    monkeypatch.chdir(spaces.new("deep/plain").root)

    assert main(["doctor"]) == 0
    assert capsys.readouterr().out.startswith(f"ok:      settings: exclude x (from {config})\n")


def test_doctor_b_dot_checks_the_current_directory(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    space = spaces.new("mica", "mica")
    monkeypatch.chdir(space.root)

    assert main(["doctor", "-b", "."]) == 0
    assert capsys.readouterr().out == (
        SHIPPED_SETTINGS +
        f"ok:      {space.microbox.config_path}: address mica\n"
        f"ok:      {space.microbox.directory}: no mover has run here yet\n"
    )


def test_doctor_refuses_bad_settings(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space    = spaces.new("mica", "mica")
    settings = user_settings("exclude = []\n")

    assert main(["doctor", "-b", space.path]) == EXIT_FAILURE
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err.splitlines()[0])["path"] == str(settings)


def test_doctor_fails_on_a_directory_without_mail(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("plain")

    assert main(["doctor", "--microbox", space.path]) == EXIT_FAILURE
    assert f"error:   {space.root} has no .microspace/mail/" in capsys.readouterr().out


def test_doctor_passes_with_warnings(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("mica", "mica")
    space.microbox.outbox.rmdir()

    assert main(["doctor", "-b", space.path]) == 0
    assert "warning: " in capsys.readouterr().out


def test_doctor_checks_a_tree(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    spaces.new("one", "twin")
    spaces.new("two", "twin")

    assert main(["doctor", "-r", str(spaces.directory)]) == EXIT_FAILURE
    assert "is also claimed by" in capsys.readouterr().out


def test_doctor_takes_b_or_r_not_both(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["doctor", "-b", str(tmp_path), "-r", str(tmp_path)])

    assert caught.value.code == EXIT_USAGE
    assert "not allowed with argument" in capsys.readouterr().err


@pytest.mark.parametrize("args", [[], ["-b", "."], ["--microbox", "/nowhere"], ["-r", "."], ["--root", "/nowhere"]])
def test_heal_does_nothing_yet(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["heal", *args]) == 0
    assert capsys.readouterr().out == "nothing to heal yet: run `fx-macromail doctor` to see what is wrong\n"


def test_heal_takes_b_or_r_not_both(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["heal", "-b", ".", "-r", "."])

    assert caught.value.code == EXIT_USAGE


def send(space_dir: Path, *args: str) -> list[str]:
    return ["send", "-b", str(space_dir), *args]


def test_send_reads_stdin_by_default(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setattr(sys, "stdin", io.StringIO("Hello from stdin.\n"))

    assert main(send(mica.root, "-a", "MACS")) == 0
    id = capsys.readouterr().out.strip()

    assert id.endswith("-mica-macs.md")
    assert mica.names(mica.microbox.outbox) == [id]
    assert (mica.microbox.outbox / id).read_text(encoding="utf-8").endswith("\n---\n\nHello from stdin.\n")


def test_send_refuses_an_address_no_microspace_has_so_it_cannot_sit_in_the_outbox(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("scki", "scki")
    monkeypatch.setattr(sys, "stdin", io.StringIO("Hello.\n"))

    assert main(send(mica.root, "-a", "scok")) == EXIT_FAILURE
    assert f"no microspace under {spaces.directory} has the address 'scok', so the mover could not deliver the message" in capsys.readouterr().err
    assert mica.names(mica.microbox.outbox) == []


def test_send_to_an_address_a_microspace_has_is_posted(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("scki", "scki")
    monkeypatch.setattr(sys, "stdin", io.StringIO("Hello.\n"))

    assert main(send(mica.root, "-a", "scki")) == 0
    assert mica.names(mica.microbox.outbox) == [capsys.readouterr().out.strip()]


def test_a_reply_to_an_address_no_microspace_has_is_refused(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / ID).write_text(envelope_text("macs", "mica"), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Ok\n"))

    assert main(["reply", "-b", mica.path, "-m", ID, "-a", "nobody"]) == EXIT_FAILURE
    assert "has the address 'nobody', so the mover could not deliver the message" in capsys.readouterr().err
    assert mica.names(mica.microbox.outbox) == []


def test_check_says_when_a_message_has_waited_in_the_outbox(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica    = spaces.new("mica", "mica")
    waiting = [mica.post(f"{n}.md", envelope_text("mica", "macs")) for n in ("1", "2")]
    old     = time.time() - OUTBOX_WAIT_SECONDS - 5

    for path in waiting:
        os.utime(path, (old, old))

    assert main(["check", "-b", mica.path]) == 0
    assert "note: 2 of your messages have waited in the outbox for over a minute, so they are not being delivered (1.md, 2.md); `fx-macromail doctor` says why" in capsys.readouterr().err

    waiting[1].unlink()

    assert main(["check", "-b", mica.path]) == 0
    assert "note: 1 of your messages has waited in the outbox for over a minute, so it is not being delivered (1.md);" in capsys.readouterr().err


def test_check_is_quiet_about_a_fresh_outbox_message(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    mica.post("1.md", envelope_text("mica", "macs"))

    assert main(["check", "-b", mica.path]) == 0
    assert "waited" not in capsys.readouterr().err


def test_send_dash_input_reads_stdin(spaces: Spaces, monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setattr(sys, "stdin", io.StringIO("Dashed.\n"))

    assert main(send(mica.root, "-a", "macs", "-i", "-")) == 0
    assert "Dashed." in mica.microbox.outbox.joinpath(*mica.names(mica.microbox.outbox)).read_text(encoding="utf-8")


def test_send_reads_a_file(spaces: Spaces, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mica    = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    content = tmp_path / "draft.md"
    content.write_text("# From a file\n", encoding="utf-8")

    assert main(send(mica.root, "--address", "macs", "--input", str(content))) == 0
    id = capsys.readouterr().out.strip()
    assert (mica.microbox.outbox / id).read_text(encoding="utf-8").endswith("\n# From a file\n")


def test_send_uses_the_current_directory_by_default(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.chdir(mica.root)
    monkeypatch.setattr(sys, "stdin", io.StringIO("Hello.\n"))

    assert main(["send", "-a", "macs"]) == 0
    assert mica.names(mica.microbox.outbox) == [capsys.readouterr().out.strip()]


@pytest.mark.parametrize(("command", "option"), [(["send"], "--address/-a"), (["reply"], "--message/-m")])
def test_send_and_reply_require_their_option(command: list[str], option: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(command)

    assert caught.value.code == EXIT_USAGE
    assert f"the following arguments are required: {option}" in capsys.readouterr().err


def test_reply_goes_to_the_original_sender(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "20261103085001-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Done\n"))

    assert main(["reply", "-b", str(mica.root), "-m", "20261103085001-macs-mica"]) == 0
    id   = capsys.readouterr().out.strip()
    text = (mica.microbox.outbox / id).read_text(encoding="utf-8")

    assert id.endswith("-mica-macs.md")
    assert "in-reply-to:   20261103085001-macs-mica.md\nthread-length: 2\n" in text


def test_reply_reports_a_thread_at_its_cap(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "x-macs-mica.md").write_text("---\nfrom: macs\nto: mica\ncreated: c\nthread-length: 10\n---\n", encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# More\n"))

    assert main(["reply", "-b", str(mica.root), "--message", "x-macs-mica.md"]) == EXIT_FAILURE
    assert "the thread of x-macs-mica.md has reached 10 messages" in capsys.readouterr().err


STALE_ORIGINAL = "---\nfrom: macs\nto: mica\ncreated: {created}\n---\n\n# Please\n"


def stale_setup(spaces: Spaces, tmp_path: Path, created: str, written: str) -> tuple[Space, Path]:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "x-macs-mica.md").write_text(STALE_ORIGINAL.format(created=created), encoding="utf-8")
    body = tmp_path / "reply.md"
    body.write_text("# Done\n", encoding="utf-8")
    moment = datetime.fromisoformat(written).timestamp()
    os.utime(body, (moment, moment))
    return mica, body


def test_reply_refuses_an_input_file_older_than_the_message(spaces: Spaces, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mica, body = stale_setup(spaces, tmp_path, "2026-11-08 11:31:39+00:00", "2026-11-07 09:00:00+00:00")

    assert main(["reply", "-b", str(mica.root), "-m", "x-macs-mica", "-i", str(body)]) == EXIT_FAILURE
    assert "the reply was last written at 2026-11-07 09:00:00+0000, before x-macs-mica.md was created at 2026-11-08 11:31:39+0000, so it may be an old reply" in capsys.readouterr().err
    assert list(mica.microbox.outbox.iterdir()) == []

    assert main(["reply", "-b", str(mica.root), "-m", "x-macs-mica", "-i", str(body), "--force"]) == 0
    assert capsys.readouterr().out.strip().endswith("-mica-macs.md")


@pytest.mark.parametrize(("created", "written"), [
    ("2026-11-08 11:31:39+00:00", "2026-11-08 11:31:39+00:00"),
    ("2026-11-08 11:31:39+00:00", "2026-11-08 11:40:00+00:00"),
    ("2026-11-08 11:31:39",       "2026-11-08 12:00:00+00:00"),
    ("not a date",                "2020-01-01 00:00:00+00:00"),
])
def test_reply_takes_an_input_file_written_after_the_message(spaces: Spaces, tmp_path: Path, capsys: pytest.CaptureFixture[str], created: str, written: str) -> None:
    mica, body = stale_setup(spaces, tmp_path, created, written)

    assert main(["reply", "-b", str(mica.root), "-m", "x-macs-mica", "-i", str(body)]) == 0


def test_reply_from_stdin_is_never_judged_stale(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "x-macs-mica.md").write_text(STALE_ORIGINAL.format(created="2999-01-01 00:00:00+00:00"), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Done\n"))

    assert main(["reply", "-b", str(mica.root), "-m", "x-macs-mica"]) == 0


def test_send_reports_an_unreadable_input(spaces: Spaces, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")

    assert main(send(mica.root, "-a", "macs", "-i", str(tmp_path / "missing.md"))) == EXIT_FAILURE
    assert "No such file or directory" in capsys.readouterr().err


def test_send_reports_an_input_that_is_not_utf8(spaces: Spaces, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mica  = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    input = tmp_path / "binary.md"
    input.write_bytes(b"\xff\xfe")

    assert main(send(mica.root, "-a", "macs", "-i", str(input))) == EXIT_FAILURE
    assert "can't decode" in capsys.readouterr().err


def test_mail_commands_need_a_microbox(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    plain = spaces.new("plain")

    assert main(["check", "-b", plain.path]) == EXIT_FAILURE
    assert capsys.readouterr().err == f"ERROR: fx-macromail: {plain.root} has no .microspace/mail/: run `fx-macromail init --microbox DIR` to set one up\n"


def test_check_lists_the_inbox(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    for name in ["2-macs-mica.md", "1-macs-mica.md"]:
        (mica.microbox.inbox / name).write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert main(["check", "-b", mica.path]) == 0
    assert capsys.readouterr().out == "1-macs-mica.md\n2-macs-mica.md\n"


def test_check_an_empty_inbox_says_so(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    assert main(["check", "-b", mica.path, "-o", "-"]) == 0
    assert capsys.readouterr().out == "No mail for mica: the inbox is empty.\n"


def test_check_all_on_an_empty_inbox_says_so(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    assert main(["check", "-b", mica.path, "--all"]) == 0
    assert capsys.readouterr().out == "No mail for mica: the inbox is empty.\n"


def test_check_an_empty_inbox_says_so_in_the_file(spaces: Spaces, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    output = tmp_path / "ids.txt"

    assert main(["check", "-b", mica.path, "-o", str(output)]) == 0
    assert capsys.readouterr().out == ""
    assert output.read_text(encoding="utf-8") == "No mail for mica: the inbox is empty.\n"


def test_check_says_when_the_conversation_filters_everything_out(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    (mica.root / ".microspace" / "convos" / "one").mkdir(parents=True)
    (mica.root / ".microspace" / "convos" / "other").mkdir(parents=True)
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica").replace("---\n\n", "to-conversation: other\n---\n\n"), encoding="utf-8")
    monkeypatch.setenv("MICA_CONVERSATION", "one")

    assert main(["check", "-b", mica.path]) == 0
    captured = capsys.readouterr()
    assert captured.out == "No mail for mica in this conversation (1 message for other conversations, theirs to handle; --all lists it).\n"
    assert "1 more message" in captured.err


def test_check_writes_a_file(spaces: Spaces, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    output = tmp_path / "ids.txt"
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert main(["check", "-b", mica.path, "--output", str(output)]) == 0
    assert capsys.readouterr().out == ""
    assert output.read_text(encoding="utf-8") == "1-macs-mica.md\n"


def test_check_works_in_a_fresh_clone_without_the_empty_folders(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    for folder in mica.microbox.folders:
        folder.rmdir()

    assert main(["check", "-b", mica.path]) == 0
    assert capsys.readouterr().out == "No mail for mica: the inbox is empty.\n"
    assert all(folder.is_dir() for folder in mica.microbox.folders)


def test_mail_commands_report_folders_they_cannot_create(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    mica.microbox.inbox.rmdir()
    mica.microbox.directory.chmod(0o500)

    try:
        assert main(["check", "-b", mica.path]) == EXIT_FAILURE

    finally:
        mica.microbox.directory.chmod(0o700)

    assert "Permission denied" in capsys.readouterr().err


def test_read_prints_the_message(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    text = envelope_text("macs", "mica")
    (mica.microbox.inbox / "1-macs-mica.md").write_text(text, encoding="utf-8")

    assert main(["read", "-b", mica.path, "-m", "1-macs-mica"]) == 0
    assert capsys.readouterr().out == text


def test_read_writes_a_file(spaces: Spaces, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    output = tmp_path / "message.md"
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert main(["read", "-b", mica.path, "--message", "1-macs-mica.md", "-o", str(output)]) == 0
    assert capsys.readouterr().out == ""
    assert output.read_text(encoding="utf-8") == envelope_text("macs", "mica")


def test_read_reports_an_unknown_message(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    assert main(["read", "-b", mica.path, "-m", "nope"]) == EXIT_FAILURE
    assert capsys.readouterr().err == "ERROR: fx-macromail: there is no nope.md in the inbox or the archive\n"


@pytest.mark.parametrize("command", ["read", "archive"])
def test_read_and_archive_require_a_message(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main([command])

    assert caught.value.code == EXIT_USAGE
    assert "--message/-m" in capsys.readouterr().err


def test_a_message_id_must_be_a_plain_name(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["read", "-m", "../outbox/x.md"])

    assert caught.value.code == EXIT_USAGE
    assert "not a message id: '../outbox/x.md'" in capsys.readouterr().err


def test_archive_moves_a_message(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert main(["archive", "-b", mica.path, "-m", "1-macs-mica"]) == 0
    assert capsys.readouterr().out == "archived 1-macs-mica.md\n"
    assert mica.names(mica.microbox.archive) == ["1-macs-mica.md"]


def test_keep_and_archive_log_to_the_file_and_not_to_stderr(spaces: Spaces, home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    monkeypatch.setenv("FX_AGENTS_MICROAGENT_ID", ONE)

    assert main(["keep", "-b", mica.path, "-m", "1-macs-mica"]) == 0
    assert main(["archive", "-b", mica.path, "-m", "1-macs-mica"]) == 0

    logged = (home / ".local" / "state" / "fx-agents" / "logs" / "fx-macromail" / "current.log").read_text(encoding="utf-8")
    assert f"agent {ONE}" in logged
    assert "kept 1-macs-mica.md\n" in logged
    assert "archived 1-macs-mica.md as 1-macs-mica.md (kept)\n" in logged
    assert "info pid" not in capsys.readouterr().err


def test_archive_reports_a_missing_message(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    assert main(["archive", "-b", mica.path, "-m", "1-macs-mica"]) == EXIT_FAILURE
    assert capsys.readouterr().err == "ERROR: fx-macromail: there is no 1-macs-mica.md in the inbox\n"


ONE = "2026-11-06-130102+1100-one"
TWO = "2026-11-06-140203+1100-two"


def shared_inbox(spaces: Spaces, recipient: bool = True) -> Space:
    """
    A microspace with two live conversations, `two` the recipient unless `recipient` is False, and in the inbox a message for `one`, one for `two`,
    one for no conversation (so the recipient's, if there is one), and one for a conversation that is archived (likewise).
    """

    mica = spaces.new("mica", "mica")

    for id in (ONE, TWO, "z_archive/2026-11-01-090000+1100-old"):
        (mica.root / ".microspace" / "convos" / id).mkdir(parents=True)

    if recipient:
        mica.microbox.set_recipient(TWO.removesuffix("-two"))

    for name, to_conversation in [("mine", ONE), ("theirs", TWO), ("anyones", None), ("stale", "2026-11-01-090000+1100-old")]:
        text = envelope_text("macs", "mica") if to_conversation is None else envelope_text("macs", "mica").replace("---\n\n", f"to-conversation: {to_conversation}\n---\n\n")
        (mica.microbox.inbox / f"{name}.md").write_text(text, encoding="utf-8")

    return mica


def test_archive_refuses_another_agents_message(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    monkeypatch.setenv("MICA_AGENT", ONE)

    assert main(["archive", "-b", mica.path, "-m", "theirs"]) == EXIT_FAILURE
    assert capsys.readouterr() == ("", "ERROR: fx-macromail: theirs.md is for two, not this agent: leave it for it (--force archives it anyway)\n")
    assert mica.names(mica.microbox.archive) == []

    assert main(["archive", "-b", mica.path, "-m", "stale"]) == EXIT_FAILURE
    assert capsys.readouterr().err.startswith("ERROR: fx-macromail: stale.md is for two, not this agent")


def test_archive_force_archives_another_agents_message(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    monkeypatch.setenv("MICA_AGENT", ONE)

    assert main(["archive", "-b", mica.path, "-m", "theirs", "--force"]) == 0
    assert capsys.readouterr() == ("archived theirs.md\n", "")
    assert mica.names(mica.microbox.archive) == ["theirs.md"]


def test_archive_keeps_its_own_messages_archivable(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    monkeypatch.setenv("MICA_AGENT", ONE)
    assert main(["archive", "-b", mica.path, "-m", "mine"]) == 0
    assert capsys.readouterr() == ("archived mine.md\n", "")

    monkeypatch.setenv("MICA_AGENT", TWO)

    for name in ("theirs", "anyones", "stale"):
        assert main(["archive", "-b", mica.path, "-m", name]) == 0
        assert capsys.readouterr() == (f"archived {name}.md\n", "")


def test_archive_keeps_a_message_no_one_owns_archivable(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces, recipient=False)
    monkeypatch.setenv("MICA_AGENT", ONE)

    for name in ("anyones", "stale"):
        assert main(["archive", "-b", mica.path, "-m", name]) == 0
        assert capsys.readouterr() == (f"archived {name}.md\n", "")

    monkeypatch.delenv("MICA_AGENT")
    assert main(["archive", "-b", mica.path, "-m", "theirs"]) == 0
    assert capsys.readouterr().err.startswith("warning: theirs.md is for two, and $FX_AGENTS_MICROAGENT_ID is unset")


def test_send_to_this_microspaces_own_address_is_refused(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    monkeypatch.setattr(sys, "stdin", io.StringIO("Hello.\n"))

    assert main(["send", "-b", mica.path, "-a", "mica"]) == EXIT_FAILURE
    assert "is this microbox's own address" in capsys.readouterr().err


def test_archive_with_no_agent_named_warns_of_the_owner(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)

    assert main(["archive", "-b", mica.path, "-m", "theirs"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "archived theirs.md\n"
    assert captured.err == "warning: theirs.md is for two, and $FX_AGENTS_MICROAGENT_ID is unset, so this cannot tell whether you are two: archive only your own mail\n"


def test_archive_when_the_conversations_cannot_be_listed_warns_and_archives(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)

    def unavailable(root: Path) -> str:
        raise ConvoError("fx-microharness is not installed")

    monkeypatch.setattr(routing, "ask_mica", unavailable)
    monkeypatch.setenv("MICA_AGENT", ONE)

    assert main(["archive", "-b", mica.path, "-m", "theirs"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "archived theirs.md\n"
    assert captured.err == "warning: cannot tell whether theirs.md is for another conversation, so archiving it: fx-microharness is not installed\n"


def test_check_with_no_agent_named_lists_every_message_and_notes_it_on_stderr(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)

    assert main(["check", "-b", mica.path]) == 0
    assert capsys.readouterr() == ("anyones.md\nmine.md\nstale.md\ntheirs.md\n", "note: $FX_AGENTS_MICROAGENT_ID is unset, so this lists every agent's mail: act on and archive only your own\n")


def test_check_with_no_agent_named_and_one_conversation_has_no_note(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.root / ".microspace" / "convos" / ONE).mkdir(parents=True)
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert main(["check", "-b", mica.path]) == 0
    assert capsys.readouterr() == ("1-macs-mica.md\n", "")


def test_check_with_no_agent_named_notes_it_when_the_conversations_cannot_be_listed(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    def unavailable(root: Path) -> str:
        raise ConvoError("fx-microharness is not installed")

    monkeypatch.setattr(routing, "ask_mica", unavailable)

    assert main(["check", "-b", mica.path]) == 0
    assert capsys.readouterr() == ("1-macs-mica.md\n", "note: $FX_AGENTS_MICROAGENT_ID is unset, so this lists every agent's mail: act on and archive only your own\n")


def test_skill_prints_the_shipped_skill(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--skill"])

    assert caught.value.code == 0
    assert capsys.readouterr().out == skill_text()


def test_the_skill_is_a_skill_named_fx_macromail() -> None:
    lines = skill_text().splitlines()
    assert lines[0] == "---"
    assert lines[1] == "name:        fx-macromail"
    assert lines[2].startswith("description: ")


@pytest.mark.parametrize("usage", ["addresses", "--root DIR", "reply --message ID", "send --address CODE", "send --address CODE --input FILE", "check", "read --message ID", "archive --message ID", "--output FILE", "--microbox DIR", "doctor --microbox .", "init --microbox DIR"])
def test_the_skill_covers_the_mail_commands(usage: str) -> None:
    assert usage in skill_text()


def test_addresses_lists_the_microbox_and_its_siblings(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("fx-microharness", "mica")
    macs = spaces.new("fx-macroscope", "macs")
    spaces.new("plain")
    _macrospace(spaces.directory)
    monkeypatch.chdir(mica.root)

    assert main(["addresses"]) == 0
    assert capsys.readouterr() == (f"macs  {macs.root}\nmica  {mica.root}\n", "")


def test_addresses_lists_the_whole_macrospace_from_a_microbox_in_a_group(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    arch = spaces.new("fx-agents-arch", "arch")
    mica = spaces.new("microagent/fx-microharness", "mica")
    macs = spaces.new("scopes/fx-macroscope", "macs")
    deep = spaces.new("tools/more/fx-deep", "deep")
    _macrospace(spaces.directory)

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr() == (f"arch  {arch.root}\ndeep  {deep.root}\nmacs  {macs.root}\nmica  {mica.root}\n", "")


def test_addresses_warns_of_what_it_may_not_look_in(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    shut = spaces.new("shut")
    spaces.new("shut/box", "box")
    _macrospace(spaces.directory)
    shut.root.chmod(0)

    try:
        assert main(["addresses", "-b", mica.path]) == 0

    finally:
        shut.root.chmod(0o700)

    assert capsys.readouterr() == (f"mica  {mica.root}\n", f"warning: not allowed to look in {shut.root}, so any microspaces under it are left out (a sandbox may be denying it)\n")


def test_addresses_takes_the_nearest_macrospace_above(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    spaces.new("outer", "outer")
    mica = spaces.new("inner/group/mica", "mica")
    _macrospace(spaces.directory)
    _macrospace(spaces.directory / "inner")

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr() == (f"mica  {mica.root}\n", "")


def test_addresses_falls_back_to_the_parent_without_a_macrospace(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    spaces.new("outer", "outer")
    mica   = spaces.new("group/mica", "mica")
    skills = spaces.new("group/skills", "skills")
    (spaces.directory / "fx-agents.macrospace").write_text("{}\n", encoding="utf-8")

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr() == (
        f"mica    {mica.root}\nskills  {skills.root}\n",
        f"note: no .macrospace/ in or above {mica.root}, so looking under its parent instead: give --root DIR to look under DIR\n",
    )


def test_addresses_aligns_the_paths_and_finds_nested_microboxes(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    skills = spaces.new("group/skills", "skills")
    _macrospace(spaces.directory)

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr().out == f"mica    {mica.root}\nskills  {skills.root}\n"


def test_addresses_normalises_the_paths_given(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    monkeypatch.chdir(spaces.new("elsewhere").root)
    _macrospace(spaces.directory)

    assert main(["addresses", "--microbox", "../mica"]) == 0
    assert capsys.readouterr().out == f"mica  {mica.root}\n"


def test_addresses_under_a_given_root(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    spaces.new("mica", "mica")
    inner = spaces.new("group/inner", "inner")

    assert main(["addresses", "-r", str(spaces.directory / "group")]) == 0
    assert capsys.readouterr().out == f"inner  {inner.root}\n"


def test_addresses_sets_aside_an_address_claimed_twice(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    one  = spaces.new("one", "twin")
    two  = spaces.new("two", "twin")
    mica = spaces.new("mica", "mica")
    _macrospace(spaces.directory)

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr() == (f"mica  {mica.root}\n", f"warning: the address twin is claimed by {one.root}, {two.root}: the mover delivers to none of them\n")


def test_addresses_skips_a_microbox_with_a_broken_config(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("broken", "broken").microbox.config_path.write_text("address = 7\n", encoding="utf-8")
    _macrospace(spaces.directory)

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr().out == f"mica  {mica.root}\n"


def test_addresses_walks_with_the_shipped_excludes_when_the_macrospace_config_cannot_be_read(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("node_modules/hidden", "hidden")
    config = make_macrospace(spaces.directory)
    config.chmod(0)

    try:
        assert main(["addresses", "-b", mica.path]) == 0

    finally:
        config.chmod(0o600)

    assert capsys.readouterr().out == f"mica  {mica.root}\n"


def test_addresses_refuses_a_macrospace_config_of_another_version(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    make_macrospace(spaces.directory).write_text("exclude = []\n", encoding="utf-8")

    assert main(["addresses", "-b", mica.path]) == EXIT_FAILURE
    assert capsys.readouterr().out == ""


def test_addresses_honours_the_macrospace_excludes(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    hidden = spaces.new("node_modules/hidden", "hidden")
    spaces.new("skipme/other", "other")
    _macrospace(spaces.directory, '["skip*"]')

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr().out == f"hidden  {hidden.root}\nmica    {mica.root}\n"


def test_addresses_outside_a_macrospace_honours_the_users_excludes(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    hidden = spaces.new("node_modules/hidden", "hidden")
    user_settings(f"{MACROSPACE_HEADER}exclude = []\n")

    assert main(["addresses", "-r", str(spaces.directory)]) == 0
    assert capsys.readouterr().out == f"hidden  {hidden.root}\nmica    {mica.root}\n"


def test_addresses_writes_a_file(spaces: Spaces, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    output = tmp_path / "addresses.txt"
    _macrospace(spaces.directory)

    assert main(["addresses", "-b", mica.path, "-o", str(output)]) == 0
    assert capsys.readouterr().out == ""
    assert output.read_text(encoding="utf-8") == f"mica  {mica.root}\n"


def test_addresses_reports_a_file_it_cannot_write(spaces: Spaces, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    assert main(["addresses", "-b", mica.path, "-o", str(tmp_path / "missing" / "addresses.txt")]) == EXIT_FAILURE
    assert "No such file or directory" in capsys.readouterr().err


def test_addresses_needs_a_microbox_or_a_root(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    plain = spaces.new("plain")

    assert main(["addresses", "-b", plain.path]) == EXIT_FAILURE
    assert capsys.readouterr().err == f"ERROR: fx-macromail: {plain.root} has no .microspace/mail/: run `fx-macromail init --microbox DIR` to set one up, or give --root DIR to look under DIR\n"


def test_addresses_refuses_a_root_that_is_not_a_directory(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["addresses", "-r", str(tmp_path / "nowhere")]) == EXIT_FAILURE
    assert capsys.readouterr().err == f"ERROR: fx-macromail: {tmp_path / 'nowhere'} is not a directory\n"


def test_addresses_takes_b_or_r_not_both(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["addresses", "-b", ".", "-r", "."])

    assert caught.value.code == EXIT_USAGE
    assert "not allowed with argument" in capsys.readouterr().err


def test_the_skill_states_the_thread_cap() -> None:
    assert f"A thread stops at {MAX_THREAD_LENGTH} messages" in skill_text()


def test_the_skill_lets_only_the_user_or_their_named_agent_ask_for_a_tag_or_install() -> None:
    assert "tag or install only when the user asks, or when an agent the user's instructions name as speaking for them asks" in skill_text()


def _macrospace(directory: Path, exclude: str = '[".*", "__*", "node_modules", "target"]') -> None:
    make_macrospace(directory, exclude)


def test_send_records_the_harness_conversation(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setenv("MICA_CONVERSATION", " 2026-11-06-130102+1100\n")
    monkeypatch.setattr("sys.stdin", io.StringIO("# Hi\n"))

    assert main(["send", "-b", mica.path, "-a", "macs"]) == 0
    id = capsys.readouterr().out.strip()
    assert "from-conversation: 2026-11-06-130102+1100\n" in (mica.microbox.outbox / id).read_text(encoding="utf-8")


def test_send_records_the_new_variable_before_the_old(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setenv("FX_AGENTS_MICROAGENT_ID", "2026-11-06-130102+1100")
    monkeypatch.setenv("MICA_AGENT", "2026-11-07-000000+1100")
    monkeypatch.setattr("sys.stdin", io.StringIO("# Hi\n"))

    assert main(["send", "-b", mica.path, "-a", "macs"]) == 0
    id = capsys.readouterr().out.strip()
    assert "from-conversation: 2026-11-06-130102+1100\n" in (mica.microbox.outbox / id).read_text(encoding="utf-8")


def test_send_records_the_harness_agent(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setenv("MICA_AGENT", "2026-11-06-130102+1100")
    monkeypatch.setattr("sys.stdin", io.StringIO("# Hi\n"))

    assert main(["send", "-b", mica.path, "-a", "macs"]) == 0
    id = capsys.readouterr().out.strip()
    assert "from-conversation: 2026-11-06-130102+1100\n" in (mica.microbox.outbox / id).read_text(encoding="utf-8")


@pytest.mark.parametrize(("agent", "expected"), [
    ("2026-11-07-100000+1100", "2026-11-07-100000+1100"),
    ("  ",                    "2026-11-06-130102+1100"),
])
def test_the_agent_variable_wins_over_the_conversation_variable_unless_blank(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], agent: str, expected: str) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setenv("MICA_AGENT", agent)
    monkeypatch.setenv("MICA_CONVERSATION", "2026-11-06-130102+1100")
    monkeypatch.setattr("sys.stdin", io.StringIO("# Hi\n"))

    assert main(["send", "-b", mica.path, "-a", "macs"]) == 0
    id = capsys.readouterr().out.strip()
    assert f"from-conversation: {expected}\n" in (mica.microbox.outbox / id).read_text(encoding="utf-8")


def test_a_bad_agent_variable_is_refused_naming_it(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    monkeypatch.setenv("MICA_AGENT", "two words")

    assert main(["check", "-b", mica.path]) == EXIT_FAILURE
    assert capsys.readouterr().err.startswith("ERROR: fx-macromail: $MICA_AGENT: invalid conversation id 'two words'")


def test_an_empty_conversation_variable_is_none(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setenv("MICA_CONVERSATION", "  ")
    monkeypatch.setattr("sys.stdin", io.StringIO("# Hi\n"))

    assert main(["send", "-b", mica.path, "-a", "macs"]) == 0
    id = capsys.readouterr().out.strip()
    assert "conversation" not in (mica.microbox.outbox / id).read_text(encoding="utf-8")


def test_a_bad_conversation_variable_is_refused(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    monkeypatch.setenv("MICA_CONVERSATION", "two words")

    assert main(["check", "-b", mica.path]) == EXIT_FAILURE
    assert capsys.readouterr().err.startswith("ERROR: fx-macromail: $MICA_CONVERSATION: invalid conversation id 'two words'")


NOTE = "note: 1 more message in the inbox is for another conversation, so not listed: 1 for two; it is another agent's to handle, not yours (`fx-macromail check --all` lists it)\n"


@pytest.mark.parametrize(("flags", "listed", "noted"), [([], "mine.md\n", NOTE), (["--all"], "mine.md\ntheirs.md\n", ""), (["-A"], "mine.md\ntheirs.md\n", "")])
def test_check_narrows_to_the_harness_conversation_unless_all(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], flags: list[str], listed: str, noted: str) -> None:
    mica = spaces.new("mica", "mica")

    for id in ["one", "two"]:
        (mica.root / ".microspace" / "convos" / id).mkdir(parents=True)

    for name, to_conversation in [("mine", "one"), ("theirs", "two")]:
        text = envelope_text("macs", "mica").replace("---\n\n", f"to-conversation: {to_conversation}\n---\n\n")
        (mica.microbox.inbox / f"{name}.md").write_text(text, encoding="utf-8")

    monkeypatch.setenv("MICA_CONVERSATION", "one")
    assert main(["check", "-b", mica.path, *flags]) == 0
    assert capsys.readouterr() == (listed, noted)


def test_check_in_a_newer_conversation_is_told_of_the_recipient_mail(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    logo = spaces.new("logo", "logo")

    for id in ["2026-11-04-212731+1100", "2026-11-06-185124+1100"]:
        (logo.root / ".microspace" / "convos" / id).mkdir(parents=True)

    logo.microbox.set_recipient("2026-11-04-212731+1100")
    (logo.microbox.inbox / "request.md").write_text(envelope_text("arch", "logo"), encoding="utf-8")

    monkeypatch.setenv("MICA_CONVERSATION", "2026-11-06-185124+1100")
    assert main(["check", "-b", logo.path]) == 0
    assert capsys.readouterr() == ("No mail for logo in this conversation (1 message for other conversations, theirs to handle; --all lists it).\n", "note: 1 more message in the inbox is for another conversation, so not listed: 1 for 2026-11-04-212731+1100 (this microbox's recipient); it is another agent's to handle, not yours (`fx-macromail check --all` lists it)\n")

    (logo.microbox.inbox / "second.md").write_text(envelope_text("arch", "logo"), encoding="utf-8")
    assert main(["check", "-b", logo.path]) == 0
    assert capsys.readouterr().out == "No mail for logo in this conversation (2 messages for other conversations, theirs to handle; --all lists them).\n"


def test_recipient_prints_nothing_when_none_is_set(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    assert main(["recipient", "-b", mica.path]) == 0
    assert capsys.readouterr() == ("", "")


def test_recipient_sets_shows_and_clears(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    (Path(mica.path) / ".microspace" / "convos" / "2026-11-06-130102+1100").mkdir(parents=True)

    assert main(["recipient", "-b", mica.path, "--set", "2026-11-06-130102+1100"]) == 0
    assert main(["recipient", "-b", mica.path]) == 0
    assert main(["recipient", "-b", mica.path, "--clear"]) == 0
    assert main(["recipient", "-b", mica.path]) == 0
    assert capsys.readouterr().out == "recipient set to 2026-11-06-130102+1100, nominated\n2026-11-06-130102+1100 (nominated)\nrecipient cleared\n"
    assert MicroboxConfig.from_path(mica.microbox.config_path) == MicroboxConfig("mica")


def test_recipient_follow_and_release(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    convos = Path(mica.path) / ".microspace" / "convos"
    (convos / "one").mkdir(parents=True)
    (convos / "gone").mkdir()

    def run(*args: str) -> tuple[str, str]:
        assert main(["recipient", "-b", mica.path, *args]) == 0
        return capsys.readouterr()

    assert run("--follow", "one")  == ("recipient set to one, followed\n", "")
    assert run()                   == ("one (followed)\n", "")
    assert run("--set", "one")     == ("recipient set to one, nominated\n", "")
    assert run("--follow", "two")  == ("", "note: nothing changed: a live conversation is nominated\n")
    assert run("--release", "two") == ("", "note: nothing changed: two is not the nominated recipient\n")
    assert run("--release", "one") == ("nomination of one released: it stays the recipient until the next follow\n", "")
    assert run("--set", "gone")    == ("recipient set to gone, nominated\n", "")
    (convos / "gone").rmdir()
    assert run()                   == ("gone (nominated, but archived or gone, so the next follow moves it)\n", "")
    assert run("--follow", "one")  == ("recipient set to one, followed\n", "")
    (convos / "one").rmdir()
    assert run()                   == ("one (followed, but archived or gone)\n", "")


@pytest.mark.parametrize("id", ["2026-11-03-100834+1100", "2026-11-03-100834+1100-dev-claude", "2026-11-03-100834+1100-stale"])
def test_recipient_set_stores_the_stamp_and_a_rename_keeps_it(spaces: Spaces, capsys: pytest.CaptureFixture[str], id: str) -> None:
    mica   = spaces.new("mica", "mica")
    convos = Path(mica.path) / ".microspace" / "convos"
    (convos / "2026-11-03-100834+1100-dev-claude").mkdir(parents=True)

    assert main(["recipient", "-b", mica.path, "--set", id]) == 0
    assert capsys.readouterr().out == "recipient set to 2026-11-03-100834+1100, nominated, live as 2026-11-03-100834+1100-dev-claude\n"
    assert mica.microbox.local_config == LocalConfig("2026-11-03-100834+1100", nominated=True)

    (convos / "2026-11-03-100834+1100-dev-claude").rename(convos / "2026-11-03-100834+1100-microprotocol")
    assert main(["recipient", "-b", mica.path]) == 0
    assert capsys.readouterr().out == "2026-11-03-100834+1100 (nominated, live as 2026-11-03-100834+1100-microprotocol)\n"


def test_recipient_warns_of_a_stamp_naming_two_conversations(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    convos = Path(mica.path) / ".microspace" / "convos"
    (convos / "2026-11-03-100834+1100-a").mkdir(parents=True)
    (convos / "two").mkdir()
    mica.microbox.set_recipient("2026-11-03-100834+1100", nominated=True)
    (convos / "2026-11-03-100834+1100-b").mkdir()

    assert main(["recipient", "-b", mica.path]) == 0
    assert capsys.readouterr().out == "2026-11-03-100834+1100 (nominated, but WARNING: its stamp names more than one live conversation (2026-11-03-100834+1100-a, 2026-11-03-100834+1100-b): archive or rename one)\n"

    assert main(["recipient", "-b", mica.path, "--follow", "two"]) == 0
    assert capsys.readouterr().err == "note: nothing changed: the nominated stamp names more than one live conversation (2026-11-03-100834+1100-a, 2026-11-03-100834+1100-b): archive or rename one\n"


@pytest.mark.parametrize(("id", "why"), [
    ("2026-11-03-100834+1100", "names more than one conversation: 2026-11-03-100834+1100-a, 2026-11-03-100834+1100-b"),
    ("2026-11-04",             "names no live conversation"),
    ("z_archive",              "names no live conversation"),
])
def test_recipient_set_refuses_an_ambiguous_or_unmatched_id(spaces: Spaces, capsys: pytest.CaptureFixture[str], id: str, why: str) -> None:
    mica   = spaces.new("mica", "mica")
    convos = Path(mica.path) / ".microspace" / "convos"

    for name in ("2026-11-03-100834+1100-a", "2026-11-03-100834+1100-b", "z_archive/2026-11-03-x"):
        (convos / name).mkdir(parents=True)

    assert main(["recipient", "-b", mica.path, "--set", id]) == EXIT_FAILURE
    assert why in capsys.readouterr().err
    assert mica.microbox.recipient is None


def test_recipient_refuses_a_bad_conversation_id(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    with pytest.raises(SystemExit) as caught:
        main(["recipient", "-b", mica.path, "--set", "a/b"])

    assert caught.value.code == EXIT_USAGE
    assert "invalid conversation id 'a/b'" in capsys.readouterr().err


def test_recipient_takes_set_or_clear_not_both(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["recipient", "--set", "x", "--clear"])

    assert caught.value.code == EXIT_USAGE


def test_recipient_needs_a_microbox(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    plain = spaces.new("plain")

    assert main(["recipient", "-b", plain.path]) == EXIT_FAILURE
    assert capsys.readouterr().err == f"ERROR: fx-macromail: {plain.root} has no .microspace/mail/: run `fx-macromail init --microbox DIR` to set one up\n"


def test_recipient_reports_a_broken_local_config(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    write_config(mica, "[mail]\nrecipient = 7\n", local=True)

    assert main(["recipient", "-b", mica.path]) == EXIT_FAILURE
    err = capsys.readouterr().err.splitlines()
    assert json.loads(err[0]) == {"path": str(mica.microbox.local_config_path), "reason": "the recipient must be a string, not int"}
    assert err[-1] == REFUSAL


def test_recipient_refuses_to_start_on_a_config_of_another_version(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    write_config(mica, "[mail]\naddress = 7\n")
    (Path(mica.path) / ".microspace" / "convos" / "x").mkdir(parents=True)

    assert main(["recipient", "-b", mica.path, "--set", "x"]) == EXIT_FAILURE
    assert mica.microbox.recipient is None


def test_recipient_reports_a_config_it_cannot_write(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (Path(mica.path) / ".microspace" / "convos" / "x").mkdir(parents=True)
    mica.microbox.space.chmod(0o500)

    try:
        assert main(["recipient", "-b", mica.path, "--set", "x"]) == EXIT_FAILURE

    finally:
        mica.microbox.space.chmod(0o755)

    assert "Permission denied" in capsys.readouterr().err


def test_run_walks_with_the_macrospace_excludes(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    spaces.new("mica", "mica")
    spaces.new("skipme/hidden", "hidden")
    make_macrospace(spaces.directory, '["skip*"]')

    assert main(["run", "-r", str(spaces.directory), "-n", "0.01", "--once"]) == 0
    assert "hidden" not in capsys.readouterr().out


def test_doctor_checks_the_macrospace_config_of_a_tree(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    config = make_macrospace(spaces.directory, '["skip*"]')
    mica.microbox.set_recipient("one")

    assert main(["doctor", "-r", str(spaces.directory)]) == 0
    out = capsys.readouterr().out
    assert f"ok:      settings: exclude skip* (from {config})\n" in out
    assert f"ok:      {mica.microbox.config_path}: address mica\n" in out
    assert f"ok:      {mica.microbox.local_config_path}: recipient one\n" in out


def traffic_space(spaces: Spaces) -> Space:
    arch = spaces.new("arch", "arch")
    spaces.new("mama", "mama")
    (arch.microbox.outbox / "20261109113000-arch-ghost.md").write_text(envelope_text("arch", "ghost"), encoding="utf-8")
    return arch


def test_traffic_text_from_the_root(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    traffic_space(spaces)

    assert main(["traffic", "--root", str(spaces.directory)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Messages, all time:\n  arch  → ghost     1    ghost → arch      0\n")
    assert "  held: 20261109113000-arch-ghost.md: held in arch's outbox: no microbox has the address 'ghost'\n" in out


def test_traffic_finds_the_macrospace_from_a_microbox(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    arch = traffic_space(spaces)
    make_macrospace(spaces.directory)

    assert main(["traffic", "-b", arch.path, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["root"] == str(spaces.directory)


def test_traffic_since(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    traffic_space(spaces)

    assert main(["traffic", "-r", str(spaces.directory), "--since", "2026-11-01"]) == 0
    assert capsys.readouterr().out.startswith("Messages, since 2026-11-01 00:00:00")


def test_traffic_refuses_a_bad_since(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["traffic", "--since", "yesterday"])

    assert "not a date, or a date and time: 'yesterday'" in capsys.readouterr().err


def test_traffic_dot_and_svg(spaces: Spaces, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    traffic_space(spaces)
    root = str(spaces.directory)

    assert main(["traffic", "-r", root, "--dot"]) == 0
    dot = capsys.readouterr().out
    assert dot.startswith("digraph macromail {")

    bin = tmp_path / "bin"
    bin.mkdir()
    monkeypatch.setenv("PATH", str(bin))
    assert main(["traffic", "-r", root, "--svg"]) == 0
    assert capsys.readouterr() == (dot, "note: Graphviz's dot isn't installed, so this is the graph's DOT text, not SVG\n")

    (bin / "dot").write_text('#!/bin/sh\nwhile read -r _; do :; done\necho "<svg/>"\n', encoding="utf-8")
    (bin / "dot").chmod(0o755)
    assert main(["traffic", "-r", root, "--svg"]) == 0
    assert capsys.readouterr().out == "<svg/>\n"

    (bin / "dot").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    assert main(["traffic", "-r", root, "--svg"]) == EXIT_FAILURE
    assert "dot failed" in capsys.readouterr().err


def test_traffic_needs_a_microbox_or_a_root(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    plain = spaces.new("plain")

    assert main(["traffic", "-b", plain.path]) == EXIT_FAILURE
    assert "or give --root DIR to look under DIR" in capsys.readouterr().err

    assert main(["traffic", "-r", str(spaces.directory / "absent")]) == EXIT_FAILURE
    assert "is not a directory" in capsys.readouterr().err


def test_traffic_reports_an_output_it_cannot_write(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    traffic_space(spaces)

    assert main(["traffic", "-r", str(spaces.directory), "-o", str(spaces.directory)]) == EXIT_FAILURE
    assert "ERROR: fx-macromail:" in capsys.readouterr().err


def test_send_copies_the_macrospaces_coordinator_and_check_lists_the_copy(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    make_macrospace(spaces.directory).write_text(f'{MACROSPACE_HEADER}coordinator = "arch"\n', encoding="utf-8")
    mica, arch = spaces.new("mica", "mica"), spaces.new("arch", "arch")
    spaces.new("macs", "macs")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hello\n"))

    assert main(send(mica.root, "-a", "macs", "--cc", "mama")) == 0
    captured = capsys.readouterr()
    assert captured.out.strip().endswith("-mica-macs.md")
    assert "note: copied to mama, arch" in captured.err

    copy = next(name for name in mica.names(mica.microbox.outbox) if name.endswith("-mica-arch.md"))
    (arch.microbox.inbox / copy).write_text((mica.microbox.outbox / copy).read_text(encoding="utf-8"), encoding="utf-8")

    assert main(["check", "-b", arch.path]) == 0
    assert capsys.readouterr().out == f"no reply needed:\n  {copy}\n"

    assert main(["read", "-b", arch.path, "-m", copy]) == 0
    assert "note: this is a copy of a message to macs" in capsys.readouterr().err


def test_a_reply_takes_cc_and_address(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("mama", "mama")
    (mica.microbox.inbox / ID).write_text(envelope_text("macs", "mica"), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Ok\n"))

    assert main(["reply", "-b", mica.path, "-m", ID, "-a", "mama", "--cc", "arch"]) == 0
    assert capsys.readouterr().err.strip().splitlines()[-1] == "note: copied to arch"
    assert sorted(name.split("-")[-1] for name in mica.names(mica.microbox.outbox)) == ["arch.md", "mama.md"]


def test_unreadable_settings_copy_no_one_and_warn(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    config = make_macrospace(spaces.directory)
    mica   = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hello\n"))
    config.chmod(0)

    try:
        assert main(send(mica.root, "-a", "macs")) == 0

    finally:
        config.chmod(0o600)

    assert "warning: not copying the coordinator, as the settings can't be read" in capsys.readouterr().err
    assert len(mica.names(mica.microbox.outbox)) == 1


MAMA_STAMP = "2026-11-07-212456+1100"
MAMA_DIR   = f"{MAMA_STAMP}-mama"
OTHER_DIR  = "2026-11-08-090000+1100"


def with_conversations(space: Space, *names: str) -> Space:
    for name in names:
        (space.root / ".microspace" / "convos" / name).mkdir(parents=True)

    return space


def sent_envelope(space: Space, capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    text = (space.microbox.outbox / capsys.readouterr().out.strip()).read_text(encoding="utf-8")
    return dict(line.split(":", 1) for line in text.split("---")[1].strip().splitlines())


@pytest.mark.parametrize("name", ["mama", "212456", MAMA_STAMP, MAMA_DIR, "2026-11-07"])
def test_send_to_a_conversation_of_another_microspace_records_its_stamp(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    mica = spaces.new("mica", "mica")
    with_conversations(spaces.new("macs", "macs"), MAMA_DIR, OTHER_DIR)
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", f"macs/{name}")) == 0
    fields = sent_envelope(mica, capsys)
    assert (fields["to"].strip(), fields["to-conversation"].strip()) == ("macs", MAMA_STAMP)


def test_send_to_a_conversation_of_its_own_microspace_is_allowed(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = with_conversations(spaces.new("mica", "mica"), MAMA_DIR)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "mica/mama")) == 0
    fields = sent_envelope(mica, capsys)
    assert (fields["to"].strip(), fields["to-conversation"].strip()) == ("mica", MAMA_STAMP)


@pytest.mark.parametrize(("name", "reason"), [
    ("gone",   "no live conversation 'gone' (there are: mama, 090000)"),
    ("..",     "no live conversation '..' (there are: mama, 090000)"),
    ("../x",   "no live conversation '../x' (there are: mama, 090000)"),
    ("/x",     "no live conversation '/x' (there are: mama, 090000)"),
    ("2026",   "'2026' names more than one conversation: mama, 090000; give more of its name"),
])
def test_send_refuses_a_conversation_that_is_gone_or_unclear_naming_it(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, name: str, reason: str) -> None:
    mica = spaces.new("mica", "mica")
    with_conversations(spaces.new("macs", "macs"), MAMA_DIR, OTHER_DIR)
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", f"macs/{name}")) == EXIT_FAILURE
    assert capsys.readouterr().err == f"ERROR: fx-macromail: cannot send to macs/{name}: {reason}\n"
    assert mica.names(mica.microbox.outbox) == []


def test_send_to_a_conversation_of_an_address_nobody_has_is_refused(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "isos/mama")) == EXIT_FAILURE
    assert f"no microspace under {spaces.directory} has the address 'isos'" in capsys.readouterr().err


def test_send_to_a_conversation_of_an_address_two_microspaces_have_is_refused(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("one", "twin")
    spaces.new("two", "twin")
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "twin/mama")) == EXIT_FAILURE
    assert "the address 'twin' is claimed by more than one microspace" in capsys.readouterr().err


@pytest.mark.parametrize(("name", "agent_id", "slug"), [
    ("docs/README.md", "docs/README.md",                    "docs/README.md"),
    (".zshrc",         ".zshrc",                            ".zshrc"),
    ("2026-11-09-1",   "agents/2026-11-09-101010+1100-notes", "notes"),
])
def test_send_to_a_file_agent_named_by_a_path_splits_the_address_at_the_first_slash(
    spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, name: str, agent_id: str, slug: str,
) -> None:
    mica  = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    _macrospace(spaces.directory)
    stamp = "2026-11-09-101010+1100"
    listing = [{"id": agent_id, "stamp": stamp, "slug": slug, "short": name}, {"id": MAMA_DIR, "stamp": MAMA_STAMP, "slug": "mama", "short": "mama"}]
    monkeypatch.setattr(routing, "ask_mica", lambda root: json.dumps(listing))
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", f"macs/{name}")) == 0
    fields = sent_envelope(mica, capsys)
    assert (fields["to"].strip(), fields["to-conversation"].strip()) == ("macs", stamp)


@pytest.mark.parametrize("address", ["macs/", "macs/a b", "macs/a\"b", "MACS!/mama"])
def test_send_refuses_a_malformed_conversation_address(spaces: Spaces, capsys: pytest.CaptureFixture[str], address: str) -> None:
    mica = spaces.new("mica", "mica")

    with pytest.raises(SystemExit) as caught:
        main(send(mica.root, "-a", address))

    assert caught.value.code == EXIT_USAGE
    assert "argument --address/-a" in capsys.readouterr().err


def test_addresses_lists_each_microspaces_conversations_under_it_by_short_name(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("fx-microharness", "mica")
    macs = with_conversations(spaces.new("fx-macroscope", "macs"), MAMA_DIR, OTHER_DIR, "2026-11-09-090000+1100")
    _macrospace(spaces.directory)

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr() == (f"macs  {macs.root}\n  macs/mama\n  macs/2026-11-08-090000+1100\n  macs/2026-11-09-090000+1100\nmica  {mica.root}\n", "")


def test_cc_names_one_conversation_of_a_microspace(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    with_conversations(spaces.new("macs", "macs"), MAMA_DIR, OTHER_DIR)
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "macs", "--cc", "macs/mama")) == 0

    id    = capsys.readouterr().out.strip()
    copy  = next(path for path in mica.microbox.outbox.iterdir() if path.name != id).read_text(encoding="utf-8")

    assert "cc:" in (mica.microbox.outbox / id).read_text(encoding="utf-8")
    assert f"to-conversation: {MAMA_STAMP}\n" in copy
    assert "to-agent:" in copy and "macs/mama" in copy


def test_cc_refuses_a_conversation_that_is_gone(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    with_conversations(spaces.new("macs", "macs"), MAMA_DIR)
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "macs", "--cc", "macs/gone")) == EXIT_FAILURE
    assert "cannot copy to macs/gone" in capsys.readouterr().err
    assert mica.names(mica.microbox.outbox) == []


def test_keep_marks_a_message_and_check_and_read_new_list_it_as_kept(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / ID).write_text(envelope_text("macs", "mica"), encoding="utf-8")
    (mica.microbox.inbox / "other.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    monkeypatch.delenv("MICA_AGENT", raising=False)

    assert main(["keep", "-b", mica.path, "-m", ID]) == 0
    assert capsys.readouterr().out == f"kept {ID}\n"

    assert main(["check", "-b", mica.path]) == 0
    captured = capsys.readouterr()
    assert captured.out == f"{ID}\nother.md\n"
    assert f"note: [kept] {ID}:" in captured.err

    assert main(["read", "-b", mica.path, "--new"]) == 0
    assert f"===== {ID} [kept] =====" in capsys.readouterr().out


def test_low_mail_is_marked_by_check_and_read(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    low = "---\nfrom: macs\nto: mica\nlow: true\ncreated: 2026-11-03 09:00:00+00:00\n---\n\n# FYI\n"
    (mica.microbox.inbox / "1-a.md").write_text(low, encoding="utf-8")
    (mica.microbox.inbox / "2-b.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    monkeypatch.delenv("MICA_AGENT", raising=False)

    assert main(["check", "-b", mica.path]) == 0
    captured = capsys.readouterr()
    assert captured.out == "1-a.md\n2-b.md\n"
    assert "note: [low] 1-a.md: nobody must act on it within minutes; it waits for the agent's next turn" in captured.err
    assert "2-b.md" not in captured.err

    assert main(["read", "-b", mica.path, "--new"]) == 0
    out = capsys.readouterr().out
    assert "===== 1-a.md [low] =====" in out
    assert "===== 2-b.md =====" in out

    assert main(["read", "-b", mica.path, "-m", "1-a"]) == 0
    assert "note: [low] nobody must act on this message within minutes" in capsys.readouterr().err

    assert main(["read", "-b", mica.path, "-m", "2-b"]) == 0
    assert "[low]" not in capsys.readouterr().err


def test_check_notes_several_low_messages_in_the_plural(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-a.md").write_text(COPY_OF, encoding="utf-8")
    (mica.microbox.inbox / "2-b.md").write_text(COPY_OF, encoding="utf-8")
    monkeypatch.delenv("MICA_AGENT", raising=False)

    assert main(["check", "-b", mica.path]) == 0
    assert "note: [low] 1-a.md, 2-b.md: nobody must act on them within minutes; they wait for the agent's next turn" in capsys.readouterr().err


def test_keep_marks_a_copy_kept_in_the_apart_list(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "copy.md").write_text(COPY_OF, encoding="utf-8")
    monkeypatch.delenv("MICA_AGENT", raising=False)

    assert main(["keep", "-b", mica.path, "-m", "copy"]) == 0
    capsys.readouterr()
    assert main(["check", "-b", mica.path]) == 0
    captured = capsys.readouterr()
    assert captured.out == "no reply needed:\n  copy.md\n"
    assert "note: [kept] copy.md: marked kept" in captured.err


def test_keep_refuses_another_agents_message(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    monkeypatch.setenv("MICA_AGENT", ONE)

    assert main(["keep", "-b", mica.path, "-m", "theirs"]) == EXIT_FAILURE
    assert capsys.readouterr() == ("", "ERROR: fx-macromail: theirs.md is for two, not this agent: leave it for it\n")

    assert main(["keep", "-b", mica.path, "-m", "mine"]) == 0


def test_keep_without_an_agent_or_when_the_conversations_cannot_be_listed_goes_ahead(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    monkeypatch.delenv("MICA_AGENT", raising=False)
    assert main(["keep", "-b", mica.path, "-m", "theirs"]) == 0

    def refuse(*args: object, **kwargs: object) -> None:
        raise ConvoError("cannot list")

    monkeypatch.setenv("MICA_AGENT", ONE)
    monkeypatch.setattr("fx_macromail.mail.Mail.other_owner", refuse)
    assert main(["keep", "-b", mica.path, "-m", "anyones"]) == 0


COPY_OF = "---\nfrom: macs\nto: mica\ncopy-of: mama\ncreated: 2026-11-03 09:00:00+00:00\n---\n\n# Hi\n"


def test_read_several_messages_in_one_call(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    urgent = "---\nfrom: macs\nto: mica\nurgent: true\ncreated: 2026-11-03 09:00:00+00:00\n---\n\n# Now\n"
    beacon = "---\nfrom: macs\nto: mica\nauto: beacon\ncreated: 2026-11-03 09:00:00+00:00\n---\n\n# Beacon\n"
    (mica.microbox.inbox / "1-a.md").write_text(urgent, encoding="utf-8")
    (mica.microbox.inbox / "2-b.md").write_text(beacon, encoding="utf-8")
    (mica.microbox.inbox / "3-c.md").write_text(COPY_OF, encoding="utf-8")
    (mica.microbox.inbox / "4-d.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    monkeypatch.delenv("MICA_AGENT", raising=False)
    assert main(["keep", "-b", mica.path, "-m", "4-d"]) == 0
    capsys.readouterr()

    assert main(["read", "-b", mica.path, "-m", "1-a", "-m", "2-b", "-m", "3-c", "-m", "4-d"]) == 0
    captured = capsys.readouterr()
    assert captured.out.index("===== 1-a.md [URGENT] =====") < captured.out.index("===== 2-b.md [beacon] =====") < captured.out.index("===== 3-c.md [low] =====") < captured.out.index("===== 4-d.md [kept] =====")
    assert "[URGENT] 1-a.md" in captured.err
    assert "[beacon] 2-b.md" in captured.err
    assert "3-c.md is a copy" in captured.err


def test_read_several_plain_messages_prints_no_notes(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-a.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    (mica.microbox.inbox / "2-b.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert main(["read", "-b", mica.path, "-m", "1-a", "-m", "2-b"]) == 0

    captured = capsys.readouterr()

    assert "===== 1-a.md =====" in captured.out
    assert "===== 2-b.md =====" in captured.out
    assert captured.err == ""


def test_read_several_messages_reports_a_missing_one(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-a.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert main(["read", "-b", mica.path, "-m", "1-a", "-m", "2-b"]) == EXIT_FAILURE
    assert "there is no 2-b.md in the inbox" in capsys.readouterr().err


def test_archive_and_keep_several_messages_in_one_call(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    for name in ("1-a.md", "2-b.md", "3-c.md"):
        (mica.microbox.inbox / name).write_text(envelope_text("macs", "mica"), encoding="utf-8")

    monkeypatch.delenv("MICA_AGENT", raising=False)

    assert main(["keep", "-b", mica.path, "-m", "1-a", "-m", "2-b"]) == 0
    assert capsys.readouterr().out == "kept 1-a.md\nkept 2-b.md\n"

    assert main(["archive", "-b", mica.path, "-m", "1-a", "-m", "3-c"]) == 0
    assert capsys.readouterr().out == "archived 1-a.md\narchived 3-c.md\n"
    assert mica.names(mica.microbox.archive) == ["1-a.md", "3-c.md"]


def test_archive_several_refuses_all_when_one_is_another_agents(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-a.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    (mica.microbox.inbox / "2-b.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    monkeypatch.setenv("MICA_AGENT", ONE)

    def owner(self: object, id: str) -> str | None:
        return "someone-else" if id == "2-b.md" else None

    monkeypatch.setattr("fx_macromail.mail.Mail.other_owner", owner)

    assert main(["archive", "-b", mica.path, "-m", "1-a", "-m", "2-b"]) == EXIT_FAILURE
    assert "2-b.md is for someone-else" in capsys.readouterr().err
    assert mica.names(mica.microbox.archive) == []


def with_aliases(space: Space, table: str) -> Space:
    space.microbox.config_path.write_text(space.microbox.config_path.read_text(encoding="utf-8") + f"\n[mail.aliases]\n{table}\n", encoding="utf-8")
    return space


def logged(home: Path) -> str:
    path = home / ".local" / "state" / "fx-agents" / "logs" / "fx-macromail" / "current.log"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_send_to_an_alias_resolves_it_and_logs_the_hit(spaces: Spaces, home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    with_aliases(with_conversations(spaces.new("macs", "macs"), MAMA_DIR), 'boss = "mama"')
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "macs/boss")) == 0
    assert sent_envelope(mica, capsys)["to-conversation"].strip() == MAMA_STAMP

    [line] = [line for line in logged(home).splitlines() if "alias" in line]
    assert "alias macs/boss -> mama resolved to macs/mama, sent by mica" in line


def test_a_live_name_wins_over_an_alias_and_logs_nothing(spaces: Spaces, home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    with_aliases(with_conversations(spaces.new("macs", "macs"), MAMA_DIR, OTHER_DIR), 'mama = "090000"')
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "macs/mama")) == 0
    assert sent_envelope(mica, capsys)["to-conversation"].strip() == MAMA_STAMP
    assert "alias" not in logged(home)


@pytest.mark.parametrize("table", ['boss = "nobody"', 'boss = "other"\nother = "mama"'])
def test_an_alias_whose_value_is_not_live_is_refused_and_never_followed_twice(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, table: str) -> None:
    mica = spaces.new("mica", "mica")
    with_aliases(with_conversations(spaces.new("macs", "macs"), MAMA_DIR), table)
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "macs/boss")) == EXIT_FAILURE
    assert "no live conversation 'boss' (an alias of " in capsys.readouterr().err


def test_cc_resolves_an_alias(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    with_aliases(with_conversations(spaces.new("macs", "macs"), MAMA_DIR), 'boss = "mama"')
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "macs", "--cc", "macs/boss")) == 0
    id   = capsys.readouterr().out.strip()
    copy = next(path for path in mica.microbox.outbox.iterdir() if path.name != id).read_text(encoding="utf-8")
    assert f"to-conversation: {MAMA_STAMP}\n" in copy


def test_a_bad_alias_table_in_the_target_is_a_refusal(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    macs = with_aliases(with_conversations(spaces.new("macs", "macs"), MAMA_DIR), 'boss = 7')

    with pytest.raises(ConvoError, match="cannot read the aliases"):
        Mail.from_root(mica.root).target_of(macs.root, "macs", "mama")


def test_an_alias_in_the_senders_own_microspace_is_used(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = with_aliases(with_conversations(spaces.new("mica", "mica"), MAMA_DIR), 'boss = "mama"')
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))
    monkeypatch.setenv("FX_AGENTS_MICROAGENT_ID", OTHER_DIR)

    assert main(send(mica.root, "-a", "mica/boss")) == 0
    assert sent_envelope(mica, capsys)["to-conversation"].strip() == MAMA_STAMP


def forwarding(spaces: Spaces, table: str) -> tuple[Space, Space]:
    mica = spaces.new("mica", "mica")
    with_aliases(with_conversations(spaces.new("macs", "macs")), table)
    arch = with_conversations(spaces.new("arch", "arch"), MAMA_DIR)
    _macrospace(spaces.directory)
    return mica, arch


def test_an_alias_of_another_microspace_forwards_to_it_and_logs_the_hit(spaces: Spaces, home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica, _ = forwarding(spaces, 'lead = "arch/mama"')
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "macs/lead")) == 0
    fields = sent_envelope(mica, capsys)
    assert (fields["to"].strip(), fields["to-conversation"].strip()) == ("arch", MAMA_STAMP)
    assert "alias macs/lead -> arch/mama resolved to arch/mama, sent by mica" in logged(home)


def test_cc_forwards_an_alias_of_another_microspace(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica, _ = forwarding(spaces, 'lead = "arch/mama"')
    spaces.new("isos", "isos")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "isos", "--cc", "macs/lead")) == 0
    id   = capsys.readouterr().out.strip()
    copy = next(path for path in mica.microbox.outbox.iterdir() if path.name != id).read_text(encoding="utf-8")
    assert f"to-conversation: {MAMA_STAMP}\n" in copy
    assert re.search(r"^to:\s+arch$", copy, re.MULTILINE)


def test_an_alias_forwarding_to_the_senders_own_microspace_is_found(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica = with_conversations(spaces.new("mica", "mica"), MAMA_DIR)
    with_aliases(spaces.new("macs", "macs"), 'lead = "mica/mama"')
    _macrospace(spaces.directory)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))
    monkeypatch.setenv("FX_AGENTS_MICROAGENT_ID", OTHER_DIR)

    assert main(send(mica.root, "-a", "macs/lead")) == 0
    fields = sent_envelope(mica, capsys)
    assert (fields["to"].strip(), fields["to-conversation"].strip()) == ("mica", MAMA_STAMP)


@pytest.mark.parametrize(("table", "reason"), [
    ('lead = "arch/nobody"', "no live conversation 'lead' (an alias of 'arch/nobody': "),
    ('lead = "arch/"', "(an alias of 'arch/': not a conversation name: '')"),
    ('lead = "gone/mama"', "(an alias of 'gone/mama': the microspace with the address 'gone' can't be found)"),
])
def test_a_forwarding_alias_that_leads_nowhere_is_refused(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, table: str, reason: str) -> None:
    mica, _ = forwarding(spaces, table)
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "macs/lead")) == EXIT_FAILURE
    assert reason in capsys.readouterr().err


def test_a_forwarded_name_is_looked_up_without_aliases(spaces: Spaces, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    mica, arch = forwarding(spaces, 'lead = "arch/boss"')
    with_aliases(arch, 'boss = "mama"')
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    assert main(send(mica.root, "-a", "macs/lead")) == EXIT_FAILURE
    assert "no live conversation 'lead' (an alias of 'arch/boss': " in capsys.readouterr().err
