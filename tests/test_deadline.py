import io
import os
import subprocess
import sys
import tempfile
import threading

from pathlib import Path

import pytest

from conftest import Spaces, make_macrospace

from fx_macromail          import __main__ as cli
from fx_macromail.__main__ import DEADLINE_LOG, MAIL_DEADLINE, main
from fx_macromail.log      import logs_folder
from fx_macromail.mail     import Mail, MailError
from fx_macromail.runner   import EXIT_FAILURE


@pytest.fixture
def exits(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    codes: list[int] = []
    monkeypatch.setattr(os, "_exit", codes.append)
    return codes


def timers(*, settle: bool = False) -> list[threading.Thread]:
    """
    The armed timers; a cancelled one ends a moment later, so `settle` waits for it.
    """

    found = [thread for thread in threading.enumerate() if isinstance(thread, threading.Timer)]

    if settle:
        for thread in found:
            thread.join(2)

    return [thread for thread in found if thread.is_alive()]


def test_the_deadline_is_under_the_kill_of_the_harness() -> None:
    assert MAIL_DEADLINE < 30


def test_expiry_writes_a_header_then_the_stacks_to_the_log_and_exits_1(exits: list[int], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["fx-macromail", "send", "-a", "macs/gone"])

    cli._expire()

    text = (logs_folder() / DEADLINE_LOG).read_text(encoding="utf-8")
    assert exits == [EXIT_FAILURE]
    assert text.startswith("--- ")
    assert f"pid {os.getpid()}" in text.splitlines()[0]
    assert "fx-macromail send -a macs/gone" in text.splitlines()[0]
    assert "test_expiry_writes" in text


def test_a_burst_of_expiries_appends_whole_blocks(exits: list[int]) -> None:
    cli._expire()
    cli._expire()

    starts = [line for line in (logs_folder() / DEADLINE_LOG).read_text(encoding="utf-8").splitlines() if line.startswith("--- ")]
    assert len(starts) == 2
    assert exits == [EXIT_FAILURE, EXIT_FAILURE]


def test_expiry_with_no_log_folder_writes_the_block_to_the_real_stderr(exits: list[int], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8")
    monkeypatch.setenv("XDG_STATE_HOME", str(blocker))
    written: list[tuple[int, bytes]] = []
    monkeypatch.setattr(os, "write", lambda descriptor, data: written.append((descriptor, data)))

    cli._expire()

    assert [descriptor for descriptor, _ in written] == [sys.__stderr__.fileno()]  # type: ignore[union-attr]
    assert written[0][1].startswith(b"--- ")
    assert exits == [EXIT_FAILURE]


def test_a_command_from_a_harness_arms_a_timer_and_cancels_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))

    with cli._deadline():
        assert len(timers()) == 1

    assert timers(settle=True) == []


def test_a_none_stdin_arms_the_timer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", None)

    with cli._deadline():
        assert len(timers()) == 1

    assert timers(settle=True) == []


def test_a_terminal_is_exempt(monkeypatch: pytest.MonkeyPatch) -> None:
    stdin = io.StringIO("")
    monkeypatch.setattr(stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys, "stdin", stdin)

    with cli._deadline():
        assert timers(settle=True) == []


def test_an_error_leaves_no_timer_armed(spaces: Spaces, monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hi\n"))

    def fail(*args: object) -> None:
        raise MailError("boom")

    monkeypatch.setattr(Mail, "from_root", fail)

    assert main(["check", "-b", str(mica.root)]) == EXIT_FAILURE
    assert timers(settle=True) == []


def test_recipient_leaves_no_timer_armed(spaces: Spaces, monkeypatch: pytest.MonkeyPatch) -> None:
    mica = spaces.new("mica", "mica")
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))

    assert main(["recipient", "-b", str(mica.root)]) == 0
    assert timers(settle=True) == []


def test_a_send_that_hangs_exits_1_with_a_dump(spaces: Spaces, tmp_path: Path) -> None:
    mica = spaces.new("mica", "mica")
    spaces.new("macs", "macs")
    (spaces.directory / "macs" / ".microspace" / "convos" / "2026-11-08-090000+1100-mama").mkdir(parents=True)
    make_macrospace(spaces.directory)

    stub = tmp_path / "bin" / "fx-microharness"
    stub.parent.mkdir()
    stub.write_text("#!/bin/sh\nsleep 5\n", encoding="utf-8")
    stub.chmod(0o755)

    code = "import sys, fx_macromail.__main__ as m; m.MAIL_DEADLINE = 1; sys.exit(m.main(sys.argv[1:]))"
    env  = {**os.environ, "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run([sys.executable, "-c", code, "send", "-b", str(mica.root), "-a", "macs/gone"], input="# Hi\n", capture_output=True, text=True, timeout=4.5, env=env, check=False)

    log = (logs_folder() / DEADLINE_LOG).read_text(encoding="utf-8")
    assert done.returncode == EXIT_FAILURE
    assert log.startswith("--- ")
    assert "subprocess" in log


@pytest.mark.parametrize("broken", ["scratch", "write"])
def test_expiry_exits_1_even_when_recording_fails(exits: list[int], monkeypatch: pytest.MonkeyPatch, broken: str) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise OSError("refused")

    monkeypatch.setattr(tempfile if broken == "scratch" else os, "TemporaryFile" if broken == "scratch" else "write", fail)

    cli._expire()

    assert exits == [EXIT_FAILURE]
