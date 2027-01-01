"""
The deadline of a one-shot command run by a harness (stdin not a terminal): a hang past `deadline` seconds appends every thread's stack to `deadline.log`
in the log folder, then exits 1, so a hung command leaves evidence and never holds up its caller for good.
"""

import faulthandler
import os
import sys
import tempfile
import threading

from collections.abc import Iterator
from contextlib      import contextmanager, suppress
from datetime        import datetime

from .config import Seconds
from .log    import logs_folder


DEADLINE_LOG = "deadline.log"
EXIT_EXPIRED = 1


@contextmanager
def deadline(seconds: Seconds) -> Iterator[None]:
    if sys.stdin is not None and sys.stdin.isatty():
        yield
        return

    timer        = threading.Timer(seconds, expire, (seconds,))
    timer.daemon = True
    timer.start()

    try:
        yield

    finally:
        timer.cancel()


def expire(seconds: Seconds) -> None:
    """
    Records the hang, whatever that costs, then exits 1: a failure to record must never leave the process hung.
    """

    try:
        with suppress(Exception):
            _record(seconds)

    finally:
        os._exit(EXIT_EXPIRED)


def _record(seconds: Seconds) -> None:
    """
    Writes one block, a header then every thread's stack, to `deadline.log` (to the real stderr if that can't be opened).
    """

    with tempfile.TemporaryFile("w+", encoding="utf-8") as scratch:
        faulthandler.dump_traceback(scratch, all_threads=True)
        scratch.seek(0)
        stacks = scratch.read()

    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    block = f"--- {stamp} pid {os.getpid()} deadline {seconds:g} s: {' '.join(sys.argv)}\n{stacks}\n".encode("utf-8", "replace")

    try:
        folder = logs_folder()
        folder.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(folder / DEADLINE_LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)

    except OSError:
        descriptor = sys.__stderr__.fileno()  # type: ignore[union-attr]

    try:
        os.write(descriptor, block)

    finally:
        if descriptor != sys.__stderr__.fileno():  # type: ignore[union-attr]
            os.close(descriptor)
