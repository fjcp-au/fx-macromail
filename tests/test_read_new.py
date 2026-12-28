import pytest

from conftest  import Space, Spaces, envelope_text
from test_main import ONE, TWO, shared_inbox

from fx_macromail.__main__ import EXIT_USAGE, main
from fx_macromail.runner   import EXIT_FAILURE


def divided(mica: Space, *names: str, low: tuple[str, ...] = ()) -> str:
    return "".join(f"===== {name}.md{' [low]' if name in low else ''} =====\n{(mica.microbox.inbox / f'{name}.md').read_text(encoding='utf-8').rstrip()}\n\n" for name in names)


def test_read_new_prints_what_check_lists_for_the_agent_oldest_first(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    monkeypatch.setenv("MICA_AGENT", TWO)

    assert main(["read", "-b", mica.path, "--new"]) == 0

    captured = capsys.readouterr()

    assert captured.out == divided(mica, "anyones", "stale", "theirs")
    assert captured.err.startswith("note: ")


def test_read_new_is_what_check_lists_with_n_as_its_short_form(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    monkeypatch.setenv("MICA_AGENT", ONE)

    assert main(["read", "-b", mica.path, "-n"]) == 0
    assert capsys.readouterr().out == divided(mica, "mine")


def test_read_new_all_widens_it_as_check_all_does(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    monkeypatch.setenv("MICA_AGENT", ONE)

    assert main(["read", "-b", mica.path, "-n", "--all"]) == 0
    assert capsys.readouterr().out == divided(mica, "anyones", "mine", "stale", "theirs")


def test_read_new_with_no_agent_named_reads_every_message_and_notes_it(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)

    assert main(["read", "-b", mica.path, "-n"]) == 0

    captured = capsys.readouterr()

    assert captured.out == divided(mica, "anyones", "mine", "stale", "theirs")
    assert captured.err == "note: $FX_AGENTS_MICROAGENT_ID is unset, so this lists every agent's mail: act on and archive only your own\n"


def test_read_new_says_when_there_is_no_new_mail(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    assert main(["read", "-b", mica.path, "-n"]) == 0
    assert capsys.readouterr().out == "no new mail\n"


def test_read_new_says_so_when_only_other_agents_have_mail(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    (mica.microbox.inbox / "anyones.md").unlink()
    (mica.microbox.inbox / "stale.md").unlink()
    (mica.microbox.inbox / "theirs.md").unlink()
    monkeypatch.setenv("MICA_AGENT", TWO)

    assert main(["read", "-b", mica.path, "-n"]) == 0

    captured = capsys.readouterr()

    assert captured.out == "no new mail\n"
    assert "mine.md" not in captured.out and "for another conversation" in captured.err


def test_read_new_includes_copies_in_order_and_notes_them(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")
    (mica.microbox.inbox / "2-macs-mica.md").write_text(envelope_text("macs", "mica").replace("---\n\n", "copy-of: arch\n---\n\n"), encoding="utf-8")

    assert main(["read", "-b", mica.path, "-n"]) == 0

    captured = capsys.readouterr()

    assert [line for line in captured.out.splitlines() if line.startswith("=====")] == ["===== 1-macs-mica.md =====", "===== 2-macs-mica.md [low] ====="]
    assert "note: 2-macs-mica.md is a copy, so no reply is needed\n" in captured.err


def test_read_new_names_every_copy_when_there_are_several(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = spaces.new("mica", "mica")

    for name in ("1-macs-mica.md", "2-macs-mica.md"):
        (mica.microbox.inbox / name).write_text(envelope_text("macs", "mica").replace("---\n\n", "copy-of: arch\n---\n\n"), encoding="utf-8")

    assert main(["read", "-b", mica.path, "-n"]) == 0
    assert "note: 1-macs-mica.md, 2-macs-mica.md are copies, so no reply is needed\n" in capsys.readouterr().err


def test_read_new_writes_a_file(spaces: Spaces, tmp_path_factory: pytest.TempPathFactory, capsys: pytest.CaptureFixture[str]) -> None:
    mica   = spaces.new("mica", "mica")
    output = tmp_path_factory.mktemp("out") / "new.md"
    (mica.microbox.inbox / "1-macs-mica.md").write_text(envelope_text("macs", "mica"), encoding="utf-8")

    assert main(["read", "-b", mica.path, "-n", "-o", str(output)]) == 0
    assert capsys.readouterr().out == ""
    assert output.read_text(encoding="utf-8") == divided(mica, "1-macs-mica")


def test_read_new_and_message_exclude_each_other(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["read", "-n", "-m", "x"])

    assert caught.value.code == EXIT_USAGE
    assert "not allowed with" in capsys.readouterr().err


def test_read_all_needs_new(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["read", "-m", "x", "--all"])

    assert caught.value.code == EXIT_USAGE
    assert "--all/-A needs --new/-n" in capsys.readouterr().err


def test_a_microbox_with_no_inbox_folder_has_no_unread_mail(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    for entry in mica.microbox.inbox.iterdir():
        entry.unlink()

    mica.microbox.inbox.rmdir()

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr().out == f"mica  {mica.root}\n  mica/one\n  mica/two *\n"


def test_an_inbox_that_cannot_be_read_still_lists_its_conversations(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    mica.microbox.inbox.chmod(0)

    try:
        assert main(["addresses", "-b", mica.path]) == 0

    finally:
        mica.microbox.inbox.chmod(0o755)

    captured = capsys.readouterr()

    assert captured.out == f"mica  {mica.root}\n  mica/one\n  mica/two\n"
    assert "warning" not in captured.err


def test_addresses_gives_each_conversation_its_unread_count_and_marks_the_receiver(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr().out == f"mica  {mica.root}\n  mica/one  1 unread\n  mica/two *  3 unread\n"


def test_addresses_counts_a_message_for_no_one_for_every_conversation(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces, recipient=False)

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr().out == f"mica  {mica.root}\n  mica/one  3 unread\n  mica/two  3 unread\n"


@pytest.mark.parametrize("agent", [ONE, TWO])
def test_addresses_counts_what_check_lists_each_agent(spaces: Spaces, agent: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    monkeypatch.setenv("MICA_AGENT", agent)

    assert main(["check", "-b", mica.path]) == 0

    listed = len(capsys.readouterr().out.splitlines())

    assert main(["addresses", "-b", mica.path]) == 0

    line = next(line for line in capsys.readouterr().out.splitlines() if line.startswith(f"  mica/{agent.rsplit('-', 1)[1]}"))

    assert line.endswith(f"  {listed} unread")


def with_a_copy(mica: Space) -> None:
    (mica.microbox.inbox / "copy.md").write_text(envelope_text("macs", "mica").replace("---\n\n", "copy-of: arch\n---\n\n"), encoding="utf-8")


def test_addresses_counts_a_copy_for_the_receiver_alone(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    with_a_copy(mica)

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr().out == f"mica  {mica.root}\n  mica/one  1 unread\n  mica/two *  4 unread\n"


def test_addresses_counts_a_copy_for_every_conversation_when_there_is_no_receiver(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces, recipient=False)
    with_a_copy(mica)

    assert main(["addresses", "-b", mica.path]) == 0
    assert capsys.readouterr().out == f"mica  {mica.root}\n  mica/one  4 unread\n  mica/two  4 unread\n"


def test_a_copy_is_neither_listed_nor_read_new_for_an_agent_that_is_not_the_receiver(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    with_a_copy(mica)
    monkeypatch.setenv("MICA_AGENT", ONE)

    assert main(["check", "-b", mica.path]) == 0

    captured = capsys.readouterr()

    assert captured.out == "mine.md\n"
    assert "4 more messages in the inbox are for another conversation" in captured.err and "4 for 2026-11-06-140203+1100 (this microbox's recipient)" in captured.err

    assert main(["read", "-b", mica.path, "-n"]) == 0
    assert capsys.readouterr().out == divided(mica, "mine")


def test_a_copy_is_listed_and_read_new_for_the_receiver(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    with_a_copy(mica)
    monkeypatch.setenv("MICA_AGENT", TWO)

    assert main(["check", "-b", mica.path]) == 0
    assert capsys.readouterr().out == "anyones.md\nstale.md\ntheirs.md\nno reply needed:\n  copy.md\n"

    assert main(["read", "-b", mica.path, "-n"]) == 0

    captured = capsys.readouterr()

    assert captured.out == divided(mica, "anyones", "copy", "stale", "theirs", low=("copy",))
    assert "copy.md is a copy" in captured.err


def test_a_copy_is_for_everyone_when_there_is_no_receiver(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces, recipient=False)
    with_a_copy(mica)
    monkeypatch.setenv("MICA_AGENT", ONE)

    assert main(["check", "-b", mica.path]) == 0
    assert "copy.md" in capsys.readouterr().out


@pytest.mark.parametrize("agent", [ONE, TWO])
def test_a_copy_is_for_everyone_when_the_receiver_is_not_live(spaces: Spaces, agent: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    mica.microbox.set_recipient("2026-11-01-090000+1100")
    with_a_copy(mica)
    monkeypatch.setenv("MICA_AGENT", agent)

    assert main(["check", "-b", mica.path]) == 0
    assert "  copy.md\n" in capsys.readouterr().out


def test_a_copy_with_a_to_conversation_is_for_that_conversation(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    (mica.microbox.inbox / "copy.md").write_text(envelope_text("macs", "mica").replace("---\n\n", f"copy-of: arch\nto-conversation: {ONE}\n---\n\n"), encoding="utf-8")

    monkeypatch.setenv("MICA_AGENT", ONE)
    assert main(["check", "-b", mica.path]) == 0
    assert "  copy.md\n" in capsys.readouterr().out

    monkeypatch.setenv("MICA_AGENT", TWO)
    assert main(["check", "-b", mica.path]) == 0
    assert "copy.md" not in capsys.readouterr().out


def test_archive_agrees_with_check_about_who_a_copy_is_for(spaces: Spaces, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    with_a_copy(mica)
    monkeypatch.setenv("MICA_AGENT", ONE)

    assert main(["archive", "-b", mica.path, "-m", "copy"]) == EXIT_FAILURE
    assert "copy.md is for two, not this agent" in capsys.readouterr().err

    monkeypatch.setenv("MICA_AGENT", TWO)

    assert main(["archive", "-b", mica.path, "-m", "copy"]) == 0
    assert capsys.readouterr().out == "archived copy.md\n"


def test_addresses_with_a_receiver_that_is_not_live_marks_no_one(spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
    mica = shared_inbox(spaces)
    mica.microbox.set_recipient("2026-11-01-090000+1100")

    assert main(["addresses", "-b", mica.path]) == 0
    assert " *" not in capsys.readouterr().out

