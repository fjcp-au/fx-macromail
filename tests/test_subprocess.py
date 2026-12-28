import json
import signal
import subprocess
import sys
import time

from pathlib import Path

import pytest

from conftest import Spaces, envelope_text, make_macrospace

from fx_macromail.protocol import CollectDeliver, Restart


ID      = "20261031094458-mica-macs.md"
TIMEOUT = 10


MODULE = [sys.executable, "-m", "fx_macromail"]


def start(spaces: Spaces, command: list[str], *args: str, cwd: Path | None = None) -> subprocess.Popen[str]:
    """
    The mover runs as its own process, out of reach of the hermetic fixture, so the spaces get a macrospace of their own to stop the walk finding the real one.
    """

    make_macrospace(spaces.directory)
    return subprocess.Popen([*command, "run", *args], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def test_a_full_stdio_session(spaces: Spaces) -> None:
    mica, macs = spaces.new("mica", "mica"), spaces.new("macs", "macs")
    mica.post(ID, envelope_text("mica", "macs"))
    requests   = [CollectDeliver(), Restart()]

    process     = start(spaces, MODULE, "--root", str(spaces.directory), "--interval", "60")
    out, err    = process.communicate("".join(request.to_line() + "\n" for request in requests) + "garbage\n", timeout=TIMEOUT)
    messages    = [json.loads(line) for line in out.splitlines()]

    assert process.returncode == 0
    assert [line.split()[1] for line in err.splitlines()] == ["info", "info", "info", "warning", "info"]
    assert [message["type"] for message in messages] == ["hello", "microboxes", "delivered", "microboxes", "microboxes", "error", "bye"]
    assert messages[0]["protocol"] == 1
    assert messages[2]["to_path"] == str(macs.microbox.inbox / ID)
    assert macs.names(macs.microbox.inbox) == [ID]


def test_sigterm_shuts_down_cleanly(spaces: Spaces) -> None:
    mica    = spaces.new("mica", "mica")
    process = start(spaces, MODULE, "--root", mica.path)

    assert process.stdout is not None
    assert json.loads(process.stdout.readline())["type"] == "hello"
    assert json.loads(process.stdout.readline())["type"] == "microboxes"

    try:
        process.send_signal(signal.SIGTERM)

    except PermissionError:  # pragma: no cover
        process.communicate(timeout=TIMEOUT)
        pytest.skip("this sandbox does not allow signalling a child process")  # pragma: no cover

    out, _ = process.communicate(timeout=TIMEOUT)

    assert process.returncode == 0
    assert [json.loads(line)["type"] for line in out.splitlines()] == ["bye"]


ALIVE_WINDOW = 5


def test_the_installed_command_starts_and_stays_up(spaces: Spaces) -> None:
    """
    Started as the macroscope starts it (the installed `fx-macromail run -r DIR`, no interval, not `python -m`), the mover delivers a message in its first passes and is still alive after them: a crash in a scan leaves the message undelivered.
    """

    command    = Path(sys.executable).parent / "fx-macromail"
    assert command.is_file(), f"{command} is not installed"

    mica, macs = spaces.new("mica", "mica"), spaces.new("macs", "macs")
    mica.post(ID, envelope_text("mica", "macs"))
    # The launch of fx-macroscope's Sources/MacsModel/LaunchCommand.swift:149: `fx-macromail run -r <root>`, run in the root
    process    = start(spaces, [str(command)], "-r", str(spaces.directory), cwd=spaces.directory)

    try:
        deadline = time.monotonic() + ALIVE_WINDOW

        while time.monotonic() < deadline and ID not in macs.names(macs.microbox.inbox):
            assert process.poll() is None, "the mover exited before delivering"
            time.sleep(0.1)

        assert macs.names(macs.microbox.inbox) == [ID]
        assert process.poll() is None

    finally:
        process.kill()
        process.communicate(timeout=TIMEOUT)
