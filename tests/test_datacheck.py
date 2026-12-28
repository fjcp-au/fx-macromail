import json

from pathlib import Path

import pytest

from conftest              import Space, Spaces, envelope_text, make_macrospace, write_config
from fx_macromail.__main__ import main
from fx_macromail.datacheck import Finding, Report


OLD_CONFIG = 'format = "fx-microspace-config"\nversion = 1\n'
STAMP      = "2026-11-03-100834+1100"


def reasons(report: Report) -> dict[Path, str]:
    return {finding.path: finding.reason for finding in report.findings}


def stale_message(space: Space, name: str = "1-macs-mica.md") -> Path:
    path = space.microbox.inbox / name
    path.write_text("Hello, with no header.\n", encoding="utf-8")
    return path


def test_a_finding_is_a_json_line_with_its_path_and_reason() -> None:
    finding = Finding(Path("/x/ü"), "old")

    assert json.loads(finding.to_json()) == {"path": "/x/ü", "reason": "old"}
    assert "ü" in finding.to_json()


def test_current_data_has_no_findings(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    mica.post("1-mica-macs.md", envelope_text("mica", "macs"))
    (mica.microbox.inbox / "2-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    (mica.microbox.archive / "3-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    make_macrospace(spaces.directory)

    assert Report.of_tree(spaces.directory) == Report()


def test_a_message_with_no_header_is_a_finding_in_every_mail_folder(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    inbox, outbox, archive = (stale_message(mica), mica.post("2-mica-macs.md", "x"), mica.microbox.archive / "3-macs-mica.md")
    archive.write_text("x", encoding="utf-8")

    found = reasons(Report.of_tree(spaces.directory))

    assert set(found) == {inbox, outbox, archive}
    assert all(reason.startswith("not a message this version reads: ") for reason in found.values())


def test_other_files_in_a_mail_folder_are_not_messages(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "notes.txt").write_text("x", encoding="utf-8")
    (mica.microbox.inbox / ".1-macs-mica.md").write_text("x", encoding="utf-8")

    assert Report.of_tree(spaces.directory) == Report()


def test_a_config_of_another_version_is_a_finding(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    mica.microbox.config_path.write_text(OLD_CONFIG, encoding="utf-8")

    found = reasons(Report.of_microbox(mica.root))

    assert list(found) == [mica.microbox.config_path]
    assert "version 2" in found[mica.microbox.config_path]


@pytest.mark.parametrize("body", ["", "[toolbox]\nname = 'x'\n"])
def test_a_config_with_no_mail_section_is_a_microspace_without_mail_not_a_finding(body: str, spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    space = spaces.new("new")
    write_config(space, body)
    monkeypatch.chdir(space.root)

    assert Report.of_microbox(space.root) == Report()
    assert Report.of_here(space.root) == Report()
    assert main(["--check-data"]) == 0
    assert capsys.readouterr() == ("", "")


def test_a_mail_section_with_no_address_is_a_finding(spaces: Spaces) -> None:
    mica = spaces.new("mica")
    write_config(mica, "[mail]\n")

    found = reasons(Report.of_microbox(mica.root))

    assert found == {mica.microbox.config_path: "no address in [mail]"}


def test_a_local_config_of_another_version_is_a_finding(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    mica.microbox.local_config_path.write_text(OLD_CONFIG, encoding="utf-8")

    assert list(reasons(Report.of_microbox(mica.root))) == [mica.microbox.local_config_path]


def test_a_recipient_stored_as_a_directory_name_is_a_finding(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    write_config(mica, f'[mail]\nrecipient = "{STAMP}-work"\n', local=True)

    found = reasons(Report.of_microbox(mica.root))

    assert list(found) == [mica.microbox.local_config_path]
    assert "not a conversation's stamp" in found[mica.microbox.local_config_path]


def test_a_recipient_stored_as_a_stamp_is_current(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    write_config(mica, f'[mail]\nrecipient = "{STAMP}"\n', local=True)

    assert Report.of_microbox(mica.root) == Report()


def test_a_config_that_is_not_utf8_is_a_finding(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    mica.microbox.config_path.write_bytes(b"\xff\xfe\x00")

    assert reasons(Report.of_microbox(mica.root))[mica.microbox.config_path].startswith("not UTF-8")


def test_a_message_that_is_not_utf8_is_a_finding(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    path = mica.microbox.inbox / "1-macs-mica.md"
    path.write_bytes(b"\xff\xfe\x00")

    assert list(reasons(Report.of_microbox(mica.root))) == [path]


def test_settings_of_another_version_are_a_finding_and_the_walk_goes_on_with_the_shipped_ones(spaces: Spaces) -> None:
    mica     = spaces.new("mica", "mica")
    settings = make_macrospace(spaces.directory)
    settings.write_text("exclude = []\n", encoding="utf-8")
    stale    = stale_message(mica)

    assert set(reasons(Report.of_tree(spaces.directory))) == {settings, stale}


def test_the_walk_covers_every_microspace_with_mail(spaces: Spaces) -> None:
    make_macrospace(spaces.directory)
    one = stale_message(spaces.new("one", "one"))
    two = stale_message(spaces.new("deep/two", "two"))

    assert set(reasons(Report.of_here(spaces.directory / "one"))) == {one, two}


def test_without_a_macrospace_the_directory_itself_is_walked(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    path = stale_message(mica)

    assert list(reasons(Report.of_here(mica.root))) == [path]


def test_of_microbox_looks_at_one_microspace_only(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    stale_message(spaces.new("other", "other"))

    assert Report.of_microbox(mica.root) == Report()


def test_an_unreadable_message_folder_is_not_a_finding_but_a_path_that_could_not_be_looked_at(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    mica.microbox.inbox.chmod(0)

    try:
        report = Report.of_microbox(mica.root)

    finally:
        mica.microbox.inbox.chmod(0o700)

    assert report.findings   == []
    assert report.unreadable == [mica.microbox.inbox]


def test_an_unreadable_message_is_a_path_that_could_not_be_looked_at(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    path = mica.microbox.inbox / "1-macs-mica.md"
    path.write_text(envelope_text("macs", "mica"), encoding="utf-8")
    path.chmod(0)

    try:
        report = Report.of_microbox(mica.root)

    finally:
        path.chmod(0o600)

    assert report == Report(unreadable=[path])


def test_an_unreadable_config_is_a_path_that_could_not_be_looked_at(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    mica.microbox.config_path.chmod(0)

    try:
        report = Report.of_microbox(mica.root)

    finally:
        mica.microbox.config_path.chmod(0o600)

    assert report == Report(unreadable=[mica.microbox.config_path])


def test_a_mail_folder_that_is_a_file_is_skipped(spaces: Spaces) -> None:
    mica = spaces.new("mica", "mica")
    mica.microbox.inbox.rmdir()
    mica.microbox.inbox.write_text("x", encoding="utf-8")

    assert Report.of_microbox(mica.root) == Report()


def test_check_data_on_current_data_prints_nothing_and_exits_0(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    monkeypatch.chdir(mica.root)

    assert main(["--check-data"]) == 0
    assert capsys.readouterr() == ("", "")


def test_check_data_lists_each_old_file_as_a_json_line_and_exits_1(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica  = spaces.new("mica", "mica")
    stale = stale_message(mica)
    mica.microbox.local_config_path.write_text(OLD_CONFIG, encoding="utf-8")
    monkeypatch.chdir(mica.root)

    assert main(["--check-data"]) == 1

    captured = capsys.readouterr()
    lines    = [json.loads(line) for line in captured.out.splitlines()]

    assert captured.err == ""
    assert {line["path"] for line in lines} == {str(stale), str(mica.microbox.local_config_path)}
    assert all(set(line) == {"path", "reason"} for line in lines)


def test_check_data_exits_2_when_it_cannot_look(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    mica.microbox.inbox.chmod(0)
    monkeypatch.chdir(mica.root)

    try:
        assert main(["--check-data"]) == 2

    finally:
        mica.microbox.inbox.chmod(0o700)

    assert capsys.readouterr() == ("", f"ERROR: fx-macromail: cannot read {mica.microbox.inbox}, so cannot check it\n")


def test_check_data_is_read_only(spaces: Spaces, monkeypatch: pytest.MonkeyPatch) -> None:
    mica  = spaces.new("mica", "mica")
    stale = stale_message(mica)
    monkeypatch.chdir(mica.root)
    before = sorted(path for path in mica.root.rglob("*"))

    main(["--check-data"])

    assert sorted(path for path in mica.root.rglob("*")) == before
    assert stale.read_text(encoding="utf-8") == "Hello, with no header.\n"


@pytest.mark.parametrize("command", [["check"], ["recipient"], ["addresses"], ["doctor"], ["heal"]])
def test_a_command_refuses_to_start_on_old_data_in_its_microspace(command: list[str], spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica  = spaces.new("mica", "mica")
    stale = stale_message(mica)
    monkeypatch.chdir(mica.root)

    assert main(command) == 1

    err = capsys.readouterr().err.splitlines()

    assert json.loads(err[0])["path"] == str(stale)
    assert "will not start" in err[-1]


def test_a_command_with_a_root_refuses_on_old_data_anywhere_under_it(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    make_macrospace(spaces.directory)
    spaces.new("mica", "mica")
    stale = stale_message(spaces.new("other", "other"))

    assert main(["run", "-r", str(spaces.directory), "--once"]) == 1
    assert json.loads(capsys.readouterr().err.splitlines()[0])["path"] == str(stale)


def test_a_command_does_not_look_at_another_microspace(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    stale_message(spaces.new("other", "other"))

    assert main(["check", "-b", mica.path]) == 0
    assert capsys.readouterr().err == ""


def test_a_command_does_not_open_the_archive(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    for number in range(200):
        (mica.microbox.archive / f"{number}-macs-mica.md").write_text("old, with no header\n", encoding="utf-8")

    opened: list[Path] = []
    real               = Path.read_bytes

    def spy(self: Path) -> bytes:
        opened.append(self)
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", spy)

    assert main(["check", "-b", mica.path]) == 0
    assert not any(path.parent == mica.microbox.archive for path in opened)
    assert capsys.readouterr().err == ""
    assert Report.of_microbox(mica.root, archive=True).findings != []
    assert Report.of_tree(mica.root.parent, archive=False) == Report()


def test_help_and_version_need_no_clean_data(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    stale_message(mica)
    monkeypatch.chdir(mica.root)

    with pytest.raises(SystemExit) as stopped:
        main(["--version"])

    assert stopped.value.code == 0
    assert "will not start" not in capsys.readouterr().err
