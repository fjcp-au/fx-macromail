import os
import re
import signal
import threading

from collections.abc import Iterator
from dataclasses     import dataclass
from pathlib         import Path

import pytest

from conftest import MACROSPACE_HEADER, Recorder, Space, Spaces, envelope_text, write_config

from fx_macromail.config   import ConfigError
from fx_macromail.protocol import Bye, CollectDeliver, Delivered, Error, Hello, Microboxes, Restart
from fx_macromail.runner   import Runner
from fx_macromail.scanner  import Mover
from fx_macromail.settings import SettingsSource


ID = "20261031094458-mica-macs.md"


@dataclass
class Pipe:
    read_fd:  int
    write_fd: int | None

    def feed(self, *lines: str | bytes) -> None:
        assert self.write_fd is not None
        os.write(self.write_fd, b"".join(line if isinstance(line, bytes) else line.encode() + b"\n" for line in lines))

    def close(self) -> None:
        if self.write_fd is not None:
            os.close(self.write_fd)
            self.write_fd = None


@pytest.fixture
def pair(spaces: Spaces) -> tuple[Space, Space]:
    mica, macs = spaces.new("mica", "mica"), spaces.new("macs", "macs")
    mica.post(ID, envelope_text("mica", "macs"))
    return mica, macs


@pytest.fixture
def stdin() -> Iterator[Pipe]:
    pipe = Pipe(*os.pipe())
    yield pipe
    pipe.close()
    os.close(pipe.read_fd)


@pytest.fixture
def settings_path(home: Path) -> Path:
    return home / ".config" / "fx-agents" / "macrospace.toml"


@pytest.fixture
def runner(recorder: Recorder, spaces: Spaces, settings_path: Path) -> Runner:
    return Runner(recorder, 60, spaces.directory, SettingsSource((settings_path,)))


def write_settings(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def types(recorder: Recorder) -> list[str]:
    return [message.type for message in recorder.messages]


def reported_paths(recorder: Recorder) -> list[str]:
    return [status.path for status in recorder.last_report()]


def assert_unlocked(space: Space) -> None:
    rival = Mover(Recorder())
    rival.load([space.root])
    assert rival.boxes[0].lock is not None
    rival.close()


def test_a_session_ends_at_eof(runner: Runner, recorder: Recorder, pair: tuple[Space, Space], stdin: Pipe) -> None:
    mica, macs = pair
    stdin.feed(CollectDeliver().to_line())
    stdin.close()

    assert runner.run(stdin.read_fd) == 0

    assert types(recorder) == ["hello", "microboxes", "delivered", "microboxes", "bye"]
    assert recorder.messages[0] == Hello(recorder.of(Hello)[0].version, 1, 60)
    assert reported_paths(recorder) == [macs.path, mica.path]
    assert macs.names(macs.microbox.inbox) == [ID]
    assert_unlocked(mica)


def test_a_restart_finds_new_microboxes(runner: Runner, recorder: Recorder, spaces: Spaces, stdin: Pipe) -> None:
    mica = spaces.new("mica", "mica")
    stdin.feed(CollectDeliver().to_line())
    runner._start()
    runner._read_input(stdin.read_fd)
    assert reported_paths(recorder) == [mica.path]

    macs = spaces.new("macs", "macs")
    stdin.feed(Restart().to_line())
    runner._read_input(stdin.read_fd)
    assert reported_paths(recorder) == [macs.path, mica.path]
    runner.mover.close()


def test_a_restart_rereads_the_settings(runner: Runner, recorder: Recorder, pair: tuple[Space, Space], settings_path: Path, stdin: Pipe) -> None:
    mica, macs = pair
    runner._start()
    assert reported_paths(recorder) == [macs.path, mica.path]

    write_settings(settings_path, f'{MACROSPACE_HEADER}exclude = ["macs"]\n')
    stdin.feed(Restart().to_line())
    runner._read_input(stdin.read_fd)
    assert reported_paths(recorder) == [mica.path]
    runner.mover.close()


@pytest.mark.parametrize(("text", "problem"), [(f"{MACROSPACE_HEADER}exclude = 7\n", ": exclude must be a list of strings"), ("exclude = []\n", ": not a version 2 fx-macrospace-config file")])
def test_a_restart_that_would_not_start_stops_the_mover(runner: Runner, recorder: Recorder, pair: tuple[Space, Space], settings_path: Path, stdin: Pipe, text: str, problem: str) -> None:
    mica, _ = pair
    write_settings(settings_path, text)

    stdin.feed(Restart().to_line(), CollectDeliver().to_line())

    assert runner.run(stdin.read_fd) == 1

    assert types(recorder) == ["hello", "microboxes", "error", "bye"]
    assert recorder.of(Error)[0].message.startswith(f"restart failed: {settings_path}{problem}")
    assert_unlocked(mica)


def test_bad_settings_at_startup_are_refused(recorder: Recorder, spaces: Spaces, settings_path: Path) -> None:
    write_settings(settings_path, f"{MACROSPACE_HEADER}exclude = 7\n")
    with pytest.raises(ConfigError, match=re.escape(str(settings_path))):
        Runner(recorder, 60, spaces.directory, SettingsSource((settings_path,)))


def test_bad_lines_get_errors_and_blank_lines_are_ignored(runner: Runner, recorder: Recorder, stdin: Pipe) -> None:
    stdin.feed("", "   ", "nope", '{"type":"frobnicate"}')
    stdin.close()
    runner.run(stdin.read_fd)

    assert types(recorder) == ["hello", "microboxes", "error", "error", "bye"]
    assert recorder.last_report() == []
    assert recorder.of(Error)[1].message == "unknown message type 'frobnicate'"


def test_a_final_line_without_a_newline_is_still_handled(runner: Runner, recorder: Recorder, spaces: Spaces, stdin: Pipe) -> None:
    stdin.feed(Restart().to_line().encode())
    stdin.close()
    runner._start()
    later = spaces.new("later", "later")
    runner.run(stdin.read_fd)

    assert reported_paths(recorder) == [later.path]


def test_lines_split_across_reads_are_joined(runner: Runner, recorder: Recorder, pair: tuple[Space, Space], stdin: Pipe) -> None:
    line = Restart().to_line().encode() + b"\n"
    runner._start()
    write_config(pair[1], '[mail]\naddress = "macs2"\n')

    stdin.feed(line[:5])
    runner._read_input(stdin.read_fd)
    assert len(recorder.of(Microboxes)) == 1

    stdin.feed(line[5:])
    runner._read_input(stdin.read_fd)
    assert len(recorder.of(Microboxes)) == 2
    assert recorder.last_report()[0].address == "macs2"
    runner.mover.close()


def test_the_interval_drives_scans(recorder: Recorder, pair: tuple[Space, Space], spaces: Spaces, settings_path: Path, stdin: Pipe) -> None:
    tick = threading.Event()

    def close_once_delivered() -> None:
        while not recorder.of(Delivered):
            tick.wait(0.01)

        stdin.close()

    watcher = threading.Thread(target=close_once_delivered)
    watcher.start()
    Runner(recorder, 0.02, spaces.directory, SettingsSource((settings_path,))).run(stdin.read_fd)
    watcher.join()

    assert types(recorder)[:3] == ["hello", "microboxes", "delivered"]
    assert types(recorder)[-1] == "bye"


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_a_signal_shuts_down_cleanly(runner: Runner, recorder: Recorder, pair: tuple[Space, Space], stdin: Pipe, signum: int) -> None:
    mica, _ = pair
    before  = signal.getsignal(signum)
    timer   = threading.Timer(0.1, os.kill, (os.getpid(), signum))
    timer.start()

    assert runner.run(stdin.read_fd) == 0

    timer.join()
    assert recorder.messages[-1] == Bye()
    assert signal.getsignal(signum) == before
    assert_unlocked(mica)


def test_once_makes_one_delivery_pass(recorder: Recorder, pair: tuple[Space, Space], spaces: Spaces, settings_path: Path) -> None:
    mica, macs = pair
    assert Runner(recorder, 0.01, spaces.directory, SettingsSource((settings_path,))).run_once() == 0

    assert types(recorder) == ["hello", "microboxes", "delivered", "microboxes", "bye"]
    assert macs.names(macs.microbox.inbox) == [ID]
    assert_unlocked(mica)


def test_a_root_that_is_a_microbox_is_the_only_one(recorder: Recorder, spaces: Spaces, settings_path: Path) -> None:
    top   = spaces.new("top", "top")
    inner = spaces.new("top/inner", "inner")
    assert inner.microbox.exists()

    runner = Runner(recorder, 60, top.root, SettingsSource((settings_path,)))
    runner._start()
    assert reported_paths(recorder) == [top.path]
    runner.mover.close()
