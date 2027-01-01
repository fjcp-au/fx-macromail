"""
The deadline of a one-shot command: the timer it arms, and what expiry records before it exits.
"""

import io
import os
import sys
import tempfile
import threading

from pathlib import Path

import pytest

from fx_macromail.deadline import DEADLINE_LOG, EXIT_EXPIRED, deadline, expire
from fx_macromail.log      import logs_folder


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


class TestExpiry:
    def test_it_writes_a_header_then_the_stacks_to_the_log_and_exits_1(self, exits: list[int], monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sys, "argv", ["fx-macromail", "send", "--to", "fx/gone"])

        expire(25)

        text   = (logs_folder() / DEADLINE_LOG).read_text(encoding="utf-8")
        header = text.splitlines()[0]
        assert exits == [EXIT_EXPIRED] == [1]
        assert header.startswith("--- ")
        assert f"pid {os.getpid()} deadline 25 s: fx-macromail send --to fx/gone" in header
        assert "test_it_writes_a_header" in text

    def test_a_burst_of_expiries_appends_whole_blocks(self, exits: list[int]) -> None:
        expire(1.5)
        expire(1.5)

        starts = [line for line in (logs_folder() / DEADLINE_LOG).read_text(encoding="utf-8").splitlines() if line.startswith("--- ")]
        assert len(starts) == 2
        assert "deadline 1.5 s" in starts[0]
        assert exits == [EXIT_EXPIRED, EXIT_EXPIRED]

    def test_with_no_log_folder_the_block_goes_to_the_real_stderr(self, exits: list[int], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        blocker = tmp_path / "file"
        blocker.write_text("", encoding="utf-8")
        monkeypatch.setenv("XDG_STATE_HOME", str(blocker))
        written: list[tuple[int, bytes]] = []
        monkeypatch.setattr(os, "write", lambda descriptor, data: written.append((descriptor, data)))

        expire(25)

        assert [descriptor for descriptor, _ in written] == [sys.__stderr__.fileno()]  # type: ignore[union-attr]
        assert written[0][1].startswith(b"--- ")
        assert exits == [EXIT_EXPIRED]

    @pytest.mark.parametrize("broken", ["scratch", "write"])
    def test_it_exits_1_even_when_recording_fails(self, exits: list[int], monkeypatch: pytest.MonkeyPatch, broken: str) -> None:
        def fail(*args: object, **kwargs: object) -> None:
            raise OSError("refused")

        match broken:
            case "scratch": monkeypatch.setattr(tempfile, "TemporaryFile", fail)
            case _:         monkeypatch.setattr(os, "write", fail)

        expire(25)

        assert exits == [EXIT_EXPIRED]


class TestTimer:
    def test_a_command_from_a_harness_arms_a_timer_and_cancels_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(""))

        with deadline(25):
            assert len(timers()) == 1

        assert timers(settle=True) == []

    def test_a_missing_stdin_arms_the_timer(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sys, "stdin", None)

        with deadline(25):
            assert len(timers()) == 1

        assert timers(settle=True) == []

    def test_an_error_leaves_no_timer_armed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(""))

        with pytest.raises(RuntimeError), deadline(25):
            raise RuntimeError("boom")

        assert timers(settle=True) == []

    def test_a_terminal_is_exempt(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stdin = io.StringIO("")
        monkeypatch.setattr(stdin, "isatty", lambda: True)
        monkeypatch.setattr(sys, "stdin", stdin)

        with deadline(25):
            assert timers(settle=True) == []

    def test_a_timer_that_runs_out_expires(self, exits: list[int], monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(""))

        with deadline(0.01):
            for thread in timers():
                thread.join(2)

        assert exits == [EXIT_EXPIRED]
